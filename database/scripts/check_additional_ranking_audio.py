"""Local, resumable speech/caption cross-check for all 100 reviewed screens."""
import json,os,subprocess,sys,wave
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from hardest_video_inventory import write
OUT=ROOT/'database/generated/hardest-questions/PgW2PEgoUnA'
PRIVATE=ROOT/'database/local-media/hardest-questions/PgW2PEgoUnA'


def main():
    os.environ['HF_HUB_OFFLINE']='1';os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
    cuda=ROOT/'database/local-media/tools/cuda'
    handle=os.add_dll_directory(str(cuda));os.environ['PATH']=str(cuda)+os.pathsep+os.environ.get('PATH','')
    from faster_whisper import WhisperModel
    import numpy as np
    model=WhisperModel(str(ROOT/'database/local-media/asr-models/faster-whisper-large-v3'),device='cuda',compute_type='int8_float16',local_files_only=True)
    mapping=json.loads((OUT/'reviewed-mapping.json').read_text(encoding='utf8'))
    records=sorted(mapping['records']+mapping['unresolved'],key=lambda r:r['video_position'])
    captions=json.loads((OUT/'subtitles.json').read_text(encoding='utf8'))
    for r in records:
        path=OUT/'audio-check'/f"{r['video_position']:03d}.json"
        if path.exists():continue
        start=max(0,r['first_appearance_bracket'][0]);audio=PRIVATE/f"check-{r['video_position']:03d}.wav"
        subprocess.run([str(ROOT/'database/local-media/tools/ffmpeg/ffmpeg.exe'),'-hide_banner','-loglevel','error','-y',
            '-ss',str(start),'-i',str(PRIVATE/'source.mp4'),'-t','18','-vn','-ac','1','-ar','16000',str(audio)],check=True)
        with wave.open(str(audio),'rb') as w:samples=np.frombuffer(w.readframes(w.getnframes()),dtype='<i2').astype(np.float32)/32768
        segments,info=model.transcribe(samples,language='uk',word_timestamps=True,beam_size=3,vad_filter=True,condition_on_previous_text=False)
        content=[{'start':start+s.start,'end':start+s.end,'text':s.text,'words':[{'start':start+w.start,'end':start+w.end,'text':w.word} for w in s.words or []]} for s in segments]
        nearby=[e for e in captions if e['start']<start+18 and e['end']>start and e['text'].strip()]
        write(path,{'video_position':r['video_position'],'interval':[start,start+18],'asr_engine':'offline faster-whisper large-v3',
            'segments':content,'source_captions':nearby,'status':'audio_crosscheck','independent_expert_review':False})
        print('AUDIO',r['video_position'],'/ 100',flush=True)
    handle.close()


if __name__=='__main__':main()
