"""Resume the established, offline 10-minute ASR pipeline for lectures 11–13 only."""
import argparse,json,subprocess,sys
from contextlib import contextmanager
from datetime import datetime,timezone
import video_lectures_2_3 as pipeline
from prepare_video_pilot import ROOT,OUTPUT,PRIVATE,digest
from transcribe_video_pilot import atomic_json

ALLOWED={11:'rNwoH7R0m2I',12:'jiN_gq0SJmY',13:'S6PG8fLn7lM'}
BATCH=OUTPUT/'lectures-11-13'

def identity(number):
    if number not in ALLOWED:raise ValueError('This adapter only processes lectures 11–13')
    return ALLOWED[number]

def update_progress(number,value):
    BATCH.mkdir(parents=True,exist_ok=True);path=BATCH/'progress.json'
    data=json.loads(path.read_text(encoding='utf8')) if path.exists() else {'format':'pdr-lectures-11-13-progress/1','lectures':{}}
    data['lectures'][str(number)]={**data['lectures'].get(str(number),{}),'youtube_id':identity(number),**value,
        'updated_at':datetime.now(timezone.utc).isoformat(),
        'resume_command':f'database/local-media/asr-venv/Scripts/python -X utf8 database/scripts/video_lectures_11_13.py --lecture {number} --action transcribe'}
    atomic_json(path,data)

def baseline():
    path=BATCH/'protected-baseline.json'
    if path.exists():return
    from local_postgres import ProjectPostgres
    from build_interactive_expert_review import fingerprints
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        tables=fingerprints(c)
        earlier=c.execute('SELECT id,youtube_id FROM video_lecture ORDER BY id LIMIT 10').fetchall()
    files={}
    for row in earlier:
        for f in sorted((OUTPUT/row['youtube_id']).rglob('*')):
            if f.is_file():files[f.relative_to(ROOT).as_posix()]=digest(f)
    atomic_json(path,{'captured_at':datetime.now(timezone.utc).isoformat(),'tables':tables,'protected_lecture_files':files,'protected_lecture_ids':[v['id'] for v in earlier]})

@contextmanager
def scope():
    changes={'ALLOWED':ALLOWED,'BATCH':BATCH,'baseline':baseline,'update_progress':update_progress}
    original={key:getattr(pipeline,key) for key in changes}
    try:
        for key,value in changes.items():setattr(pipeline,key,value)
        yield
    finally:
        for key,value in original.items():setattr(pipeline,key,value)

def acquire(number):
    youtube=identity(number);target=PRIVATE/f'video-lectures/originals/{number:02d}-{youtube}.mp4'
    if not target.exists():
        BATCH.mkdir(parents=True,exist_ok=True)
        command=[str(PRIVATE/'asr-venv/Scripts/python.exe'),'-m','yt_dlp','--no-playlist','--no-cookies',
            '--no-cache-dir','--write-info-json','--continue','--retries','3','--fragment-retries','3',
            '-f','bv*[height<=1080]+ba/b[height<=1080]','--merge-output-format','mp4',
            '--ffmpeg-location',str(PRIVATE/'tools/ffmpeg'),'-o',str(target.parent/f'{number:02d}-%(id)s.%(ext)s'),
            f'https://www.youtube.com/watch?v={youtube}']
        with (BATCH/f'lecture{number}-download.log').open('a',encoding='utf8') as log:
            result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT)
        if result.returncode or not target.exists():
            update_progress(number,{'stage':'source_unavailable','blockers':[f'Public source download failed; see lecture{number}-download.log'],
                'cookies_used':False,'drm_bypassed':False});raise RuntimeError(f'Lecture {number} public source not obtained')
    update_progress(number,{'stage':'original_available','original_path':target.relative_to(ROOT).as_posix(),
        'source_sha256':digest(target),'cookies_used':False,'drm_bypassed':False,'blockers':[]})

def analyze(number,action,isolated=False):
    """Use the established validator/importer and require an isolated publication gate."""
    from unittest.mock import patch
    import video_lectures_7_10 as previous
    import video_lectures_7_10_isolated as db
    from video_lectures_11_13_isolated import DATABASE
    with patch.object(previous,'ALLOWED',ALLOWED),patch.object(previous,'BATCH',BATCH),\
         patch.object(db,'DATABASE',DATABASE),patch.object(db,'BATCH',BATCH):
        previous.analyze(number,action,isolated)

def prepare_supplementary(number):
    """Read exact bank snapshots for private non-normative candidate review.

    These records add no public mappings and assert no expert verification.
    """
    if number not in (12,13):return
    from local_postgres import ProjectPostgres
    from backend.app.explanations import question_snapshot
    folder=OUTPUT/identity(number)
    core={q['id'] for q in json.loads((folder/'question-review-context.json').read_text(encoding='utf8'))}
    codes=['37'] if number==13 else ['41','45','49','53','57','61']
    rows=[]
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        for item in c.execute('SELECT q.id FROM practice_question q JOIN topic t ON t.id=q.topic_id WHERE t.code=ANY(%s) ORDER BY q.id',(codes,)):
            if item['id'] in core:continue
            q=question_snapshot(c,item['id']);q['rules']=[]
            q['images']=[dict(x) for x in c.execute('''SELECT a.id,a.local_path,a.sha256,m.ordinal
                FROM question_media m JOIN media_asset a ON a.id=m.media_id WHERE m.question_id=%s ORDER BY m.ordinal''',(q['id'],))]
            q['review_scope']='private_candidate_only_no_exact_normative_counterpart'
            rows.append(q)
    target=folder/'supplementary-question-review-context.json'
    if target.exists():
        old=json.loads(target.read_text(encoding='utf8'))
        # Expanding the exact normative context can absorb a supplementary
        # snapshot. Its bank proof must remain identical; retain the old input.
        expected=[q for q in old if q['id'] not in core]
        if expected!=rows:
            raise ValueError('Supplementary bank snapshot changed; do not overwrite reviewed context')
        if old!=rows:
            archive=target.with_name('supplementary-question-review-context-before-expansion.json')
            if not archive.exists():atomic_json(archive,old)
            atomic_json(target,rows)
    else:atomic_json(target,rows)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--lecture',type=int,choices=ALLOWED,required=True)
    parser.add_argument('--action',choices=['acquire','prepare','transcribe','assemble','build','import-dry-run','import-apply','frames','audio-check'],required=True)
    parser.add_argument('--seconds',type=float,nargs='+');parser.add_argument('--name',default='contact-sheet')
    parser.add_argument('--interval',nargs='+');parser.add_argument('--device',choices=['cpu','cuda'],default='cuda')
    parser.add_argument('--isolated',action='store_true');args=parser.parse_args()
    with scope():
        if args.action=='acquire':acquire(args.lecture)
        elif args.action=='prepare':
            pipeline.prepare(args.lecture,extra_sections={12:(1,2,9,12,13,19,28,31,32),13:(2,)}.get(args.lecture,()),include_extra_questions=True)
            prepare_supplementary(args.lecture)
        elif args.action=='transcribe':pipeline.transcribe(args.lecture)
        elif args.action=='assemble':
            from assemble_video_lecture_review import assemble
            assemble(args.lecture)
        elif args.action=='frames':
            from video_lecture_review_tools import sheet
            sheet(args.lecture,args.seconds,args.name)
        elif args.action=='audio-check':
            from video_lecture_review_tools import acoustic
            acoustic(args.lecture,[tuple(map(int,x.split(':'))) for x in args.interval],args.device)
        else:analyze(args.lecture,args.action,args.isolated)

if __name__=='__main__':main()
