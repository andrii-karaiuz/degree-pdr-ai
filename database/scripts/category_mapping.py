"""Source-bound category mapping; all extracted headings/reports stay ignored.

No semantic guessing, category inheritance (BE != B), or exam-content updates.
Default: inspect only. --apply writes additive metadata to the owned local DB.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, re, sys
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter
import pypdfium2 as pdfium
from PIL import Image, ImageDraw
from psycopg.types.json import Jsonb
from import_official import ROOT, sha, write_json
from local_postgres import ProjectPostgres
from postgres_importer import apply_migrations, ImportConflict

CATEGORIES = ('A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T')
PDF = ROOT/'database/raw/POLOTNO-NAKAZ_04_09_2025.pdf'
INDEX = ROOT/'database/generated/full-bank/section-index.json'
BANK = ROOT/'database/generated/quality-release/final-release/bank.json'
TRANSLATION = str.maketrans({'А':'A','В':'B','С':'C','Е':'E','Т':'T'})


def compact(text):
    return re.sub(r'\s+', '', text).upper()


def classify(code, heading):
    """Only explicit heading tokens are categories. Common = pre-supplement block."""
    top = int(code.split('.')[0])
    if 1 <= top <= 39 and 'ДОДАТКОВ' not in heading and 'КАТЕГОР' not in heading:
        return 'common', []
    marker = re.search(r'КАТЕГОРІ[ЙЇ]\s*(.*?)\(', heading)
    if not marker or 'ДОДАТКОВІ ПИТАННЯ' not in heading:
        return 'needs_review', []
    tokens = [s.strip().translate(TRANSLATION) for s in marker[1].split(',')]
    if not tokens or any(t not in CATEGORIES for t in tokens) or len(tokens)!=len(set(tokens)):
        return 'needs_review', []
    return 'specific', tokens


def analyze(out):
    index = json.loads(INDEX.read_text(encoding='utf-8'))
    bank = json.loads(BANK.read_text(encoding='utf-8'))
    pdf_hash = sha(PDF)
    cached = json.loads((INDEX.parent/'pages/source.json').read_text(encoding='utf-8'))
    if cached['sha256'] != pdf_hash: raise ValueError('Index PDF identity differs')
    topics = {t['code']:t['title'] for t in bank['topics']}
    records = bank['records']
    counts = Counter(q['topic_code'] for q in records)
    active = Counter(q['topic_code'] for q in records if q['status']=='confirmed' and q['quality']['eligible_for_general_practice'])
    pdf = pdfium.PdfDocument(str(PDF)); result=[]; crops=[]
    for section in index['sections']:
        code, heading = section['section_id'], section['title']
        if topics.get(code) != heading: raise ValueError('Bank/index heading mismatch: '+code)
        n=section['start']['page']; page=pdf[n-1]; tp=page.get_textpage()
        native=tp.get_text_range();tp.close()
        if compact(code+'.'+heading) not in compact(native): raise ValueError('Heading not found independently in PDF: '+code)
        scope,categories=classify(code,heading)
        # The beginning of the supplementary block is explicitly labelled in PDF.
        cache=json.loads((INDEX.parent/f'pages/{n:04}.json').read_text(encoding='utf-8'))
        lines=[l for l in cache['lines'] if l['top']>=section['start']['top']-.01]
        heading_lines=[]
        for line in lines:
            if heading_lines and re.match(r'^\d+\.\s',line['text']):break
            if heading_lines and not line['text'].isupper():break
            heading_lines.append(line)
        bottom=max(l['bottom'] for l in heading_lines)
        bitmap=page.render(scale=1.8); im=bitmap.to_pil().copy();bitmap.close();page.close()
        crop=im.crop((0,max(0,int((section['start']['top']-5)*1.8)),im.width,int((bottom+6)*1.8)));im.close()
        crop.thumbnail((1000,150));crop_path=out/'headings'/f'{code}.png';crop_path.parent.mkdir(exist_ok=True);crop.save(crop_path)
        crops.append((code,n,crop))
        result.append({'topic_code':code,'source_heading':heading,'scope':scope,'categories':categories,
                       'source_page':n,'end_exclusive':section['end_exclusive'],'question_count':counts[code],
                       'active_count':active[code],'source_pdf_sha256':pdf_hash,
                       'evidence_method':'explicit_heading' if scope=='specific' else 'pre_supplement_common_block_1_39',
                       'heading_pdf_text_match':True,'visual_review':'pending', 'heading_crop':str(crop_path.relative_to(ROOT)).replace('\\','/')})
    pdf.close()
    for batch in range(0,len(crops),13):
        group=crops[batch:batch+13]; sheet=Image.new('RGB',(1060,sum(im.height+35 for _,_,im in group)+20),'white');draw=ImageDraw.Draw(sheet);y=10
        for code,n,im in group:
            draw.text((20,y),f'Section {code} / PDF page {n}',fill='black');y+=22;sheet.paste(im,(20,y));y+=im.height+13
        sheet.save(out/f'heading-sheet-{batch//13+1}.png')
    unknown=[{'source_key':q['source_key'],'topic_code':q['topic_code'],'reason':'unverified_category_scope'} for q in records if next(t for t in result if t['topic_code']==q['topic_code'])['scope']=='needs_review']
    write_json(out/'mapping.json',{'source_pdf_sha256':pdf_hash,'source_bank_sha256':sha(BANK),'category_codes':CATEGORIES,'topics':result})
    write_json(out/'needs-category-review.json',unknown)
    write_json(out/'inactive-questions.json',[{k:q.get(k) for k in ['source_key','body','options','correct_ordinal','status','source_pages','answer_evidence','review_reasons']} for q in records if q['source_key'] in {'53:39','54:24'}])
    with (out/'topic-category-mapping.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=['topic_code','source_heading','scope','categories','source_page','question_count','active_count'])
        writer.writeheader()
        for t in result:writer.writerow({k:','.join(t[k]) if k=='categories' else t[k] for k in writer.fieldnames})
    return {'topics':len(result),'scope_counts':dict(Counter(t['scope'] for t in result)),
            'questions':len(records),'unassigned':len(unknown),'common_questions':sum(t['question_count'] for t in result if t['scope']=='common')}


def apply(mapping_path):
    mapping=json.loads(mapping_path.read_text(encoding='utf-8'))
    if mapping['source_pdf_sha256']!=sha(PDF) or mapping['source_bank_sha256']!=sha(BANK):raise ValueError('Source fingerprint changed')
    if any(t['visual_review']!='verified' for t in mapping['topics']):raise ValueError('Heading visual review incomplete')
    bank_topics={t['code']:t['title'] for t in json.loads(BANK.read_text(encoding='utf-8'))['topics']}
    if len(mapping['topics'])!=len(bank_topics) or {t['topic_code'] for t in mapping['topics']}!=set(bank_topics):raise ValueError('Incomplete or duplicate topic coverage')
    for t in mapping['topics']:
        if bank_topics[t['topic_code']]!=t['source_heading'] or classify(t['topic_code'],t['source_heading'])!=(t['scope'],t['categories']):raise ValueError('Category assignment does not match source heading')
        crop=(ROOT/t['heading_crop']).resolve()
        if not crop.is_relative_to((ROOT/'database/generated').resolve()) or sha(crop)!=t['visual_evidence']['crop_sha256']:raise ValueError('Visual evidence changed')
    sys.path.insert(0,str(ROOT));from backend.tests.test_database_api import snapshot
    db=ProjectPostgres();db.identity()
    with db.connect() as conn:
        before=snapshot(conn)
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('degree-pdr:2025-10-29-225-qa1',0))")
            apply_migrations(conn)
            release=conn.execute("SELECT id FROM bank_release WHERE edition='2025-10-29-225-qa1'").fetchone()
            if not release:raise ValueError('Expected local release not found')
            release=release['id']
            source=conn.execute("SELECT id FROM source_document WHERE release_id=%s AND kind='questions' AND sha256=%s",(release,mapping['source_pdf_sha256'])).fetchone()
            if not source:raise ValueError('Imported source PDF differs')
            for code in CATEGORIES:conn.execute('INSERT INTO vehicle_category(code) VALUES(%s) ON CONFLICT DO NOTHING',(code,))
            for t in mapping['topics']:
                row=conn.execute('SELECT id,title FROM topic WHERE release_id=%s AND code=%s',(release,t['topic_code'])).fetchone()
                if not row or row['title']!=t['source_heading']:raise ValueError('Stored topic differs')
                expected={'topic_id':row['id'],'scope':t['scope'],'source_document_id':source['id'],'source_page':t['source_page'],'source_heading':t['source_heading'],
                          'evidence':{'method':t['evidence_method'],'categories':t['categories'],'pdf_sha256':t['source_pdf_sha256'],'heading_text_match':True,'visual_review':'verified','common_block_boundary':'40','no_cross_category_inheritance':True}}
                old=conn.execute('SELECT topic_id,scope,source_document_id,source_page,source_heading,evidence FROM topic_category_scope WHERE topic_id=%s',(row['id'],)).fetchone()
                if old and old!=expected:raise ImportConflict('Category evidence changed; requires explicit review')
                if not old:conn.execute('INSERT INTO topic_category_scope(topic_id,scope,source_document_id,source_page,source_heading,evidence) VALUES(%s,%s,%s,%s,%s,%s)',
                                       (row['id'],t['scope'],source['id'],t['source_page'],t['source_heading'],Jsonb(expected['evidence'])))
                for code in t['categories']:
                    conn.execute('INSERT INTO question_category(question_id,category_code) SELECT id,%s FROM question WHERE topic_id=%s ON CONFLICT DO NOTHING',(code,row['id']))
            after=snapshot(conn)
            mutable={'vehicle_category','question_category','bank_schema_migration','topic_category_scope'}
            if any(after.get(k)!=v for k,v in before.items() if k not in mutable):raise ValueError('Existing exam content/review data changed')
            expected_links={(q['id'],code) for q in conn.execute('SELECT q.id,t.code FROM question q JOIN topic t ON t.id=q.topic_id WHERE q.release_id=%s',(release,)) for t in mapping['topics'] if t['topic_code']==q['code'] for code in t['categories']}
            actual={(r['question_id'],r['category_code']) for r in conn.execute('SELECT c.* FROM question_category c JOIN question q ON q.id=c.question_id WHERE q.release_id=%s',(release,))}
            if actual!=expected_links:raise ValueError('Question/category mapping differs')
        # Independent reruns must not alter rows, IDs, timestamps or the ledger.
        stats=[]
        for code in CATEGORIES:
            counts=conn.execute('SELECT count(*) AS questions,count(DISTINCT topic_id) AS topics FROM active_question q WHERE release_id=%s AND question_matches_categories(q.id,%s::text[])',(release,[code])).fetchone()
            stats.append({'category':code,**counts})
        return {'database':'degree_pdr_ai','existing_content_and_reviews_unchanged':True,'question_category_links':len(actual),'statistics':stats,'before':before,'after':after}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--out',required=True);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    out=Path(args.out).resolve()
    if not out.is_relative_to((ROOT/'database/generated').resolve()):raise ValueError('Reports must stay in ignored generated storage')
    if args.apply:
        report=apply(out/'mapping.json');write_json(out/'database-report.json',report);print(json.dumps({k:v for k,v in report.items() if k not in ['before','after']},ensure_ascii=True,indent=2))
    else:
        out.mkdir(parents=True,exist_ok=False);report=analyze(out);write_json(out/'analysis.json',report);print(json.dumps(report,indent=2))
