"""Local proposal/review materials. This never publishes an image selection."""
import argparse
from collections import defaultdict,Counter
import json
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont

ROOT=Path(__file__).resolve().parents[2]
RUN=ROOT/'database/generated/explanation-illustrations'


def prepare():
    data=json.loads((RUN/'inventory.json').read_text(encoding='utf8'))
    art={r['id']:r for r in data['artwork'] if r['status']=='approved'}
    available=[q for q in data['questions'] if q['status']=='verified' and any(r['artwork_ids'] for r in q['rules'])]
    groups=[('signs',90,lambda q:q['source_key'].startswith('33:')),
            ('markings',30,lambda q:q['source_key'].startswith('34:')),
            ('intersections',50,lambda q:q['source_key'].startswith('16.')),
            ('maneuvers',40,lambda q:q['source_key'].startswith('10:')),
            ('priority',40,lambda q:q['source_key'].split(':')[0] in ('3','17','18')),
            ('stopping',50,lambda q:q['source_key'].startswith('15:'))]
    selected=[];seen=set()
    for category,count,predicate in groups:
        buckets=defaultdict(list)
        for q in available:
            if q['id'] not in seen and predicate(q):
                key=next((r['locator'] for r in q['rules'] if r['artwork_ids']),'')
                buckets[key].append(q)
        chosen=[]
        while len(chosen)<count:
            progressed=False
            for bucket in buckets.values():
                if bucket and len(chosen)<count:
                    q=bucket.pop(0);chosen.append(q);seen.add(q['id']);progressed=True
            if not progressed:raise ValueError(('Insufficient pilot group',category,len(chosen),count))
        for q in chosen:
            candidates=[]
            for r in q['rules']:
                for i in r['artwork_ids']:
                    a=art[i]
                    candidates.append({'id':i,'block_id':r['block_id'],'locator':r['locator'],'section':r['section'],
                        'title':a['title'],'note':a['review_note'],'path':a['local_path']})
            selected.append({**q,'category':category,'proposed':candidates,'review_status':'candidate'})
    (RUN/'pilot-proposals.json').write_text(json.dumps(selected,ensure_ascii=False,indent=2),encoding='utf8')
    print(dict(Counter(q['category'] for q in selected)),len(selected))


def sheets(start=0,end=300):
    rows=json.loads((RUN/'pilot-proposals.json').read_text(encoding='utf8'))
    font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',18)
    small=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',16)
    out=RUN/'review-sheets';out.mkdir(exist_ok=True)
    for offset in range(start,end,12):
        sheet=Image.new('RGB',(2400,2280),'#fff');draw=ImageDraw.Draw(sheet)
        for slot,q in enumerate(rows[offset:min(offset+12,end)]):
            x,y=slot%3*800,slot//3*570
            draw.text((x+8,y+2),f"{offset+slot+1:03d} {q['source_key']} | {q['category']} | qid={q['id']}",font=font,fill='black')
            for line in range(3):draw.text((x+8,y+25+20*line),q['body'][line*77:(line+1)*77],font=small,fill='black')
            answer=next(o['body'] for o in q['options'] if o['is_correct'])
            for line in range(2):draw.text((x+8,y+89+20*line),'✓ '+answer[line*73:(line+1)*73],font=small,fill='#004000')
            for side,path in enumerate([q['images'][0]['local_path'] if q['images'] else None,q['proposed'][0]['path']]):
                draw.text((x+8+side*398,y+133),'ЗАПИТАННЯ' if side==0 else f"КАНДИДАТ {q['proposed'][0]['id']} {q['proposed'][0]['locator']}",font=font,fill='black')
                if path and not path.endswith('.svg'):
                    with Image.open(ROOT/path) as im:
                        im=im.convert('RGB');im.thumbnail((384,235),Image.Resampling.LANCZOS)
                        sheet.paste(im,(x+side*398+(398-im.width)//2,y+163+(235-im.height)//2))
            text=q['evidence'].get('rationale',q['rationale'])
            for line in range(5):draw.text((x+8,y+406+20*line),text[line*77:(line+1)*77],font=small,fill='black')
            ids='Варіанти: '+', '.join(f"{r['id']}:{r['locator']}" for r in q['proposed'])
            for line in range(2):draw.text((x+8,y+512+20*line),ids[line*84:(line+1)*84],font=small,fill='#333')
        sheet.save(out/f'pilot-{offset//12+1:02d}.jpg',quality=93)
    print('Review sheets ready')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['prepare','sheets']);args=parser.parse_args()
    globals()[args.action]()
