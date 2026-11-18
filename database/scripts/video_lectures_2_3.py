"""Resumable local processing of lectures 2 and 3 using the first-lecture pipeline.

No lecture-1 artifacts are written. Preparation is read-only; ASR is offline.
The adapter scopes existing pipeline globals to one explicitly allowed lecture.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import sys
from pathlib import Path
import wave
from datetime import datetime, timezone

from prepare_video_pilot import ROOT, OUTPUT, PRIVATE, digest
from transcribe_video_pilot import atomic_json
sys.path.insert(0, str(ROOT))

ALLOWED = {2: 'nzcp6-asEsE', 3: '1HfA9xoKsVE'}
BATCH = OUTPUT / 'lectures-2-3'


def identity(number):
    if number not in ALLOWED:
        raise ValueError('Only lectures 2 and 3 are authorized by this driver')
    return ALLOWED[number]


def baseline():
    from local_postgres import ProjectPostgres
    from build_interactive_expert_review import fingerprints
    path = BATCH / 'protected-baseline.json'
    if path.exists():
        return
    with ProjectPostgres().connect() as c, c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        tables = fingerprints(c)
        lecture1 = {}
        for table in ['video_lecture', 'lecture_transcription', 'lecture_transcript_chunk', 'lecture_rule_candidate',
                      'video_segment', 'regulation_video_segment', 'question_video', 'lecture_chapter']:
            # Preserve all existing video data as proof of no overwriting; later new rows are expected.
            rows = c.execute('SELECT * FROM ' + table).fetchall()
            lecture1[table] = json.loads(json.dumps(rows, default=str))
    files = {}
    for folder in [OUTPUT / 'C2BBKodAOFw', ROOT / 'database/generated/expert-review/20261114/teacher',
                   ROOT / 'database/generated/expert-review/20261114/interactive-review']:
        for f in sorted(folder.rglob('*')):
            if f.is_file():
                files[f.relative_to(ROOT).as_posix()] = digest(f)
    atomic_json(path, {'tables': tables, 'existing_video_rows': lecture1, 'protected_files': files})


def prepare(number, *, extra_sections=(), include_extra_questions=False):
    from local_postgres import ProjectPostgres
    from prepare_video_pilot import inventory, preflight
    from backend.app.explanations import question_snapshot, text_sha, reference_code
    baseline()
    youtube = identity(number)
    folder = OUTPUT / youtube
    with ProjectPostgres().connect() as c, c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        catalogue, _ = inventory(c)
        lecture = catalogue['lectures'][number - 1]
        if lecture['youtube_id'] != youtube:
            raise ValueError('Catalogue identity/order changed')
        sections = [x['section_number'] for x in lecture['mappings']]
        # Actual content also includes section 8 and a closing question on
        # 4.7/4.8. Preserve those exact blocks without changing the catalogue.
        review_sections = list(dict.fromkeys(sections + ([8, 4] if number == 3 else []) + list(extra_sections)))
        blocks = []
        inherited, last_section = '', None
        for row in c.execute('''SELECT b.id AS block_id,b.revision_id,b.locator,b.number,b.position,b.kind,b.body,b.cells,
                s.number AS section_number FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id
                WHERE b.revision_id=%s AND s.number=ANY(%s)
                AND (s.number<>4 OR %s<>3 OR b.number IN ('4.7','4.8'))
                ORDER BY CASE WHEN s.number=4 AND %s=3 THEN 1 ELSE 0 END,s.number,b.position''',
                (catalogue['revision']['id'], review_sections, number, number)):
            import re
            if last_section != row['section_number']:
                inherited, last_section = '', row['section_number']
            if row['number'] and re.match(r'^[0-9]+[.][0-9]+', row['number']):
                inherited = row['number']
            row['point_code'] = reference_code(row['section_number'], row['number'], row['body'], inherited)
            row['body_sha256'] = text_sha(row['body'])
            blocks.append(row)
        ids = [b['block_id'] for b in blocks if include_extra_questions or b['section_number'] in sections]
        questions = []
        for qrow in c.execute('''SELECT DISTINCT q.question_id FROM regulation_question q
                JOIN question_rule_review r ON r.question_id=q.question_id AND r.revision_id=q.revision_id
                WHERE q.block_id=ANY(%s) AND q.review_status='verified' AND r.status='verified' ORDER BY q.question_id''', (ids,)):
            q = question_snapshot(c, qrow['question_id'])
            q['rules'] = []
            for link in c.execute('''SELECT q.block_id,q.application_text,b.body,b.locator,b.number,s.number AS section_number
                    FROM regulation_question q JOIN regulation_block b ON b.id=q.block_id
                    JOIN regulation_section s ON s.id=b.section_id WHERE q.question_id=%s AND q.block_id=ANY(%s)
                    AND q.review_status='verified' ORDER BY q.priority,b.position''', (q['id'], ids)):
                link['block_sha256'] = text_sha(link['body'])
                q['rules'].append(link)
            q['images'] = [dict(x) for x in c.execute('''SELECT a.id,a.local_path,a.sha256,m.ordinal
                FROM question_media m JOIN media_asset a ON a.id=m.media_id WHERE m.question_id=%s ORDER BY m.ordinal''', (q['id'],))]
            questions.append(q)
    template = json.loads((OUTPUT / 'C2BBKodAOFw/staging/transcript.json').read_text(encoding='utf8'))
    template.update(youtube_id=youtube, video_id=lecture['id'], revision=catalogue['revision'])
    template['source']['path'] = lecture['original_path']
    template.update(segments=[], topics=[], rule_candidates=[])
    for relative, value in [('lecture.json', lecture), ('staging/rules-index.json', {'revision': catalogue['revision'], 'blocks': blocks}),
                            ('staging/transcript.json', template), ('question-review-context.json', questions)]:
        target = folder / relative
        encoded = json.loads(json.dumps(value, default=str))
        if target.exists() and json.loads(target.read_text(encoding='utf8')) != encoded:
            old = json.loads(target.read_text(encoding='utf8'))
            if relative == 'staging/rules-index.json' and old['revision']==encoded['revision']:
                fresh={b['block_id']:b for b in encoded['blocks']}
                if len(fresh)<=len(old['blocks']) or any(fresh.get(b['block_id'])!=b for b in old['blocks']):
                    raise ValueError('Existing normative context changed')
                atomic_json(target, encoded)
            elif relative == 'question-review-context.json' and include_extra_questions:
                fresh={q['id']:q for q in encoded}
                for q in old:
                    item=fresh.get(q['id'])
                    if item is None or {k:v for k,v in q.items() if k!='rules'}!={k:v for k,v in item.items() if k!='rules'}:
                        raise ValueError('Existing question snapshot changed')
                    if any(r not in item['rules'] for r in q['rules']):
                        raise ValueError('Existing normative question association changed')
                atomic_json(target, encoded)
            elif relative == 'staging/transcript.json' and not old['segments']:
                old.pop('title', None)
                old['source']['path'] = lecture['original_path']
                if old == encoded:
                    atomic_json(target, encoded)
                else:
                    raise ValueError('Existing preparation differs; do not overwrite: ' + str(target))
            else:
                raise ValueError('Existing preparation differs; do not overwrite: ' + str(target))
        if not target.exists():
            atomic_json(target, encoded)
    check = preflight(lecture)
    info_path=(ROOT/lecture['original_path']).with_suffix('.info.json')
    if info_path.exists():
        info=json.loads(info_path.read_text(encoding='utf8'))
        if info.get('id')!=youtube:
            raise ValueError('YouTube source metadata belongs to another video')
        acquisition={k:info.get(k) for k in ['id','title','duration','uploader','channel','channel_id','availability','webpage_url']}
        acquisition.update(source_sha256=check['source_sha256'],metadata_sha256=digest(info_path),
            source='authorized_youtube_download',cookies_used=False,drm_bypassed=False,external_transcription_service=False)
        atomic_json(folder/'acquisition.json',acquisition)
    atomic_json(folder / 'preflight.json', check)
    update_progress(number, {'stage': 'prepared' if not check['blockers'] else 'source_or_preflight_blocked',
                     'preflight': str((folder / 'preflight.json').relative_to(ROOT)), 'blockers': check['blockers']})
    print(json.dumps({'lecture': lecture, 'preflight_blockers': check['blockers'], 'blocks': len(blocks), 'questions': len(questions)}, ensure_ascii=False))


def update_progress(number, value):
    path = BATCH / 'progress.json'
    data = json.loads(path.read_text(encoding='utf8')) if path.exists() else {'format': 'pdr-lectures-2-3-progress/1', 'lectures': {}}
    data['lectures'][str(number)] = {**data['lectures'].get(str(number), {}), 'youtube_id': identity(number), **value,
        'updated_at': datetime.now(timezone.utc).isoformat(),
        'resume_command': f'database/local-media/asr-venv/Scripts/python -X utf8 database/scripts/video_lectures_2_3.py --lecture {number} --action transcribe'}
    atomic_json(path, data)


def quality(job):
    import numpy as np
    transcript = json.loads((job / 'transcript.json').read_text(encoding='utf8'))
    manifest = json.loads((job / 'source.json').read_text(encoding='utf8'))
    segments = transcript['segments']
    words = [w for s in segments for w in s['words']]
    duration = manifest['duration_ms']
    gaps, overlaps, repetitions = [], [], []
    with wave.open(str(job / 'audio.wav'), 'rb') as reader:
        rate = reader.getframerate()
        audio_duration = reader.getnframes() * 1000 / rate
        edges = [(0, segments[0]['start_ms'])] if segments else [(0, duration)]
        edges += [(a['end_ms'], b['start_ms']) for a, b in zip(segments, segments[1:])]
        if segments:
            edges += [(segments[-1]['end_ms'], duration)]
        for start, end in edges:
            if end - start < 3000:
                continue
            reader.setpos(min(reader.getnframes(), max(0, int(start * rate / 1000))))
            samples = np.frombuffer(reader.readframes(int((end - start) * rate / 1000)), dtype='<i2').astype(np.float64)
            rms = float(np.sqrt(np.mean(samples**2))) if len(samples) else 0
            gaps.append({'start_ms': start, 'end_ms': end, 'rms_pcm16': round(rms, 3),
                         'status': 'needs_audio_review' if rms > 100 else 'low_energy_gap_not_proven_missing_speech'})
    for a, b in zip(segments, segments[1:]):
        if a['end_ms'] > b['start_ms']:
            overlaps.append({'left': a['id'], 'right': b['id'], 'overlap_ms': a['end_ms'] - b['start_ms']})
        if a['text'].strip().casefold() == b['text'].strip().casefold() and len(a['words']) >= 5:
            repetitions.append({'left': a['id'], 'right': b['id'], 'text': a['text']})
    report = {'duration_ms': duration, 'audio_duration_ms': audio_duration, 'audio_duration_delta_ms': audio_duration-duration,
              'segments': len(segments), 'words': len(words), 'uncertain_segments': sum(bool(s['flags']) for s in segments),
              'out_of_range_segments': sum(not 0 <= s['start_ms'] < s['end_ms'] <= duration for s in segments),
              'out_of_range_words': sum(not 0 <= w['start_ms'] <= w['end_ms'] <= duration for w in words),
              'zero_duration_words': sum(w['start_ms'] == w['end_ms'] for w in words),
              'nonmonotonic_segment_starts': sum(a['start_ms'] > b['start_ms'] for a,b in zip(segments,segments[1:])),
              'adjacent_overlaps': overlaps, 'adjacent_repetitions': repetitions, 'gaps_over_3_seconds': gaps,
              'mean_word_probability_not_accuracy': sum(w['probability'] for w in words)/len(words) if words else None,
              'wer_measured': False, 'acoustic_word_timing_error_measured': False, 'full_manual_listening': False}
    atomic_json(job / 'quality-report.json', report)
    return report


@contextmanager
def scoped_pipeline(number):
    """Rebind the existing pipeline to exactly one lecture; restore on return."""
    youtube = identity(number)
    import transcribe_video_pilot as transcribe
    import build_video_pilot_analysis as analysis
    source = PRIVATE / f'video-lectures/originals/{number:02d}-{youtube}.mp4'
    changes = [(transcribe, 'PILOT', youtube), (transcribe, 'SOURCE', source), (analysis, 'PILOT', youtube)]
    originals = [(module, key, getattr(module, key)) for module,key,_ in changes]
    try:
        for module,key,value in changes:
            setattr(module,key,value)
        yield transcribe, analysis
    finally:
        for module,key,value in originals:
            setattr(module,key,value)


def transcribe(number):
    youtube = identity(number)
    with scoped_pipeline(number) as (module, _):
        original_render = module.render
        def checkpoint(job, manifest, chunks):
            progress = original_render(job, manifest, chunks)
            atomic_json(OUTPUT / youtube / 'analysis-manifest.json', {
                'youtube_id': youtube, 'canonical_job': job.relative_to(ROOT).as_posix(),
                'source_sha256': manifest['source_sha256'], 'run_id': job.name,
                'completed_percent': progress['percent']})
            integrity = {p.relative_to(job).as_posix(): digest(p) for p in sorted((job/'chunks').glob('*.json'))}
            integrity.update({name: digest(job/name) for name in ['source.json','transcript.json','transcript.txt','transcript-timed.txt','uncertain-segments.json']})
            atomic_json(job / 'file-integrity.json', integrity)
            update_progress(number, {'stage': 'transcribed' if progress['percent'] == 100 else 'transcribing',
                            'canonical_job': job.relative_to(ROOT).as_posix(), 'source_sha256': manifest['source_sha256'],
                            'progress': progress, 'checkpoint_sha256': digest(job/'file-integrity.json')})
            if progress['percent'] == 100:
                quality(job)
            return progress
        module.render = checkpoint
        before = sys.argv
        try:
            sys.argv = [module.__file__, '--phase', 'full', '--model', str(PRIVATE/'asr-models/faster-whisper-large-v3'),
                        '--model-name', 'large-v3', '--device', 'cuda', '--compute-type', 'int8_float16']
            module.main()
        finally:
            module.render, sys.argv = original_render, before


def validate_acoustic_reviews(number, annotations):
    """A new verified clip needs recorded real-audio cross-check evidence.

    This is explicitly machine-assisted, never independent expert confirmation.
    Chapter navigation has separate frame/context review, not rule publication.
    """
    folder=(OUTPUT/identity(number)).resolve()
    for fragment in annotations.get('fragments',[]):
        if fragment['status']!='verified':
            continue
        review=fragment.get('review',{})
        proof=review.get('acoustic_crosscheck',{})
        path=(ROOT/proof.get('path','')).resolve()
        if not path.is_relative_to(folder) or not path.is_file() or digest(path)!=proof.get('sha256'):
            raise ValueError('Verified clip lacks intact local real-audio evidence: '+fragment['id'])
        acoustic=json.loads(path.read_text(encoding='utf8'))
        if acoustic['youtube_id']!=identity(number) or acoustic['source_sha256']!=annotations['source_sha256']:
            raise ValueError('Acoustic evidence belongs to another source')
        if not acoustic['start_seconds']*1000<=fragment['start_ms']<fragment['end_ms']<=acoustic['end_seconds']*1000:
            raise ValueError('Acoustic evidence does not cover clip boundaries')
        if not acoustic.get('segments') or review.get('independent_expert_confirmation') is not False:
            raise ValueError('Machine-assisted evidence must not claim expert confirmation')
        audio=path.with_suffix('.wav')
        if not audio.is_file() or digest(audio)!=acoustic['audio_sha256']:
            raise ValueError('Reviewed audio changed')


def compile_recovery(number):
    """Recover documented ASR gaps into a separate transcript, preserving primary outputs."""
    folder=OUTPUT/identity(number)
    manifest=json.loads((folder/'analysis-manifest.json').read_text(encoding='utf8'))
    job=ROOT/manifest['canonical_job']
    primary=json.loads((job/'transcript.json').read_text(encoding='utf8'))
    plan_path=folder/'gap-recovery-plan.json'
    if not plan_path.exists():
        return
    plan=json.loads(plan_path.read_text(encoding='utf8'))
    segments=[{**s,'provenance':'primary_large_v3'} for s in primary['segments']]
    recovered=[]
    for interval in plan['intervals']:
        path=ROOT/interval['evidence_path']
        proof=json.loads(path.read_text(encoding='utf8'))
        if proof['source_sha256']!=manifest['source_sha256'] or digest(path)!=interval['evidence_sha256']:
            raise ValueError('Recovery evidence changed')
        start,end=interval['start_ms'],interval['end_ms']
        if any(s['end_ms']>start and s['start_ms']<end for s in primary['segments']):
            raise ValueError('Recovery interval overlaps existing primary text')
        for item in proof['segments']:
            words=[{'start_ms':round(w['start_seconds']*1000),'end_ms':round(w['end_seconds']*1000),
                    'word':w['word'],'probability':w['probability']} for w in item['words']
                   if start<=(w['start_seconds']+w['end_seconds'])*500<end]
            if words:
                recovered.append({'id':f'recovery-{len(recovered)+1}','start_ms':words[0]['start_ms'],
                    'end_ms':words[-1]['end_ms'],'text':''.join(w['word'] for w in words).strip(),'words':words,
                    'provenance':'secondary_medium_gap_recovery','evidence_path':interval['evidence_path'],
                    'review_status':'needs_review','flags':['secondary_asr_gap_recovery_not_human_verified']})
    segments+=recovered
    segments.sort(key=lambda s:(s['start_ms'],s['end_ms']))
    compiled={**primary,'segments':segments,'compilation':{'primary_preserved':True,
        'primary_sha256':digest(job/'transcript.json'),'recovered_segments':len(recovered),
        'recovered_words':sum(len(s['words']) for s in recovered),'independent_expert_confirmation':False}}
    atomic_json(job/'transcript-with-recovery.json',compiled)
    (job/'transcript-with-recovery.txt').write_text('\n'.join(s['text'] for s in segments)+'\n',encoding='utf8')
    from transcribe_video_pilot import clock
    (job/'transcript-timed-with-recovery.txt').write_text('\n'.join(
        f"[{clock(s['start_ms'])}–{clock(s['end_ms'])}] "+s['text'] for s in segments)+'\n',encoding='utf8')
    print(json.dumps(compiled['compilation']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lecture', type=int, choices=(2,3), required=True)
    parser.add_argument('--action', choices=('prepare','transcribe','build','import-dry-run','import-apply'), required=True)
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.lecture)
    elif args.action == 'transcribe':
        transcribe(args.lecture)
    else:
        youtube = identity(args.lecture)
        manifest = json.loads((OUTPUT/youtube/'analysis-manifest.json').read_text(encoding='utf8'))
        job = ROOT/manifest['canonical_job']
        annotations=json.loads((OUTPUT/youtube/'review-annotations.json').read_text(encoding='utf8'))
        validate_acoustic_reviews(args.lecture, annotations)
        with scoped_pipeline(args.lecture) as (asr, module):
            if args.action == 'build':
                result = module.build(job, annotations)
            else:
                import import_video_pilot_analysis as importer
                from local_postgres import ProjectPostgres
                old_source, old_youtube = importer.SOURCE, importer.PILOT
                importer.SOURCE, importer.PILOT = asr.SOURCE, youtube
                try:
                    with ProjectPostgres().connect() as c:
                        c.execute('SET default_transaction_read_only=off')
                        with c.transaction(force_rollback=args.action!='import-apply'):
                            result=importer.import_analysis(c,job,annotations)
                finally:
                    importer.SOURCE, importer.PILOT = old_source, old_youtube
                result.update(applied=args.action=='import-apply',published=bool(args.action=='import-apply' and result['published_segment_ids']))
                atomic_json(job/'analysis'/f'{args.action}.json',result)
        update_progress(args.lecture,{'stage':'analyzed' if args.action=='build' else args.action,'analysis_summary':result})
        print(json.dumps(result,ensure_ascii=False))


if __name__ == '__main__':
    main()
