"""Resume local ASR sequentially for 7–10, saving an independent log per lecture.

Acquisition is separate. No publication and no learner-record access.
"""
import json
import subprocess
import sys

from video_lectures_7_10 import ALLOWED, BATCH, ROOT, PRIVATE, update_progress
from transcribe_video_pilot import atomic_json


def main():
    for number,youtube in ALLOWED.items():
        source=PRIVATE/f'video-lectures/originals/{number:02d}-{youtube}.mp4'
        if not source.exists():
            update_progress(number,{'stage':'source_missing','blockers':['Original MP4 not available; no transcript invented']})
            continue
        driver=ROOT/'database/scripts/video_lectures_7_10.py'
        with (BATCH/f'lecture{number}-prepare.log').open('a',encoding='utf8') as log:
            prepared=subprocess.run([sys.executable,'-X','utf8',str(driver),'--lecture',str(number),'--action','prepare'],stdout=log,stderr=subprocess.STDOUT)
        if prepared.returncode:
            update_progress(number,{'stage':'preparation_failed','blockers':[f'Inspect lecture{number}-prepare.log']})
            continue
        with (BATCH/f'lecture{number}-decode.log').open('a',encoding='utf8') as log:
            decode=subprocess.Popen([str(PRIVATE/'tools/ffmpeg/ffmpeg.exe'),'-hide_banner','-loglevel','error','-threads','2','-i',str(source),'-f','null','-'],stdout=log,stderr=subprocess.STDOUT)
            with (BATCH/f'lecture{number}-asr.log').open('a',encoding='utf8') as asr:
                result=subprocess.run([str(PRIVATE/'asr-venv/Scripts/python.exe'),'-X','utf8',str(driver),'--lecture',str(number),'--action','transcribe'],stdout=asr,stderr=subprocess.STDOUT)
            decoded=decode.wait()
        atomic_json(BATCH/f'lecture{number}-processing-exit.json',{'asr':result.returncode,'full_decode':decoded})
        if result.returncode or decoded:
            update_progress(number,{'stage':'processing_needs_review','blockers':[f'ASR exit {result.returncode}; decode exit {decoded}']})
        print(json.dumps({'lecture':number,'asr_exit':result.returncode,'decode_exit':decoded}),flush=True)


if __name__=='__main__':main()
