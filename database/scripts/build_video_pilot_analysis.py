"""Validate manually authored lecture annotations and export private review data.

This command never infers rule/question links or upgrades a review status.
It requires full ASR completion. Publication is a separate reviewed operation.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

from prepare_video_pilot import ROOT, OUTPUT, PILOT, digest
from transcribe_video_pilot import atomic_json

STATUSES = {'candidate', 'verified', 'conflict', 'rejected'}


def non_normative_candidate(item):
    """Mechanical/first-aid drafts may honestly have no exact PDR counterpart.

    This permits private review only; neither publication nor verified question
    admission is relaxed. A broad PDR duty must not stand in for a CPR protocol.
    """
    context=item.get('non_normative_context',{})
    return (item.get('status')=='candidate'
        and context.get('kind') in {'vehicle_mechanics','first_aid'}
        and len(context.get('reason','').strip())>=40)


def validate_block_links(item,blocks):
    block_ids=item.get('theory_block_ids',[])
    if (not block_ids and not non_normative_candidate(item)) or any(i not in blocks for i in block_ids):
        raise ValueError('Use exact current block IDs from this lecture review context')
    if len(block_ids)!=len(set(block_ids)):
        raise ValueError('Duplicate theory links')
    return block_ids


def youtube_clock(ms):
    seconds = ms // 1000
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes:02d}:{seconds:02d}'


def validate_interval(item, duration):
    if item.get('status') not in STATUSES:
        raise ValueError('Unknown review status')
    start, end = item['start_ms'], item['end_ms']
    if not isinstance(start, int) or not isinstance(end, int) or not 0 <= start < end <= duration:
        raise ValueError(f'Invalid interval: {item.get("id")}')
    if not item.get('title', '').strip() or not item.get('basis', '').strip():
        raise ValueError('Title and evidence basis are required')
    if item['status'] == 'verified':
        review = item.get('review', {})
        if review.get('method') != 'manual' or review.get('video_boundaries_checked') is not True or not review.get('note', '').strip():
            raise ValueError('ASR does not verify a clip: actual video/audio boundary evidence required')
        frames = review.get('frames', [])
        if not review.get('audio_listened') and len(frames) < 2:
            raise ValueError('Record actual reviewed video frames or listened audio')
        for frame in frames:
            path = (ROOT / frame['path']).resolve()
            if not path.is_relative_to((OUTPUT / PILOT).resolve()) or not path.is_file() or digest(path) != frame['sha256']:
                raise ValueError('Video frame evidence missing or changed')


def build(job, annotations):
    progress = json.loads((job / 'progress.json').read_text(encoding='utf8'))
    if progress['completed_ms'] != progress['duration_ms']:
        raise ValueError('Finish the entire selected lecture before final analysis export')
    transcript = json.loads((job / 'transcript.json').read_text(encoding='utf8'))
    source = json.loads((job / 'source.json').read_text(encoding='utf8'))
    if annotations['youtube_id'] != PILOT or annotations['source_sha256'] != source['source_sha256']:
        raise ValueError('Annotation source differs from this lecture')
    index = json.loads((OUTPUT / PILOT / 'staging/rules-index.json').read_text(encoding='utf8'))
    if index['revision'] != transcript['revision']:
        raise ValueError('Normative revision differs')
    blocks = {b['block_id']: b for b in index['blocks']}
    questions = {q['id']: q for q in json.loads((OUTPUT / PILOT / 'question-review-context.json').read_text(encoding='utf8'))}
    supplement=OUTPUT/PILOT/'supplementary-question-review-context.json'
    if supplement.exists():
        for question in json.loads(supplement.read_text(encoding='utf8')):
            if question['id'] in questions:
                raise ValueError('Supplementary question must not replace a normative snapshot')
            questions[question['id']]=question
    segments = transcript['segments']
    fragments, mappings, question_links = [], [], []
    ids, starts = set(), set()
    for item in annotations.get('fragments', []):
        validate_interval(item, source['duration_ms'])
        start_seconds = item['start_ms'] // 1000
        if item['id'] in ids or start_seconds in starts:
            raise ValueError('Duplicate fragment identity/start: consolidate its links')
        ids.add(item['id']); starts.add(start_seconds)
        selected = [s for s in segments if s['end_ms'] > item['start_ms'] and s['start_ms'] < item['end_ms']]
        quote = item.get('evidence_quote', '')
        spoken = ' '.join(' '.join(s['text'] for s in selected).split())
        if not quote.strip() or ' '.join(quote.split()) not in spoken:
            raise ValueError(f'Quote is absent from the actual ASR interval: {item["id"]}')
        block_ids=validate_block_links(item,blocks)
        fragment = {**item, 'lecture_id': transcript['video_id'], 'youtube_id': PILOT,
            'source_sha256': source['source_sha256'], 'segment_ids': [s['id'] for s in selected],
            'start_seconds': start_seconds, 'end_seconds': math.ceil(item['end_ms'] / 1000)}
        fragments.append(fragment)
        for block_id in block_ids:
            block = blocks[block_id]
            mappings.append({'fragment_id': item['id'], 'theory_block_id': block_id,
                'locator': block['locator'], 'revision_id': block['revision_id'],
                'section_number': block['section_number'],
                'edition_date': str(index['revision']['edition_date']),
                'block_sha256': block['body_sha256'], 'status': item['status'], 'basis': item['basis']})
        qids = item.get('question_ids', [])
        if len(qids) != len(set(qids)):
            raise ValueError('Duplicate question links')
        for qid in qids:
            question = questions.get(qid)
            if not question:
                raise ValueError('Question is not in the confirmed review context')
            matching = [b for b in question['rules'] if b['block_id'] in block_ids]
            if not matching and not non_normative_candidate(item):
                raise ValueError('Question has no exact normative link to this fragment')
            review = item.get('question_reviews', {}).get(str(qid), {})
            status = review.get('status', 'candidate')
            if status not in STATUSES or not review.get('basis', '').strip():
                raise ValueError('Every question needs an individual semantic review basis')
            if not matching and status!='candidate':
                raise ValueError('A question without an exact normative link must remain candidate')
            if status == 'verified' and (item['status'] != 'verified'
                or review.get('question_and_all_options_read') is not True
                or review.get('question_images_checked') is not True):
                raise ValueError('Cannot publish an unreviewed clip/question/image')
            question_links.append({'fragment_id': item['id'], 'question_id': qid,
                'source_key': question['source_key'], 'question_sha256': question['sha256'],
                'status': status, 'basis': review['basis'],
                'question_and_all_options_read': review.get('question_and_all_options_read', False),
                'question_images_checked': review.get('question_images_checked', False),
                'rule_links': [{'block_id': b['block_id'], 'sha256': b['block_sha256']} for b in matching]})
    chapters = sorted(annotations.get('chapters', []), key=lambda x: x['start_ms'])
    chapter_starts = set()
    for chapter in chapters:
        validate_interval(chapter, source['duration_ms'])
        if chapter['end_ms']-chapter['start_ms']<10000:
            raise ValueError('A YouTube chapter must last at least 10 seconds')
        if chapter['start_ms'] in chapter_starts:
            raise ValueError('Duplicate chapter')
        chapter_starts.add(chapter['start_ms'])
    if chapters and chapters[0]['start_ms'] != 0:
        raise ValueError('YouTube chapters must begin at 00:00')
    for previous, current in zip(chapters, chapters[1:]):
        if previous['end_ms'] != current['start_ms'] or current['start_ms'] - previous['start_ms'] < 10000:
            raise ValueError('YouTube chapters must be contiguous and at least 10 seconds')
    if chapters and chapters[-1]['end_ms'] != source['duration_ms']:
        raise ValueError('Chapters must cover the complete lecture')
    out = job / 'analysis'
    out.mkdir(exist_ok=True)
    for name, value in [('fragments', fragments), ('theory-mappings', mappings),
                        ('question-mappings', question_links), ('chapters', chapters),
                        ('conflicts', annotations.get('conflicts', []))]:
        atomic_json(out / f'{name}.json', value)
    with (out / 'fragments.csv').open('w', newline='', encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream, fieldnames=['id', 'lecture_id', 'youtube_id', 'start_seconds',
            'end_seconds', 'title', 'summary', 'status', 'theory_block_ids', 'question_ids', 'basis'])
        writer.writeheader()
        for item in fragments:
            writer.writerow({k: ';'.join(map(str, item.get(k, []))) if k.endswith('_ids')
                else item.get(k, '') for k in writer.fieldnames})
    lines = [f"{youtube_clock(c['start_ms'])} {c['title']}" for c in chapters]
    (out / 'youtube-chapters-candidates.txt').write_text('\n'.join(lines) + '\n', encoding='utf8')
    ready = len(chapters) >= 3 and all(c['status'] == 'verified' for c in chapters)
    ready_file = out / 'youtube-chapters.txt'
    if ready:
        ready_file.write_text('\n'.join(lines) + '\n', encoding='utf8')
    elif ready_file.exists():
        raise ValueError('An existing reviewed chapter export must not be replaced by drafts')
    summary = {'fragments': len(fragments), 'verified_fragments': sum(f['status'] == 'verified' for f in fragments),
        'theory_links': len(mappings), 'question_links': len(question_links),
        'verified_question_links': sum(q['status'] == 'verified' for q in question_links),
        'chapters': len(chapters), 'youtube_chapters_ready': ready,
        'conflicts': len(annotations.get('conflicts', [])), 'asr_completed_percent': progress['percent'],
        'published': False}
    atomic_json(out / 'summary.json', summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--annotations', type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((OUTPUT / PILOT / 'analysis-manifest.json').read_text(encoding='utf8'))
    job = (ROOT / manifest['canonical_job']).resolve()
    if not job.is_relative_to((OUTPUT / PILOT).resolve()):
        raise ValueError('Job must remain private and local')
    print(json.dumps(build(job, json.loads(args.annotations.read_text(encoding='utf8'))), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
