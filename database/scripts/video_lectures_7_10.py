"""Resume only lectures 7–10 through the established local ASR/review pipeline.

The older adapter is scoped in memory; lecture 1–6 artifacts are never rewritten.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import subprocess
import sys

import video_lectures_2_3 as pipeline
from prepare_video_pilot import ROOT, OUTPUT, PRIVATE, digest
from transcribe_video_pilot import atomic_json

ALLOWED = {7: 'AuScGp-de0A', 8: 'iWli9Iwd9SQ', 9: 'YULfWHqTo_U', 10: 'i4uReojV6OM'}
BATCH = OUTPUT / 'lectures-7-10'
PREVIOUS = ('C2BBKodAOFw', 'nzcp6-asEsE', '1HfA9xoKsVE', 'aa6Pmj6Lnss', '4n0C-D6cSfQ', 'B5EIYGHOIHw')


def identity(number):
    if number not in ALLOWED:
        raise ValueError('Only lectures 7, 8, 9 and 10 are authorized')
    return ALLOWED[number]


def acquire(number):
    youtube=identity(number)
    target=PRIVATE/f'video-lectures/originals/{number:02d}-{youtube}.mp4'
    if target.exists():
        update_progress(number,{'stage':'original_available','original_path':target.relative_to(ROOT).as_posix(),
            'source_sha256':digest(target)})
        return
    subprocess.run([str(PRIVATE/'asr-venv/Scripts/python.exe'),'-m','yt_dlp',
        '--no-playlist','--no-cookies','--no-cache-dir','--write-info-json',
        '-f','bv*[height<=1080]+ba/b[height<=1080]','--merge-output-format','mp4',
        '--ffmpeg-location',str(PRIVATE/'tools/ffmpeg'),'-o',
        str(target.parent/f'{number:02d}-%(id)s.%(ext)s'),f'https://www.youtube.com/watch?v={youtube}'],check=True)
    if not target.is_file():raise ValueError('Authorized original not obtained')
    update_progress(number,{'stage':'downloaded','original_path':target.relative_to(ROOT).as_posix(),
        'source_sha256':digest(target),'cookies_used':False,'drm_bypassed':False})


def update_progress(number, value):
    path = BATCH / 'progress.json'
    data = json.loads(path.read_text(encoding='utf8')) if path.exists() else {'format': 'pdr-lectures-7-10-progress/1', 'lectures': {}}
    data['lectures'][str(number)] = {**data['lectures'].get(str(number), {}),
        'youtube_id': identity(number), **value, 'updated_at': datetime.now(timezone.utc).isoformat(),
        'resume_command': f'database/local-media/asr-venv/Scripts/python -X utf8 database/scripts/video_lectures_7_10.py --lecture {number} --action transcribe'}
    atomic_json(path, data)


def baseline():
    from local_postgres import ProjectPostgres
    from build_interactive_expert_review import fingerprints
    path = BATCH / 'protected-baseline.json'
    if path.exists():
        return
    with ProjectPostgres().connect() as c, c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        tables = fingerprints(c)
        videos = {t: json.loads(json.dumps(c.execute('SELECT * FROM '+t).fetchall(), default=str))
            for t in ('video_lecture', 'lecture_transcription', 'lecture_transcript_chunk', 'lecture_rule_candidate',
                      'video_segment', 'regulation_video_segment', 'question_video', 'lecture_chapter')}
        progress = c.execute('SELECT count(*) AS rows,max(updated_at) AS latest FROM regulation_progress').fetchone()
    files = {}
    for name in PREVIOUS:
        for f in sorted((OUTPUT/name).rglob('*')):
            if f.is_file(): files[f.relative_to(ROOT).as_posix()] = digest(f)
    for folder in (OUTPUT/'lectures-2-3', OUTPUT/'lectures-4-6', ROOT/'database/generated/expert-review/20261114/teacher', ROOT/'database/generated/expert-review/20261114/interactive-review'):
        for f in sorted(folder.rglob('*')):
            if f.is_file(): files[f.relative_to(ROOT).as_posix()] = digest(f)
    originals = {f'{i:02d}-{y}.mp4': digest(PRIVATE/f'video-lectures/originals/{i:02d}-{y}.mp4') for i,y in enumerate(PREVIOUS, 1)}
    atomic_json(path, {'captured_at': datetime.now(timezone.utc).isoformat(), 'tables': tables,
        'existing_video_rows': videos, 'protected_files': files, 'original_sha256': originals,
        'regulation_progress_summary': json.loads(json.dumps(progress, default=str))})


@contextmanager
def scope():
    changes = {'ALLOWED': ALLOWED, 'BATCH': BATCH, 'baseline': baseline, 'update_progress': update_progress}
    old = {k: getattr(pipeline, k) for k in changes}
    try:
        for k,v in changes.items(): setattr(pipeline, k, v)
        yield
    finally:
        for k,v in old.items(): setattr(pipeline, k, v)


def analyze(number, action, isolated=False):
    youtube = identity(number)
    manifest = json.loads((OUTPUT/youtube/'analysis-manifest.json').read_text(encoding='utf8'))
    job = ROOT/manifest['canonical_job']
    annotations = json.loads((OUTPUT/youtube/'review-annotations.json').read_text(encoding='utf8'))
    pipeline.validate_acoustic_reviews(number, annotations)
    with pipeline.scoped_pipeline(number) as (asr, builder):
        if action == 'build':
            result = builder.build(job, annotations)
        else:
            import import_video_pilot_analysis as importer
            from local_postgres import ProjectPostgres
            if isolated or action=='import-dry-run':
                from video_lectures_7_10_isolated import IsolatedPostgres
                ProjectPostgres=IsolatedPostgres
            elif action=='import-apply':
                gate=json.loads((BATCH/f'validation/{youtube}-publication-gate.json').read_text(encoding='utf8'))
                if not gate['passed'] or gate['annotations_sha256']!=digest(OUTPUT/youtube/'review-annotations.json'):
                    raise ValueError('Validate the exact reviewed artifacts in isolation before publication')
            old = importer.SOURCE, importer.PILOT
            importer.SOURCE, importer.PILOT = asr.SOURCE, youtube
            try:
                with ProjectPostgres().connect() as c:
                    c.execute('SET default_transaction_read_only=off')
                    with c.transaction(force_rollback=action!='import-apply'):
                        result = importer.import_analysis(c, job, annotations)
            finally:
                importer.SOURCE, importer.PILOT = old
            result.update(applied=action=='import-apply', published=bool(action=='import-apply' and result['published_segment_ids']))
            atomic_json(job/'analysis'/f'{"isolated-" if isolated or action=="import-dry-run" else ""}{action}.json', result)
    update_progress(number, {'stage': 'analyzed' if action=='build' else ('isolated-' if isolated else '')+action, 'analysis_summary': result})
    print(json.dumps(result, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lecture', type=int, choices=tuple(ALLOWED), required=True)
    p.add_argument('--action', choices=('acquire','prepare','transcribe','assemble','build','import-dry-run','import-apply','frames','audio-check'), required=True)
    p.add_argument('--seconds', type=float, nargs='+')
    p.add_argument('--name', default='contact-sheet')
    p.add_argument('--interval', nargs='+')
    p.add_argument('--device', choices=('cpu','cuda'), default='cpu')
    p.add_argument('--isolated', action='store_true', help='Import only into the disposable test database')
    a = p.parse_args()
    identity(a.lecture)
    with scope():
        if a.action=='acquire':acquire(a.lecture)
        elif a.action=='prepare':
            extras={7:(8,33),8:(10,11,16,33),9:(15,26)}
            pipeline.prepare(a.lecture, extra_sections=extras.get(a.lecture,()),
                include_extra_questions=a.lecture in extras)
        elif a.action=='transcribe': pipeline.transcribe(a.lecture)
        elif a.action=='assemble':
            from assemble_video_lecture_review import assemble
            assemble(a.lecture)
        elif a.action=='frames':
            from video_lecture_review_tools import sheet
            sheet(a.lecture, a.seconds, a.name)
        elif a.action=='audio-check':
            from video_lecture_review_tools import acoustic
            acoustic(a.lecture, [tuple(map(int,x.split(':'))) for x in a.interval], a.device)
        else: analyze(a.lecture, a.action, a.isolated)


if __name__=='__main__': main()
