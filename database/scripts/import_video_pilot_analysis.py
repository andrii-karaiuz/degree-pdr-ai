"""Import completed first-lecture ASR and ONLY explicitly reviewed publications.

Default is rollback. No bank, answer, normative, explanation or user rows are
updated. Private annotations are the review input, never an automatic approval.
"""
import argparse
import json
import sys
from pathlib import Path

from psycopg.types.json import Jsonb

from build_video_pilot_analysis import build
from prepare_video_pilot import ROOT, OUTPUT, PILOT, digest
from transcribe_video_pilot import SOURCE, atomic_json
from local_postgres import ProjectPostgres
from manage_theory_segments import save_segment
sys.path.insert(0,str(ROOT))
from backend.app.explanations import question_snapshot, text_sha
from backend.app.video_explanations import segment_sha


def chapter_seconds(chapter, source_duration_ms, catalogue_duration_seconds):
    """Keep the exact private timeline and respect the catalogue's integer bound."""
    start, end = chapter['start_ms']//1000, (chapter['end_ms']+999)//1000
    if end>catalogue_duration_seconds:
        if chapter['end_ms']!=source_duration_ms or abs(source_duration_ms-catalogue_duration_seconds*1000)>=1000:
            raise ValueError('Chapter duration differs beyond integer rounding')
        end=catalogue_duration_seconds
    if start>=end:raise ValueError('Empty chapter after integer rounding')
    return start,end


