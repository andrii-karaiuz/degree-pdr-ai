"""Read-only integrity audit for the last batch; never restores learner data."""
import json
from local_postgres import ProjectPostgres
from build_interactive_expert_review import fingerprints
from video_lectures_11_13 import BATCH,ROOT,OUTPUT,ALLOWED
from prepare_video_pilot import digest
from transcribe_video_pilot import atomic_json

VIDEO={'lecture_transcription','lecture_transcript_chunk','lecture_rule_candidate',
    'video_segment','regulation_video_segment','question_video','lecture_chapter'}

def audit():
    baseline=json.loads((BATCH/'protected-baseline.json').read_text(encoding='utf8'))
    changed_files=[name for name,sha in baseline['protected_lecture_files'].items()
        if not (ROOT/name).is_file() or digest(ROOT/name)!=sha]
    before_video=json.loads((BATCH/'publication-baseline.json').read_text(encoding='utf8'))['existing_video_rows']
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        current=fingerprints(c)
        changed=[t for t in baseline['tables'] if current[t]!=baseline['tables'][t]]
        changed_old_rows=[]
        for table,rows in before_video.items():
            actual={json.dumps(r,default=str,sort_keys=True,ensure_ascii=False) for r in c.execute('SELECT * FROM '+table)}
            if any(json.dumps(r,sort_keys=True,ensure_ascii=False) not in actual for r in rows):changed_old_rows.append(table)
    checked=[]
    for number,youtube in ALLOWED.items():
        pointer=OUTPUT/youtube/'analysis-manifest.json'
        if not pointer.exists():continue
        manifest=json.loads(pointer.read_text(encoding='utf8'));job=ROOT/manifest['canonical_job']
        progress=json.loads((job/'progress.json').read_text(encoding='utf8'))
        if progress['percent']!=100:continue
        for name,sha in json.loads((job/'file-integrity.json').read_text(encoding='utf8')).items():
            if digest(job/name)!=sha:raise ValueError('Completed ASR artifact changed: '+str(job/name))
        if digest(ROOT/f'database/local-media/video-lectures/originals/{number:02d}-{youtube}.mp4')!=manifest['source_sha256']:
            raise ValueError('Original MP4 changed')
        checked.append(number)
    result={'passed':not changed_files and not changed_old_rows and not(set(changed)-VIDEO),
        'changed_tables':changed,'unexpected_protected_table_changes':sorted(set(changed)-VIDEO),
        'protected_lecture_files_changed':changed_files,'preexisting_video_rows_changed':changed_old_rows,
        'originals_and_asr_integrity_verified':checked,'personal_data_restored_or_overwritten':False,
        'production_test_writes':0}
    atomic_json(BATCH/'final-integrity-audit.json',result)
    print(json.dumps(result))
    if not result['passed']:raise ValueError('Inspect differences read-only; never restore personal records')

if __name__=='__main__':audit()
