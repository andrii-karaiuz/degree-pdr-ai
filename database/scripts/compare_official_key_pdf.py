"""Reproducible, read-only comparison with the official HSC answer PDF."""
import argparse,csv,hashlib,json,subprocess,sys
from collections import defaultdict
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
OUT=ROOT/'database/generated/official-key-comparison/20261116'
PAGE='https://hsc.gov.ua/index/poslugi/vidacha-posvidchennya-vodiya/pitannya-ta-ispit-z-pdr/'
ANSWERS='https://hsc.gov.ua/wp-content/uploads/2025/11/Numer_-vidpovidej-do-nakazu.pdf'
QUESTIONS='https://hsc.gov.ua/wp-content/uploads/2025/11/POLOTNO-NAKAZ_04_09_2025%20%281%29.pdf'


def digest(path):return hashlib.file_digest(path.open('rb'),'sha256').hexdigest()


def fetch():
    import httpx
    OUT.mkdir(parents=True,exist_ok=True);manifest=[]
    with httpx.Client(follow_redirects=True,timeout=90,headers={'User-Agent':'degree-pdr-ai/0.1 educational local project'}) as client:
        for name,url in [('official-answers.pdf',ANSWERS),('official-questions.pdf',QUESTIONS),('official-page.html',PAGE)]:
            target=OUT/name
            with client.stream('GET',url) as response:
                if response.status_code!=200:
                    manifest.append({'url':url,'status':response.status_code,'retrieved_at':datetime.now(timezone.utc).isoformat()})
                    print(name,'HTTP',response.status_code,flush=True);continue
                temporary=target.with_suffix(target.suffix+'.part')
                with temporary.open('wb') as f:
                    for chunk in response.iter_bytes():f.write(chunk)
                if name.endswith('.pdf'):assert temporary.read_bytes()[:4]==b'%PDF'
                temporary.replace(target)
                manifest.append({'url':url,'final_url':str(response.url),'path':target.relative_to(ROOT).as_posix(),
                    'sha256':digest(target),'bytes':target.stat().st_size,'retrieved_at':datetime.now(timezone.utc).isoformat(),
                    'headers':{k:v for k,v in response.headers.items() if k in ('content-type','last-modified','etag','date')}})
                print(name,target.stat().st_size,manifest[-1]['sha256'],flush=True)
    (OUT/'sources.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf8')