def import_analysis(c, job, annotations):
    summary = build(job, annotations)
    transcript = json.loads((job / 'transcript.json').read_text(encoding='utf8'))
    source = json.loads((job / 'source.json').read_text(encoding='utf8'))
    if digest(SOURCE) != source['source_sha256']:
        raise ValueError('Source MP4 changed')
    revision = c.execute('SELECT id,source_sha256 FROM regulation_revision WHERE is_current').fetchone()
    if revision['id'] != transcript['revision']['id'] or revision['source_sha256'] != transcript['revision']['source_sha256']:
        raise ValueError('Normative revision changed: review again')
    data = job / 'analysis'
    fragments = json.loads((data / 'fragments.json').read_text(encoding='utf8'))
    mappings = json.loads((data / 'theory-mappings.json').read_text(encoding='utf8'))
    questions = json.loads((data / 'question-mappings.json').read_text(encoding='utf8'))
    for mapping in mappings:
        block = c.execute('SELECT body,revision_id FROM regulation_block WHERE id=%s', (mapping['theory_block_id'],)).fetchone()
        if not block or block['revision_id'] != revision['id'] or text_sha(block['body']) != mapping['block_sha256']:
            raise ValueError('Normative block proof changed')
    model_name = source['asr']['model'] + '@' + job.name
    parent = c.execute('''INSERT INTO lecture_transcription(video_id,source_sha256,engine,model_name,language,status)
        VALUES(%s,%s,'faster-whisper',%s,'uk','ready') ON CONFLICT DO NOTHING RETURNING id''',
        (transcript['video_id'], source['source_sha256'], model_name)).fetchone()
    if not parent:
        parent = c.execute('''SELECT id FROM lecture_transcription WHERE video_id=%s AND source_sha256=%s
            AND engine='faster-whisper' AND model_name=%s''', (transcript['video_id'], source['source_sha256'], model_name)).fetchone()
    tid = parent['id']; chunks = {}
    for segment in transcript['segments']:
        old = c.execute('SELECT * FROM lecture_transcript_chunk WHERE transcription_id=%s AND position=%s', (tid, segment['id'])).fetchone()
        if old:
            if (old['start_ms'], old['end_ms'], old['body']) != (segment['start_ms'], segment['end_ms'], segment['text']):
                raise ValueError('Existing ASR chunk differs; never overwrite a transcript')
            chunks[segment['id']] = old['id']
        else:
            chunks[segment['id']] = c.execute('''INSERT INTO lecture_transcript_chunk
                (transcription_id,position,start_ms,end_ms,body) VALUES(%s,%s,%s,%s,%s) RETURNING id''',
                (tid, segment['id'], segment['start_ms'], segment['end_ms'], segment['text'])).fetchone()['id']
    block_map = {m['theory_block_id']: m for m in mappings}
    published = {}
    for fragment in fragments:
        # Staging relations never confer verified/public status.
        for position in fragment['segment_ids']:
            for block_id in fragment['theory_block_ids']:
                proof = {'method': 'asr_candidate', 'fragment_id': fragment['id'],
                    'quote': fragment['evidence_quote'], 'basis': fragment['basis'],
                    'source_sha256': source['source_sha256'], 'run_id': job.name}
                c.execute('''INSERT INTO lecture_rule_candidate(chunk_id,block_id,evidence)
                    VALUES(%s,%s,%s) ON CONFLICT DO NOTHING''', (chunks[position], block_id, Jsonb(proof)))
        if fragment['status'] != 'verified':
            continue
        note = fragment['review']['note']
        existing = c.execute('SELECT * FROM video_segment WHERE video_id=%s AND start_seconds=%s',
                             (transcript['video_id'], fragment['start_seconds'])).fetchone()
        if existing and existing['evidence'].get('source_sha256') != source['source_sha256']:
            raise ValueError('Existing segment belongs to another/unrecorded source; do not overwrite')
        primary_block = c.execute('''SELECT s.number FROM regulation_block b JOIN regulation_section s
            ON s.id=b.section_id WHERE b.id=%s''', (fragment['theory_block_ids'][0],)).fetchone()
        saved = save_segment(c, youtube_id=PILOT, start=fragment['start_seconds'], end=fragment['end_seconds'],
            section=primary_block['number'], point=block_map[fragment['theory_block_ids'][0]]['locator'],
            evidence=note, verified=True, segment_id=existing['id'] if existing else None)
        sid = saved['segment_id']
        evidence = {**fragment['review'], 'method': 'manual', 'note': note,
            'source_sha256': source['source_sha256'], 'run_id': job.name,
            'exact_start_ms': fragment['start_ms'], 'exact_end_ms': fragment['end_ms']}
        c.execute('UPDATE video_segment SET title=%s,summary=%s,evidence=%s WHERE id=%s',
                  (fragment['title'], fragment['summary'], Jsonb(evidence), sid))
        for block_id in fragment['theory_block_ids']:
            c.execute('INSERT INTO regulation_video_segment(block_id,segment_id) VALUES(%s,%s) ON CONFLICT DO NOTHING', (block_id, sid))
            for position in fragment['segment_ids']:
                c.execute('''UPDATE lecture_rule_candidate SET status='approved',reviewer_note=%s,
                    reviewed_at=clock_timestamp(),published_segment_id=%s
                    WHERE chunk_id=%s AND block_id=%s AND status='needs_review' ''',
                    (note, sid, chunks[position], block_id))
        published[fragment['id']] = sid
    for link in questions:
        if link['status'] != 'verified':
            continue
        sid = published[link['fragment_id']]
        question = question_snapshot(c, link['question_id'])
        if question['sha256'] != link['question_sha256']:
            raise ValueError('Question/options/images changed since review')
        segment = c.execute('''SELECT s.*,v.youtube_id FROM video_segment s
            JOIN video_lecture v ON v.id=s.video_id WHERE s.id=%s''', (sid,)).fetchone()
        proof = {'method': 'manual', 'video_boundaries_checked': True,
            'question_and_all_options_read': True, 'question_images_checked': True,
            'rule_links': link['rule_links'], 'basis': link['basis']}
        c.execute('''INSERT INTO question_video(question_id,segment_id,review_status,question_sha256,
            segment_sha256,evidence,reviewed_at,reviewer_note)
            VALUES(%s,%s,'verified',%s,%s,%s,clock_timestamp(),%s) ON CONFLICT DO NOTHING''',
            (link['question_id'], sid, question['sha256'], segment_sha(segment), Jsonb(proof), link['basis']))
    catalogue_duration=c.execute('SELECT duration_seconds FROM video_lecture WHERE id=%s',
        (transcript['video_id'],)).fetchone()['duration_seconds']
    for chapter in annotations.get('chapters', []):
        if chapter['status'] != 'verified':
            continue
        proof = {**chapter['review'], 'method': 'manual', 'note': chapter['review']['note'],
                 'source_sha256': source['source_sha256'],
                 'exact_start_ms':chapter['start_ms'],'exact_end_ms':chapter['end_ms']}
        start,end=chapter_seconds(chapter,source['duration_ms'],catalogue_duration)
        c.execute('''INSERT INTO lecture_chapter(video_id,start_seconds,end_seconds,title,review_status,
            evidence,reviewed_at,reviewer_note) VALUES(%s,%s,%s,%s,'verified',%s,clock_timestamp(),%s)
            ON CONFLICT DO NOTHING''', (transcript['video_id'], start, end, chapter['title'], Jsonb(proof), chapter['review']['note']))
    return {**summary, 'transcription_id': tid, 'asr_chunks': len(chunks), 'published_segment_ids': published}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--annotations', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    manifest = json.loads((OUTPUT / PILOT / 'analysis-manifest.json').read_text(encoding='utf8'))
    job = (ROOT / manifest['canonical_job']).resolve()
    if not job.is_relative_to((OUTPUT / PILOT).resolve()):
        raise ValueError('Unexpected job path')
    annotations = json.loads(args.annotations.read_text(encoding='utf8'))
    with ProjectPostgres().connect() as conn:
        conn.execute('SET default_transaction_read_only=off')
        with conn.transaction(force_rollback=not args.apply):
            result = import_analysis(conn, job, annotations)
    result.update(applied=args.apply, published=bool(args.apply and result['published_segment_ids']))
    atomic_json(job / 'analysis' / ('import-applied.json' if args.apply else 'import-dry-run.json'), result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
