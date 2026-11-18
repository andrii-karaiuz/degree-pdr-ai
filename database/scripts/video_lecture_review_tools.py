"""Local evidence extraction and independent acoustic spot checks for lectures 2/3.

No publication, no database writes, no external transcription service.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import wave

from prepare_video_pilot import ROOT, OUTPUT, PRIVATE, digest
from transcribe_video_pilot import atomic_json, split_audio
from video_lectures_2_3 import identity


def frame(number, seconds):
    youtube = identity(number)
    source = PRIVATE/f'video-lectures/originals/{number:02d}-{youtube}.mp4'
    target = OUTPUT/youtube/'review-evidence'/f'frame-{round(seconds*1000):09d}.png'
    target.parent.mkdir(parents=True,exist_ok=True)
    if not target.exists():
        subprocess.run([str(PRIVATE/'tools/ffmpeg/ffmpeg.exe'),'-hide_banner','-loglevel','error',
            '-threads','2','-ss',str(seconds),'-i',str(source),'-frames:v','1','-vf','scale=1280:-1',str(target)],check=True)
    return {'path':target.relative_to(ROOT).as_posix(),'sha256':digest(target),'seconds':seconds}


def sheet(number, seconds, name):
    from PIL import Image,ImageDraw
    rows=(len(seconds)+3)//4
    image=Image.new('RGB',(1280,rows*205),'white')
    draw=ImageDraw.Draw(image)
    evidence=[]
    for i,sec in enumerate(seconds):
        item=frame(number,sec);evidence.append(item)
        with Image.open(ROOT/item['path']) as im:
            im.thumbnail((316,178));x=(i%4)*320;y=(i//4)*205
            image.paste(im,(x,y));draw.text((x+3,y+180),f'{int(sec)//3600:02d}:{int(sec)//60%60:02d}:{int(sec)%60:02d} ({sec}s)',fill='black')
    target=OUTPUT/identity(number)/'review-evidence'/f'{name}.jpg'
    image.save(target,quality=93)
    atomic_json(target.with_suffix('.json'),evidence)
    print(str(target))


def acoustic(number, intervals, device='cpu'):
    """A second local model checks actual clipped audio, never claims human listening."""
    import numpy as np
    os.environ['HF_HUB_OFFLINE']='1'
    os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
    handles=[]
    if os.name=='nt':
        handles.append(os.add_dll_directory(str(PRIVATE/'tools/cuda')))
        os.environ['PATH']=str(PRIVATE/'tools/cuda')+os.pathsep+os.environ.get('PATH','')
    from faster_whisper import WhisperModel
    youtube=identity(number)
    base=OUTPUT/youtube
    manifest=json.loads((base/'analysis-manifest.json').read_text(encoding='utf8'))
    job=ROOT/manifest['canonical_job']
    folder=base/'review-evidence/acoustic'
    folder.mkdir(parents=True,exist_ok=True)
    model=None
    for start,end in intervals:
        target=folder/f'{start}-{end}.json'
        if target.exists():
            print('RESUME '+str(target),flush=True);continue
        audio=target.with_suffix('.wav')
        split_audio(job/'audio.wav',audio,start*1000,end*1000)
        if model is None:
            model=WhisperModel(str(PRIVATE/'asr-models/faster-whisper-medium'),device=device,
                compute_type='int8_float16' if device=='cuda' else 'int8',cpu_threads=4,local_files_only=True)
        with wave.open(str(audio),'rb') as r:
            samples=np.frombuffer(r.readframes(r.getnframes()),dtype='<i2').astype(np.float32)/32768
        segments,info=model.transcribe(samples,language='uk',beam_size=5,word_timestamps=True,vad_filter=True,condition_on_previous_text=False)
        result=[{'start_seconds':start+s.start,'end_seconds':start+s.end,'text':s.text,
            'words':[{'start_seconds':start+w.start,'end_seconds':start+w.end,'word':w.word,'probability':w.probability} for w in s.words or []]} for s in segments]
        atomic_json(target,{'youtube_id':youtube,'source_sha256':manifest['source_sha256'],
            'start_seconds':start,'end_seconds':end,'audio_sha256':digest(audio),'method':'independent_local_asr_spot_check',
            'model':'medium','device':device,'language':'uk','human_listening':False,'segments':result})
        print(json.dumps({'path':str(target),'text':' '.join(s['text'] for s in result)},ensure_ascii=False),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lecture',type=int,choices=(2,3),required=True)
    p.add_argument('--frames',type=float,nargs='+')
    p.add_argument('--name',default='contact-sheet')
    p.add_argument('--audio-check',nargs='+',help='start:end seconds, checked by a second offline model')
    p.add_argument('--device',choices=('cpu','cuda'),default='cpu')
    a=p.parse_args()
    if a.frames:
        sheet(a.lecture,a.frames,a.name)
    if a.audio_check:
        acoustic(a.lecture,[tuple(map(int,x.split(':'))) for x in a.audio_check],a.device)


if __name__=='__main__':
    main()
