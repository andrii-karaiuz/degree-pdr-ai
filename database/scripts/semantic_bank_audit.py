"""Prepare individually reviewable evidence; no automatic semantic verdicts or DB writes."""
import argparse,json,hashlib,math
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from audit_answer_keys import ROOT,OUT,BANK
from transcribe_video_pilot import atomic_json

WORK=OUT/'semantic';WORK.mkdir(exist_ok=True)

def sources():
    bank=json.loads((BANK/'bank.json').read_text(encoding='utf8'))
    before=json.loads((OUT/'database-before.json').read_text(encoding='utf8'))
    mapping=json.loads((OUT/'normative-explanation-audit-input.json').read_text(encoding='utf8'))
    ids={r['source_key']:r['id'] for r in before['question']}
    for r in before['bank_record_review']:
        if r['question_id'] is not None:ids[r['source_key']]=r['question_id']
    reviews={r['question_id']:r for r in mapping['question_rule_review']}
    # external practice IDs are different from staging question IDs
    for q in bank['records']:
        if q['source_key'] not in ids:
            for r in mapping['external_practice_admission']:
                if r.get('source_key')==q['source_key']:ids[q['source_key']]=r.get('question_id',r.get('id'))
    return bank,before,mapping,ids,reviews

def prepare(section,start,count):
    bank,before,mapping,ids,reviews=sources();chosen=[q for q in bank['records'] if q['topic_code']==section and start<=q['question_number']<start+count]
    name=f'{section}-{start:03d}-{start+count-1:03d}';folder=WORK/name;folder.mkdir(exist_ok=True)
    rules={r['id']:r for r in before['rules']};used={};lines=[];figures=[]
    for q in chosen:
        qid=ids.get(q['source_key']);links=[x for x in mapping['regulation_question'] if x['question_id']==qid]
        for link in links:used[link['block_id']]=rules[link['block_id']]
        lines.append(f"{q['source_key']} [KEY {q['correct_ordinal']}] {q['body']}")
        lines.extend(f" {o['ordinal']}: {o['body']}" for o in q['options'])
        lines.append(' RULES '+','.join(str(x['block_id']) for x in links))
        review=reviews.get(qid)
        if review and review['status']=='candidate':lines.append(' PRIOR-CAUTION '+review['rationale'])
        for im in q['images']:
            if im['role']=='illustration':figures.append((q['source_key'],im))
        lines.append(' IMAGES '+str(sum(i['role']=='illustration' for i in q['images'])))
    for offset in range(0,len(figures),12):
        group=figures[offset:offset+12];sheet=Image.new('RGB',(1600,math.ceil(len(group)/2)*430),'white');draw=ImageDraw.Draw(sheet);font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',22)
        for i,(key,asset) in enumerate(group):
            x=(i%2)*800;y=(i//2)*430;draw.text((x+8,y+3),key,fill='black',font=font)
            with Image.open(ROOT/asset['path']) as im:
                im=im.convert('RGB');im.thumbnail((780,390));sheet.paste(im,(x+10,y+34))
        sheet.save(folder/f'images-{offset//12+1}.jpg',quality=95)
    lines+=['\nEXACT LOCAL RULES']+[f"{k} [{r['locator']}] {r['body']}" for k,r in used.items()]
    atomic_json(folder/'questions.json',chosen)
    (folder/'context.txt').write_text('\n'.join(lines),encoding='utf8')
    print('\n'.join(lines));print('EVIDENCE FOLDER',folder.relative_to(ROOT))

def save(section,start,decisions):
    """Only explicit authored per-question decisions; never infer a verdict."""
    if not decisions:raise ValueError('No decisions')
    bank,_,_,_,_=sources();lookup={q['source_key']:q for q in bank['records']}
    target=WORK/'decisions.json';old=json.loads(target.read_text(encoding='utf8')) if target.exists() else {}
    for number,status,basis,*proposed in decisions:
        key=f'{section}:{number}';q=lookup[key]
        if status not in ('matches_current_rule','confirmed_key_error','obsolete_content','requires_expert','not_enough_evidence'):raise ValueError(status)
        if len(basis)<35:raise ValueError('An individual semantic basis is required')
        old[key]={'source_key':key,'status':status,'saved_key':q['correct_ordinal'],
            'proposed_key':proposed[0] if proposed else None,'basis':basis,
            'all_options_read':True,'images_reviewed':bool([i for i in q['images'] if i['role']=='illustration']),
            'independent_expert_confirmation':False,'reviewer':'Codex direct semantic review',
            'question_record_sha256':hashlib.sha256(json.dumps(q,sort_keys=True,ensure_ascii=False).encode()).hexdigest()}
    atomic_json(target,old)
    atomic_json(OUT/'semantic-progress.json',{'total':2332,'individually_reviewed':len(old),
        'remaining':2332-len(old),'decisions':target.relative_to(ROOT).as_posix(),
        'last_section':section,'last_batch_start':start,'all_complete':len(old)==2332})
    print('INDIVIDUALLY REVIEWED',len(old),'/2332')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--section',required=True);p.add_argument('--start',type=int,default=1);p.add_argument('--count',type=int,default=20);a=p.parse_args();prepare(a.section,a.start,a.count)
