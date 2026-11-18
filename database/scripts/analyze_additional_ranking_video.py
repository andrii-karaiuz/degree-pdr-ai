"""Resumable local frame/caption discovery. No DB writes or automatic approvals.

OCR produces candidates only. The separate visual mapping review must identify
the bank image as well as the question before an editorial candidate is added.
"""
import argparse,hashlib,json,os,subprocess
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path
from PIL import Image,ImageDraw
from hardest_video_inventory import ROOT,write,norm

VIDEO='PgW2PEgoUnA'
PRIVATE=ROOT/'database/local-media/hardest-questions'/VIDEO
OUT=ROOT/'database/generated/hardest-questions'/VIDEO
BANK=ROOT/'database/review-ui/ranking-selection/bank.json'
TESSDATA=ROOT/'database/local-media/hardest-questions/tools/tessdata'


def ocr_frame(path):
    target=path.with_suffix('.ocr.txt')
    if target.exists():return
    # Only the shared test page is evidence; presenter/QR banners are irrelevant.
    with Image.open(path) as im:
        im=im.crop((465,0,894,720)).resize((858,1440))
        scratch=path.with_suffix('.crop.png');im.save(scratch)
    env=dict(os.environ);env['OMP_THREAD_LIMIT']='1'
    result=subprocess.run(['C:/Program Files/Tesseract-OCR/tesseract.exe',str(scratch),'stdout',
        '--tessdata-dir',str(TESSDATA),'-l','ukr','--psm','11'],env=env,capture_output=True,check=True)
    target.write_text(result.stdout.decode('utf8'),encoding='utf8')
    scratch.unlink()


def ocr():
    paths=sorted(PRIVATE.glob('frame-*.jpg'))
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i,_ in enumerate(pool.map(ocr_frame,paths)):
            if i%50==0:print('OCR',i,'/',len(paths),flush=True)


def discover():
    bank=json.loads(BANK.read_text(encoding='utf8'))['questions']
    prepared=[(q,norm(q['body']),set(norm(q['body']).split())) for q in bank]
    cache={};rows=[]
    for path in sorted(PRIVATE.glob('frame-*.jpg')):
        text=path.with_suffix('.ocr.txt').read_text(encoding='utf8');fold=norm(text)
        if fold not in cache:
            words=set(fold.split());matches=[]
            for q,body,qwords in prepared:
                coverage=len(qwords&words)/max(1,len(qwords))
                if coverage<.52:continue
                anchor=SequenceMatcher(None,body,fold,autojunk=False).find_longest_match()
                aligned=max(0,anchor.b-anchor.a)
                similarity=SequenceMatcher(None,body,fold[aligned:aligned+len(body)],autojunk=False).ratio()
                exact=body in fold
                opts=[len(set(norm(o['body']).split())&words)/max(1,len(set(norm(o['body']).split()))) for o in q['options']]
                score=.72*(1 if exact else similarity)+.14*coverage+.14*sum(opts)/len(opts)
                matches.append({'question_id':q['id'],'source_key':q['source_key'],'score':round(score,4),
                    'body_exact':exact,'body_similarity':round(similarity,4),'body_coverage':round(coverage,4),
                    'options_coverage':opts,'body':q['body']})
            cache[fold]=sorted(matches,key=lambda x:-x['score'])[:6]
        rows.append({'sample_seconds':(int(path.stem.split('-')[-1])-.5)*10,
            'frame':path.relative_to(ROOT).as_posix(),'ocr':text,'candidates':cache[fold]})
    write(OUT/'frame-candidates.json',rows)
    runs=[]
    for r in rows:
        best=r['candidates'][0] if r['candidates'] else None
        # Equal stems remain a group until manual visual matching chooses a bank
        # variant, rather than flickering between identical stems on each sample.
        key=norm(best['body']) if best and best['score']>.64 else '?'
        if runs and runs[-1]['group']==key:
            runs[-1]['last_sample']=r['sample_seconds'];runs[-1]['samples']+=1
            if best and best['score']>runs[-1]['evidence'].get('candidates',[{'score':0}])[0]['score']:runs[-1]['evidence']=r
        else:runs.append({'group':key,'first_sample':r['sample_seconds'],'last_sample':r['sample_seconds'],'samples':1,'evidence':r})
    write(OUT/'screen-runs.json',runs)
    print('Frames:',len(rows),'unique OCR:',len(cache),'runs:',len(runs),flush=True)
    for i,r in enumerate(runs,1):print(i,r['first_sample'],r['last_sample'],[(x['source_key'],x['score']) for x in r['evidence']['candidates'][:3]],flush=True)


def contacts():
    runs=json.loads((OUT/'screen-runs.json').read_text(encoding='utf8'))
    bank=json.loads(BANK.read_text(encoding='utf8'))['questions'];by={q['id']:q for q in bank}
    for page in range((len(runs)+11)//12):
        sheet=Image.new('RGB',(1800,4*420),'white');draw=ImageDraw.Draw(sheet)
        for cell,r in enumerate(runs[page*12:page*12+12]):
            x,y=(cell%3)*600,(cell//3)*420;best=r['evidence']['candidates']
            draw.text((x+5,y+3),f"RUN {page*12+cell+1} {r['first_sample']}..{r['last_sample']}s "+' / '.join(x['source_key'] for x in best[:3]),fill='black')
            with Image.open(ROOT/r['evidence']['frame']) as im:
                im=im.crop((465,0,894,720));im.thumbnail((280,390));sheet.paste(im,(x,y+25))
            if best:
                q=by[best[0]['question_id']]
                if q['images']:
                    path=BANK.parent/q['images'][0]['path']
                    with Image.open(path) as im:
                        im=im.convert('RGB');im.thumbnail((310,340));sheet.paste(im,(x+280,y+50))
                draw.text((x+285,y+28),'BANK '+q['source_key'],fill='black')
        sheet.save(OUT/f'contacts-{page+1:02d}.jpg',quality=90)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['ocr','discover','contacts']);a=p.parse_args()
    globals()[a.stage]()
