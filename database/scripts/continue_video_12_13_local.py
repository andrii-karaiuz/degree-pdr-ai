"""Wait for running lecture 12, then process lecture 13 locally, with no publication.

This worker performs only authorized acquisition/preparation/full offline ASR.
Semantic chapters, clip review and publication remain explicitly pending.
It never starts a second ASR process for lecture 12 or modifies earlier lectures.
"""
import json,subprocess,time
from datetime import datetime,timezone
from video_lectures_11_13 import BATCH,ROOT,OUTPUT,PRIVATE,identity,update_progress
from transcribe_video_pilot import atomic_json

def state(number):
    pointer=OUTPUT/identity(number)/'analysis-manifest.json'
    if not pointer.exists():return None
    m=json.loads(pointer.read_text(encoding='utf8'))
    return json.loads((ROOT/m['canonical_job']/'progress.json').read_text(encoding='utf8'))

def run():
    lock=BATCH/'local-worker.lock'
    # Exclusive creation prevents two queued workers from launching lecture 13.
    with lock.open('x',encoding='utf8') as f:
        import os
        json.dump({'pid':os.getpid(),'started_at':datetime.now(timezone.utc).isoformat()},f)
    try:
        log12=BATCH/'lecture12-asr.log'
        while True:
            p=state(12)
            if p and p['percent']==100:
                update_progress(12,{'stage':'full_asr_complete_semantic_review_pending','remaining':['chapters','semantic fragment review','isolated publication gate']})
                break
            age=time.time()-log12.stat().st_mtime
            if age>1800:
                update_progress(12,{'stage':'asr_interruption_needs_resume','blockers':['ASR log unchanged for 30 minutes; inspect process before resuming.']})
                break
            print(json.dumps({'waiting_for_lecture':12,'progress':p,'log_age_seconds':round(age)}),flush=True)
            time.sleep(30)
        command=['-X','utf8',str(ROOT/'database/scripts/video_lectures_11_13.py'),'--lecture','13']
        for action in ('acquire','prepare','transcribe'):
            if action=='transcribe' and state(13) and state(13)['percent']==100:continue
            path=BATCH/f'lecture13-{action}.log'
            # Preparation reads PostgreSQL with the application's psycopg;
            # recognition uses the separate offline CUDA/faster-whisper env.
            python=PRIVATE/'asr-venv/Scripts/python.exe' if action=='transcribe' else ROOT/'.venv/Scripts/python.exe'
            with path.open('a',encoding='utf8') as log:
                result=subprocess.run([str(python),*command,'--action',action],stdout=log,stderr=subprocess.STDOUT,cwd=ROOT)
            if result.returncode:
                update_progress(13,{'stage':'processing_interrupted','blockers':[f'{action} failed; inspect {path.relative_to(ROOT)}']})
                return
        update_progress(13,{'stage':'full_asr_complete_semantic_review_pending','remaining':['chapters','medical content and question/image review','isolated publication gate']})
        from report_video_lectures_11_13 import report
        report()
        atomic_json(BATCH/'local-worker-result.json',{'full_asr_12':state(12),'full_asr_13':state(13),'publications_made':0,'semantic_review_pending':True})
    finally:
        lock.unlink(missing_ok=True)

if __name__=='__main__':run()
