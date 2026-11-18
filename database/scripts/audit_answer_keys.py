"""Read-only whole-bank audit and independent OCR candidates; never approves keys."""
import csv,json,re,subprocess
from pathlib import Path
from collections import Counter,defaultdict
from PIL import Image,ImageOps,ImageDraw
from local_postgres import ProjectPostgres,ROOT
from prepare_video_pilot import digest
from transcribe_video_pilot import atomic_json

OUT=ROOT/'database/generated/answer-key-audit/20261116'
BANK=ROOT/'database/generated/quality-release/final-release'

def snapshot():
    OUT.mkdir(parents=True,exist_ok=True)
    target=OUT/'database-before.json'
    if target.exists():return json.loads(target.read_text(encoding='utf8'))
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        data={t:c.execute('SELECT * FROM '+t).fetchall() for t in
            ('question','answer_option','question_media','media_asset','bank_record_review')}
        data['rules']=c.execute('SELECT b.*,s.number AS section_number FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id WHERE s.revision_id=(SELECT id FROM regulation_revision WHERE is_current)').fetchall()
    atomic_json(target,json.loads(json.dumps(data,default=str)));return data

def ocr():
    data=snapshot();bank=json.loads((BANK/'bank.json').read_text(encoding='utf8'))
    controls={q['source_key']:q for q in json.loads((ROOT/'database/generated/ocr-review/controls.json').read_text(encoding='utf8'))}
    folder=OUT/'ocr';folder.mkdir(exist_ok=True);records=[];paths=[];images={}
    for q in bank['records']:
        proof=q.get('answer_evidence',{});method=proof.get('method')
        if method=='external_source_confirmation':continue
        spec=proof.get('details',{}) if method=='explicit_visual_review' else controls.get(q['source_key'],{})
        page=proof.get('scan_path') if method=='explicit_visual_review' else spec.get('image')
        if not page or not spec.get('answer_bbox_px'):continue
        page=(ROOT/page).resolve()
        if page not in images:images[page]=Image.open(page).convert('L')
        entry={'source_key':q['source_key'],'saved':q['correct_ordinal'],'question_number':q['question_number'],'scan':page.relative_to(ROOT).as_posix(),'boxes':{}}
        for kind in ('question','answer'):
            box=spec[kind+'_bbox_px'];entry['boxes'][kind]=box
            crop=images[page].crop(box);crop=ImageOps.expand(crop,border=8,fill=255);crop=crop.resize((crop.width*3,crop.height*3))
            p=folder/(q['source_key'].replace(':','_')+'-'+kind+'.png');crop.save(p);paths.append(str(p));
        records.append(entry)
    atomic_json(folder/'cells.json',records)
    (folder/'input.txt').write_text('\n'.join(paths),encoding='utf8')
    for psm in (7,13):
        target=folder/f'psm{psm}'
        if not target.with_suffix('.tsv').exists():
            r=subprocess.run(['C:/Program Files/Tesseract-OCR/tesseract.exe',str(folder/'input.txt'),str(target),'-l','eng','--psm',str(psm),'-c','tessedit_char_whitelist=0123456789','tsv'],capture_output=True)
            if r.returncode:raise RuntimeError(r.stderr.decode(errors='replace')[-1000:])
        words=defaultdict(list)
        with target.with_suffix('.tsv').open(encoding='utf8') as f:
            for row in csv.DictReader(f,delimiter='\t'):
                if row['level']=='5' and row['text'].strip():words[int(row['page_num'])].append(row['text'].strip())
        for i,q in enumerate(records):
            for j,kind in enumerate(('question','answer')):
                tokens=words[2*i+j+1];q[f'{kind}_{psm}']=int(tokens[0]) if len(tokens)==1 and tokens[0].isdigit() else None
        atomic_json(folder/'results.json',records);print('OCR',psm,len(records),flush=True)

def audit():
    data=snapshot();bank=json.loads((BANK/'bank.json').read_text(encoding='utf8'));source={r['source_key']:r for r in bank['records']}
    opts=defaultdict(list);media=defaultdict(list)
    for o in data['answer_option']:opts[o['question_id']].append(o)
    assets={m['id']:m for m in data['media_asset']}
    for m in data['question_media']:media[m['question_id']].append(assets[m['media_id']])
    staging={r['source_key']:r for r in data['bank_record_review']};rows=[];groups=defaultdict(list)
    for q in data['question']:
        key=q['source_key'];raw=source[key];options=sorted(opts[q['id']],key=lambda o:o['ordinal']);correct=[o['ordinal'] for o in options if o['is_correct']];issues=[]
        if len(correct)!=1 or [o['ordinal'] for o in options]!=list(range(1,len(options)+1)):issues.append('invalid_options_or_correct_count')
        if correct!=[raw['correct_ordinal']]:issues.append('canonical_database_key_difference')
        if [(o['body'],o['is_correct']) for o in options]!=[(o['body'],o['is_correct']) for o in raw['options']]:issues.append('canonical_database_options_difference')
        if staging[key]['payload']['correct_ordinal']!=raw['correct_ordinal']:issues.append('staging_key_difference')
        if q['body']!=raw['body']:issues.append('source_text_difference')
        imgs=media[q['id']]
        if sorted(m['sha256'] for m in imgs)!=sorted(i['sha256'] for i in raw['images'] if i['role']=='illustration'):issues.append('source_image_association_difference')
        for m in imgs:
            try:
                p=ROOT/m['local_path'];assert digest(p)==m['sha256']
                with Image.open(p) as im:im.verify()
            except Exception:issues.append('image_missing_corrupt_or_hash_changed')
        row={'source_key':key,'id':q['id'],'body':q['body'],'saved_key':correct,'options':options,'images':imgs,'issues':issues,'source_pages':q['source_pages']};rows.append(row)
        groups[(q['body'],tuple(o['body'] for o in options),tuple(sorted(m['sha256'] for m in imgs)))].append(row)
    duplicates=[v for v in groups.values() if len(v)>1 and len({tuple(x['saved_key']) for x in v})>1]
    atomic_json(OUT/'whole-bank-structural.json',{'scope':len(rows),'canonical_records':len(source),'illustrated_questions':sum(bool(x['images']) for x in rows),'structural_issues':sum(bool(x['issues']) for x in rows),'exact_duplicate_key_conflicts':duplicates,'rows':rows,'semantic_all_2332_certified':False,'automatic_changes':0})
    print('STRUCTURAL',len(rows),Counter(i for r in rows for i in r['issues']),len(duplicates))

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('action',choices=('ocr','audit'));a=p.parse_args()
    (ocr if a.action=='ocr' else audit)()
