"""Local audio cross-check of selected screen intervals; resumable, no uploads."""
import json,os,sys,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'database/scripts'))
from hardest_video_inventory import ROOT,OUT,PRIVATE,write

def main():
    os.environ['HF_HUB_OFFLINE']='1';os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
    cuda=ROOT/'database/local-media/tools/cuda'
    handle=os.add_dll_directory(str(cuda));os.environ['PATH']=str(cuda)+os.pathsep+os.environ.get('PATH','')
    from faster_whisper import WhisperModel
    model=WhisperModel(str(ROOT/'database/local-media/asr-models/faster-whisper-large-v3'),device='cuda',compute_type='int8_float16',local_files_only=True)
    records=json.loads((OUT/'verified-selection.json').read_text(encoding='utf8'))['records']
    for i,r in enumerate(records):
        dest=OUT/'audio-check'/f"{r['question_id']}.json"
        if dest.exists():continue
        audio=PRIVATE/r['youtube_id']/f"check-{r['question_id']}.wav"
        start=max(0,r['start_seconds']-5)
        subprocess.run([str(ROOT/'database/local-media/tools/ffmpeg/ffmpeg.exe'),'-hide_banner','-loglevel','error','-y',
            '-ss',str(start),'-i',str(PRIVATE/r['youtube_id']/'source.mp4'),'-t','20','-vn','-ac','1','-ar','16000',str(audio)],check=True)
        import wave,numpy as np
        with wave.open(str(audio),'rb') as w:samples=np.frombuffer(w.readframes(w.getnframes()),dtype='<i2').astype(np.float32)/32768
        segments,info=model.transcribe(samples,language='uk',word_timestamps=True,beam_size=3,vad_filter=True,condition_on_previous_text=False)
        content=[{'start':start+s.start,'end':start+s.end,'text':s.text,'words':[{'start':start+w.start,'end':start+w.end,'text':w.word} for w in s.words or []]} for s in segments]
        captions=json.loads((OUT/(r['youtube_id']+'-subtitles.json')).read_text(encoding='utf8'))
        nearby=[e for e in captions if e['start']<start+20 and e['end']>start and e['text'].strip()]
        write(dest,{'question_id':r['question_id'],'youtube_id':r['youtube_id'],'interval':[start,start+20],
            'asr_engine':'local faster-whisper large-v3','segments':content,'youtube_captions':nearby,
            'status':'audio_crosscheck_candidate','independent_expert_review':False,'published_as_verified_explanation':False})
        print(f"AUDIO {i+1}/{len(records)} {r['source_key']}",flush=True)
    handle.close()

if __name__=='__main__':main()