def extract():
    """Read scanned cells afresh; existing records supply geometry, NEVER key values."""
    import pypdfium2 as pdfium
    from PIL import ImageOps
    from local_postgres import ProjectPostgres
    bank=json.loads((ROOT/'database/generated/quality-release/final-release/bank.json').read_text(encoding='utf8'))
    expected=next(s['sha256'] for s in bank['source_documents'] if s['kind']=='answers')
    assert digest(OUT/'official-answers.pdf')==expected,'Different edition: old cell geometry cannot be reused'
    controls={q['source_key']:q for q in json.loads((ROOT/'database/generated/ocr-review/controls.json').read_text(encoding='utf8'))}
    pdf=pdfium.PdfDocument(OUT/'official-answers.pdf');pages={};folder=OUT/'cells-v2';folder.mkdir(exist_ok=True)
    rows=[];paths=[]
    for q in bank['records']:
        proof=q.get('answer_evidence',{})
        if proof.get('method')=='external_source_confirmation':continue
        spec=proof.get('details',{}) if proof.get('method')=='explicit_visual_review' else controls[q['source_key']]
        page=spec['source_page'];size=[1987,2807]
        if page not in pages:
            rendered=pdf[page-1].render(scale=size[0]/pdf[page-1].get_width()).to_pil().convert('L')
            pages[page]=rendered
            rendered.save(OUT/f'original-page-{page:02}.png')
        entry={'source_key':q['source_key'],'question_number':q['question_number'],'pdf_page':page,'boxes':{}}
        for kind in ('question','answer'):
            box=spec[kind+'_bbox_px'];entry['boxes'][kind]=box
            image=pages[page].crop((box[0]+3,box[1]+2,box[2]-3,box[3]-2));image=ImageOps.autocontrast(image)
            image=image.resize((image.width*4,image.height*4))
            ink=image.point(lambda v:255 if v<150 else 0).getbbox()
            if ink:image=image.crop(ink)
            image=ImageOps.expand(image,border=20,fill=255)
            path=folder/(q['source_key'].replace(':','-')+'-'+kind+'.png');image.save(path);paths.append(str(path))
        rows.append(entry)
    (OUT/'input.txt').write_text('\n'.join(paths),encoding='utf8')
    (OUT/'cell-geometry.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
    for psm in (8,13):
        target=OUT/f'ocr-v2-{psm}'
        if not target.with_suffix('.tsv').exists():
            print('OCR start',psm,len(paths),'cells',flush=True)
            subprocess.run(['C:/Program Files/Tesseract-OCR/tesseract.exe',str(OUT/'input.txt'),str(target),'-l','eng','--psm',str(psm),'-c','tessedit_char_whitelist=0123456789','tsv'],check=True,stdout=subprocess.DEVNULL,stderr=(OUT/f'ocr-{psm}.log').open('w'))
        words=defaultdict(list)
        with target.with_suffix('.tsv').open(encoding='utf8') as f:
            for row in csv.DictReader(f,delimiter='\t'):
                if row['level']=='5' and row['text'].strip():words[int(row['page_num'])].append((row['text'].strip(),float(row['conf'])))
        for i,row in enumerate(rows):
            for j,kind in enumerate(('question','answer')):
                tokens=words[2*i+j+1];row[f'{kind}_{psm}']=int(tokens[0][0]) if len(tokens)==1 and tokens[0][0].isdigit() else None
                row[f'{kind}_confidence_{psm}']=tokens[0][1] if len(tokens)==1 else None
        (OUT/'ocr-candidates.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
        print('OCR complete',psm,flush=True)
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        saved=c.execute('''SELECT q.id,q.source_key,q.body,a.ordinal AS saved_ordinal FROM practice_question q
            JOIN practice_answer_option a ON a.question_id=q.id AND a.is_correct ORDER BY q.id''').fetchall()
    assert len(saved)==2332 and len({q['source_key'] for q in saved})==2332
    bykey={r['source_key']:r for r in rows};review=[];automatic=[]
    for q in saved:
        cell=bykey.get(q['source_key']);entry={**q,'cell':cell}
        if not cell:entry['reason']='blank_or_missing_official_cell';review.append(entry)
        elif (cell['question_8']==cell['question_13']==cell['question_number'] and
              cell['answer_8']==cell['answer_13']==q['saved_ordinal']):automatic.append(entry)
        else:entry['reason']='ocr_disagreement_or_database_difference';review.append(entry)
    (OUT/'comparison-candidates.json').write_text(json.dumps({'total':len(saved),'ocr_agreements':len(automatic),'review_required':len(review),'review':review,'all':[{**q,'cell':bykey.get(q['source_key'])} for q in saved]},ensure_ascii=False,indent=2),encoding='utf8')
    print('Compared',len(saved),'agreements',len(automatic),'review',len(review),flush=True)


def report():
    import html
    from local_postgres import ProjectPostgres
    candidates=json.loads((OUT/'comparison-candidates.json').read_text(encoding='utf8'))
    decisions=json.loads((OUT/'visual-decisions.json').read_text(encoding='utf8'))
    assert all(r['source_key'] in decisions for r in candidates['review']),'Unresolved cells must not be silently accepted'
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        current={r['source_key']:r['ordinal'] for r in c.execute('''SELECT q.source_key,a.ordinal FROM practice_question q
            JOIN practice_answer_option a ON a.question_id=q.id AND a.is_correct''')}
    rows=[]
    for row in candidates['all']:
        key=row['source_key'];original_saved=row['saved_ordinal']
        if current[key]!=original_saved:
            decision_path=ROOT/'database/generated/user-key-decisions/20261116/database-correction.json'
            decision=json.loads(decision_path.read_text(encoding='utf8')) if decision_path.exists() else {}
            proof=decision.get('proof',{})
            assert (key=='56:17' and original_saved==4 and current[key]==1
                and proof.get('authorizing_user_request') is True and proof.get('user_personally_verified') is True
                and proof.get('old_ordinal')==4 and proof.get('correct_ordinal')==1
                and proof.get('key_pdf_sha256')==digest(OUT/'official-answers.pdf')),'Undocumented key change during comparison'
            row={**row,'saved_ordinal':current[key]}
        cell=row['cell'];manual=decisions.get(key)
        official=manual['official_ordinal'] if manual else cell['answer_13']
        page=manual['pdf_page'] if manual else cell['pdf_page']
        status='unreadable_or_blank' if official is None else 'match' if official==row['saved_ordinal'] else 'mismatch'
        rows.append({'source_key':key,'postgres_id':row['id'],'body':row['body'],'saved_ordinal':row['saved_ordinal'],
            'comparison_snapshot_ordinal':original_saved,'authorized_correction_since_snapshot':current[key]!=original_saved,
            'official_ordinal':official,'status':status,'pdf_page':page,
            'question_number_pdf_page':manual.get('question_number_pdf_page',page) if manual else page,
            'method':manual['method'] if manual else 'fresh_pdf_cell_ocr_two_modes_same_number_and_key',
            'reason':manual.get('reason','') if manual else '',
            'independent_expert_confirmation':False})
    counts={status:sum(r['status']==status for r in rows) for status in ('match','mismatch','unreadable_or_blank')}
    bank=json.loads((ROOT/'database/generated/quality-release/final-release/bank.json').read_text(encoding='utf8'))
    source_questions={q['source_key']:q for q in bank['records']}
    for row in rows:
        original=source_questions[row['source_key']]
        row['question_pdf_pages']=original['source_pages']
        row['saved_option_text']=next(o['body'] for o in original['options'] if o['ordinal']==row['saved_ordinal'])
        row['official_option_text']=next((o['body'] for o in original['options'] if o['ordinal']==row['official_ordinal']),None)
        if row['source_key']=='53:37':row['reason']='PDF ключів містить №2 «Дискові та бездискові», але оригінальне запитання на с. 511 PDF запитань стосується шин, а в PostgreSQL збережено №3 «Камерні і безкамерні». Це розбіжність із таблицею, а не дозвіл замінювати змістовно обґрунтовану відповідь.'
    version={'checked_at':datetime.now(timezone.utc).isoformat(),'official_page':PAGE,'official_order_number':'225',
        'official_order_date':'2025-10-29','order_visually_checked_on_pdf_page':1,
        'database_bank_edition':bank['release']['edition'],'question_pdf_sha256':digest(OUT/'official-questions.pdf'),
        'answer_pdf_sha256':digest(OUT/'official-answers.pdf'),
        'same_original_question_and_answer_files_as_bank':all(digest(OUT/('official-answers.pdf' if s['kind']=='answers' else 'official-questions.pdf'))==s['sha256'] for s in bank['source_documents'])}
    assert version['same_original_question_and_answer_files_as_bank'],'Official source changed: existing cell geometry and decisions cannot be reused'
    version['visual_decisions_sha256']=digest(OUT/'visual-decisions.json')
    result={'format':'degree-pdr-official-key-comparison/1','version':version,'postgres_questions':len(rows),
        'counts':counts,'pdf_pages':11,'fresh_ocr_agreements':candidates['ocr_agreements'],
        'direct_visual_pdf_checks':len(decisions),'database_writes':0,'answer_keys_changed':0,
        'mismatches':[r for r in rows if r['status']=='mismatch'],
        'missing_or_unreadable':[r for r in rows if r['status']=='unreadable_or_blank'],'rows':rows}
    (OUT/'official-comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    with (OUT/'all-2332.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    sections=[]
    for title,items in [('Розбіжності ключів',result['mismatches']),('Немає читабельного ключа',result['missing_or_unreadable'])]:
        body=''.join(f'<tr><td>{html.escape(r["source_key"])}</td><td>{r["saved_ordinal"]}</td><td>{r["official_ordinal"] if r["official_ordinal"] is not None else "не встановлено"}</td><td><a href="official-answers.pdf#page={r["pdf_page"]}">{r["pdf_page"]}</a></td><td>{html.escape(r["reason"] or r["body"])}</td></tr>' for r in items)
        sections.append(f'<h2>{title}</h2><table><tr><th>Номер</th><th>PostgreSQL</th><th>PDF</th><th>Сторінка</th><th>Підстава</th></tr>{body}</table>')
    document='<!doctype html><html lang="uk"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Звірка 2332 ключів із ГСЦ</title><style>body{font:16px/1.6 system-ui;max-width:1100px;margin:30px auto;padding:16px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:10px;text-align:left}a{color:#b31d36}code{overflow-wrap:anywhere}</style><h1>Звірка ключів з офіційним PDF ГСЦ</h1>'
    document+=f'<p>Наказ №225 від 29.10.2025. Усього: {len(rows)}. Збігаються: {counts["match"]}; розходяться: {counts["mismatch"]}; немає читабельного ключа: {counts["unreadable_or_blank"]}. Змін у БД: 0.</p><p><a href="all-2332.csv">Усі 2332 результати CSV</a> · <a href="official-comparison.json">Повний JSON</a> · <a href="official-answers.pdf">Оригінальний PDF ключів</a></p>'
    document+=''.join(sections)+'<h2>Контроль версії</h2><pre>'+html.escape(json.dumps(version,ensure_ascii=False,indent=2))+'</pre><p>Не є незалежним експертним висновком щодо змісту ПДР. Порівнюються лише офіційні номери відповідей. Публічний застосунок цього звіту не віддає.</p></html>'
    (OUT/'REPORT.html').write_text(document,encoding='utf8')
    print(json.dumps({'counts':counts,'mismatches':result['mismatches'],'version_matches':version['same_original_question_and_answer_files_as_bank']},ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--fetch',action='store_true');parser.add_argument('--extract',action='store_true');parser.add_argument('--report',action='store_true');args=parser.parse_args()
    if args.fetch:fetch()
    if args.extract:extract()
    if args.report:report()
