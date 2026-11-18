"""Private, resumable evidence extraction; no publication from OCR alone."""
import argparse,json,os,re,subprocess,sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
ROOT=Path(__file__).resolve().parents[2]
PRIVATE=ROOT/'database/local-media/hardest-questions'
OUT=ROOT/'database/generated/hardest-questions/20261118'
VIDEOS=('-CiGBr0obCI','ALSfH0pr2dI')

def norm(text):return re.sub(r'[^а-яіїєґa-z0-9]+',' ',text.lower()).strip()
def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+'.tmp');temp.write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),encoding='utf8');temp.replace(path)

def ocr(path):
    target=path.with_suffix('.ocr.txt')
    if target.exists():return
    env=dict(os.environ);env['OMP_THREAD_LIMIT']='1'
    p=subprocess.run(['C:/Program Files/Tesseract-OCR/tesseract.exe',str(path),'stdout','--tessdata-dir',str(PRIVATE/'tools/tessdata'),'-l','ukr','--psm','11'],
        env=env,capture_output=True,check=True)
    target.write_text(p.stdout.decode('utf8'),encoding='utf8')

def question_ocr(path):
    target=path.with_suffix('.question.txt')
    if target.exists():return
    from PIL import Image
    im=Image.open(path);im=im.crop((70,265,1260,312)).resize((2380,94))
    tmp=path.with_suffix('.question.png');im.save(tmp)
    env=dict(os.environ);env['OMP_THREAD_LIMIT']='1'
    p=subprocess.run(['C:/Program Files/Tesseract-OCR/tesseract.exe',str(tmp),'stdout','--tessdata-dir',str(PRIVATE/'tools/tessdata'),'-l','ukr','--psm','6'],env=env,capture_output=True,check=True)
    target.write_text(p.stdout.decode('utf8'),encoding='utf8')

def scan(video):
    paths=sorted((PRIVATE/video).glob('frame-*.jpg'))
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i,_ in enumerate(pool.map(ocr,paths)):
            if i%40==0:print(video,'OCR',i,'/',len(paths),flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(question_ocr,paths))
    bank=json.loads((OUT/'bank-snapshot.json').read_text(encoding='utf8'))
    prepared=[(q,norm(q['body'])) for q in bank]
    results=[]
    for path in paths:
        text=path.with_suffix('.ocr.txt').read_text(encoding='utf8');t=norm(text)
        qt=norm(path.with_suffix('.question.txt').read_text(encoding='utf8'))
        words=set(t.split());matches=[]
        for q,body in prepared:
            qw=set(body.split())
            if len(qw)<4:continue
            coverage=len(qw&words)/len(qw)
            if coverage<.65:continue
            pos=t.find(body[:24]);similarity=0
            if pos>=0:similarity=SequenceMatcher(None,body,t[pos:pos+len(body)]).ratio()
            # Similar wording is only a discovery hint, not a verification status.
            option_scores=[len(set(norm(o['body']).split())&words)/max(1,len(set(norm(o['body']).split()))) for o in q['options']]
            body_similarity=SequenceMatcher(None,body,qt).ratio()
            anchor=SequenceMatcher(None,body,t,autojunk=False).find_longest_match()
            aligned=max(0,anchor.b-anchor.a)
            body_similarity=max(body_similarity,SequenceMatcher(None,body,t[aligned:aligned+len(body)],autojunk=False).ratio())
            score=.7*body_similarity+.15*coverage+.15*sum(option_scores)/len(option_scores)
            matches.append({'question_id':q['id'],'source_key':q['source_key'],'body':q['body'],'score':round(score,3),
                'body_coverage':round(coverage,3),'body_similarity':round(body_similarity,3),'option_coverage':option_scores})
        matches.sort(key=lambda x:x['score'],reverse=True)
        if matches and matches[0]['score']>.67:
            results.append({'youtube_id':video,'sample_seconds':(int(path.stem.split('-')[-1])-.5)*30,
                'frame':path.relative_to(ROOT).as_posix(),'ocr':text,'candidates':matches[:4],'status':'candidate'})
    write(OUT/(video+'-frame-candidates.json'),results)
    # Runs are only visual-screen candidates. Manual decisions are stored separately.
    runs=[]
    for r in results:
        key=r['candidates'][0]['source_key']
        if runs and runs[-1]['source_key']==key and r['sample_seconds']-runs[-1]['last_sample']<=90:
            runs[-1]['last_sample']=r['sample_seconds'];runs[-1]['samples']+=1
            if r['candidates'][0]['score']>runs[-1]['evidence']['candidates'][0]['score']:runs[-1]['evidence']=r
        else:runs.append({'source_key':key,'first_sample':r['sample_seconds'],'last_sample':r['sample_seconds'],'samples':1,'evidence':r})
    write(OUT/(video+'-screen-runs.json'),runs)
    print(video,'runs',len(runs),[(r['source_key'],r['first_sample'],r['samples']) for r in runs],flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('video',choices=VIDEOS);a=p.parse_args();scan(a.video)
