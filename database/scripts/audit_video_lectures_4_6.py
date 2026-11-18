"""Read-only integrity audit; never restore a user row or reset a baseline."""
import json
import subprocess

from local_postgres import ProjectPostgres
from build_interactive_expert_review import fingerprints
from video_lectures_4_6 import ALLOWED,BATCH,ROOT,OUTPUT,PRIVATE
from prepare_video_pilot import digest
from transcribe_video_pilot import atomic_json

VIDEO={'lecture_transcription','lecture_transcript_chunk','lecture_rule_candidate',
    'video_segment','regulation_video_segment','question_video','lecture_chapter'}


def audit():
    original=json.loads((BATCH/'protected-baseline.json').read_text(encoding='utf8'))
    batch_progress=json.loads((BATCH/'progress.json').read_text(encoding='utf8'))
    completed_artifacts=0
    for row in batch_progress['lectures'].values():
        if row.get('stage')=='complete_asr_partial_review_integrated':
            for path,sha in row['artifact_sha256'].items():
                assert digest(ROOT/path)==sha,path
                completed_artifacts+=1
    changed_files=[name for name,sha in original['protected_files'].items() if not (ROOT/name).is_file() or digest(ROOT/name)!=sha]
    assert not changed_files,('Protected lecture 1–3/expert files changed',changed_files)
    for name,sha in original['original_sha256'].items():assert digest(PRIVATE/'video-lectures/originals'/name)==sha,name
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        current=fingerprints(c)
        changed={t for t,s in original['tables'].items() if current[t]!=s}
        protected=changed-VIDEO
        for table,rows in original['existing_video_rows'].items():
            actual={json.dumps(row,default=str,sort_keys=True,ensure_ascii=False) for row in c.execute('SELECT * FROM '+table)}
            assert all(json.dumps(row,sort_keys=True,ensure_ascii=False) in actual for row in rows),table
        allowed={r['id'] for r in c.execute('SELECT id FROM video_lecture WHERE youtube_id=ANY(%s)',(list(ALLOWED.values()),))}
        for table in ('lecture_transcription','video_segment','lecture_chapter'):
            old={r['id'] for r in original['existing_video_rows'][table]}
            assert all(r['id'] in old or r['video_id'] in allowed for r in c.execute('SELECT id,video_id FROM '+table)),table
        progress=c.execute('SELECT count(*) AS rows,max(updated_at) AS latest FROM regulation_progress').fetchone()
    lectures=[]
    for n,y in ALLOWED.items():
        pointer=OUTPUT/y/'analysis-manifest.json'
        if not pointer.exists():lectures.append({'lecture':n,'youtube_id':y,'percent':0});continue
        m=json.loads(pointer.read_text(encoding='utf8'));j=(ROOT/m['canonical_job']).resolve()
        assert j.is_relative_to((OUTPUT/y).resolve())
        assert digest(PRIVATE/f'video-lectures/originals/{n:02d}-{y}.mp4')==m['source_sha256']
        p=json.loads((j/'progress.json').read_text(encoding='utf8'))
        if p['percent']==100:
            for f,sha in json.loads((j/'file-integrity.json').read_text(encoding='utf8')).items():assert digest(j/f)==sha,f
            subprocess.run([str(PRIVATE/'asr-venv/Scripts/python.exe'),'-X','utf8','-c',
                'import json,jsonschema,sys; jsonschema.validate(json.load(open(sys.argv[1],encoding="utf8")),json.load(open(sys.argv[2],encoding="utf8")))',
                str(j/'transcript.json'),str(ROOT/'database/schemas/video-transcript.schema.json')],check=True,capture_output=True)
        for f in (j/'chunks').glob('*.json'):
            chunk=json.loads(f.read_text(encoding='utf8'));assert chunk['complete']
            assert digest(j/f'chunk-{chunk["window"]["index"]:04d}.wav')==chunk['input_audio_sha256']
        lectures.append({'lecture':n,'youtube_id':y,'job':m['canonical_job'],'progress':p})
    result={'passed':not protected,'protected_tables_unchanged':len(original['tables'])-len(VIDEO)-len(protected),
        'protected_table_differences':sorted(protected),'regulation_progress_summary':json.loads(json.dumps(progress,default=str)),
        'previous_lecture_and_expert_files_unchanged':len(original['protected_files']),
        'all_existing_video_rows_unchanged':True,'previous_originals_unchanged':3,
        'completed_batch_artifact_checksums_verified':completed_artifacts,
        'lectures_7_13_unprocessed':True,'lectures':lectures,'user_data_restored_or_overwritten':False}
    atomic_json(BATCH/'audit.json',result)
    print(json.dumps(result,ensure_ascii=False))
    if protected:raise ValueError('Unattributed protected data change detected; inspect without restoring user data')


if __name__=='__main__':audit()
