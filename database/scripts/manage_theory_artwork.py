"""Resume the existing illustration pipeline, sequentially, for sections 2–34.

The original table, importer, file store and UI are reused. Inventory/fetch do
not approve content; finalize requires a per-image visual review document.
"""
import argparse
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from difflib import SequenceMatcher
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urljoin, urlsplit, quote
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont
from local_postgres import ProjectPostgres
from prepare_theory_illustrations import ROOT, digest
from fetch_section1_artwork import write_json
sys.path.insert(0,str(ROOT))
from backend.app.theory_illustrations import TheoryImageStore, svg_dimensions
from import_theory_illustrations import import_catalog

BASE=ROOT/'database/generated/theory-illustrations'
RUN=BASE/'sections-2-11'
DOC=ROOT/'docs/illustrations'

def batch_run(section):
    if section==34:return BASE/'sections-34'
    return BASE/('sections-12-33' if section>=12 else 'sections-2-11')


def canonical(text):
    return re.sub(r'[^a-zа-яіїєґ0-9]','',text.casefold())


def section_blocks(section):
    with ProjectPostgres().connect() as conn:
        return conn.execute('''SELECT b.*,s.number AS section_number,r.edition_date,r.source_sha256,
          regulation_illustration_point_code(b.id) AS point_code FROM regulation_block b
          JOIN regulation_section s ON s.id=b.section_id JOIN regulation_revision r ON r.id=b.revision_id
          WHERE s.number=%s AND r.is_current ORDER BY b.position''',(section,)).fetchall()


def json_ready(value):
    return json.loads(json.dumps(value,default=str,ensure_ascii=False))


def sign_definitions(blocks):
    """Only heading numbers, never numbers mentioned later in a definition."""
    result={}
    for block in blocks:
        if block['kind']!='clause' or not block['number']:continue
        match=re.match(r'^[\d.,\s–і-]+',block['body'])
        if not match or not block['body'][match.end():].startswith(('“','«','"')):continue
        heading=match[0]
        codes=set(re.findall(r'\d+(?:\.\d+)+',heading))
        for start,end in re.findall(r'(\d+(?:\.\d+)+)\s*[-–]\s*(\d+(?:\.\d+)+)',heading):
            a,b=start.split('.'),end.split('.')
            if a[:-1]==b[:-1] and int(a[-1])<=int(b[-1]) and int(b[-1])-int(a[-1])<100:
                codes.update('.'.join(a[:-1]+[str(n)]) for n in range(int(a[-1]),int(b[-1])+1))
        for code in codes:
            if code in result and result[code]['locator']!=block['locator']:raise ValueError('Ambiguous sign definition: '+code)
            result[code]=block
    return result


def inventory(section):
    out=BASE/f'section-{section}'
    out.mkdir(exist_ok=True)
    (out/'evidence').mkdir(exist_ok=True)
    page=f'https://green-way.com.ua/uk/dovidniki/pdr/rozdil-{42 if section==34 else section}'
    html=batch_run(section)/('markings.html' if section==34 else f'section-{section}.html')
    if not html.exists():
        subprocess.run(['curl.exe','--fail','--location','--silent','--show-error','--retry','2','--connect-timeout','15','--max-time','60',page,'--output',str(html)],check=True)
    blocks=json_ready(section_blocks(section))
    write_json(out/'source-blocks.json',blocks)
    soup=BeautifulSoup(html.read_text(encoding='utf8'),'html.parser')
    signs=sign_definitions(blocks) if section==33 else None
    rows=[];contexts=[];current=None;seen=set()
    for paragraph in soup.select('div.paragraph[id]'):
        text=paragraph.find('div',class_='text',recursive=False)
        if text is None:continue
        body=text.get_text(' ',strip=True)
        marking_overview=None
        if section==34:
            # Publisher URL numbering differs from the official section.
            # Use the normative heading span, never a number in a cross-reference.
            if paragraph['id']=='paragraph_opis-gorizontalnoi-rozmitki-1':marking_overview='n2366'
            elif paragraph['id']=='paragraph_opis-vertikalna-rozmitka-1':marking_overview='n2427'
            else:
                heading=text.select_one('.pdd-red')
                identity=re.match(r'^(\d+(?:\.\d+)+)',heading.get_text(strip=True) if heading else body)
                if not identity:continue
                current=identity[1]
        if signs is not None:
            first=paragraph.select_one('.img-pdd img')
            if first is None:continue
            label=first.get('alt','')
            identity=re.match(r'^(\d+(?:\.\d+)+)',label)
            if not identity:
                span=first.parent.find('span')
                identity=re.match(r'^(\d+(?:\.\d+)+)',span.get_text(strip=True) if span else '')
            if not identity:raise ValueError('Sign lacks exact numeric identity: '+paragraph['id'])
            current=identity[1]
        numeric=re.match(r'^(\d+(?:\.\d+)+(?:-\d+)?)\.?\s',body) if signs is None else None
        if numeric:current=numeric[1]
        inserted=re.match(r'^(\d+(?:\.\d+)+)\s+(\d+)\s*\.',body)
        if inserted:current=inserted[1]+'-'+inserted[2]
        if marking_overview:current='34'
        if not current or (section not in (33,34) and not current.startswith(str(section)+'.')):continue
        label=re.match(r'^([а-яіїєґ])\)',body)
        candidates=([signs[current]] if current in signs else []) if signs is not None else [b for b in blocks if b['kind'] not in ('editorial','group') and b['body'] and (b['point_code']==current or (b['point_code'] or '').startswith(current+' '))]
        if marking_overview:candidates=[b for b in blocks if b['locator']==marking_overview]
        if label:candidates=[b for b in candidates if b['number']==label[1]+')' or b['point_code']==current+' '+label[1]+')']
        chunks=[p.get_text(' ',strip=True) for p in text.find_all('p')]
        if not chunks:chunks=[body]
        matches=[]
        for b in candidates:
            original=canonical(b['body'])
            if original and original in canonical(body):matches.append(b)
        # Number/subpoint and full normative context constrain any comparison.
        # Similar wording alone never approves a binding or a depiction.
        if signs is not None:matches=candidates
        if not matches and candidates:
            scores=[(SequenceMatcher(None,canonical(body),canonical(b['body']),autojunk=False).ratio(),b) for b in candidates]
            scores.sort(key=lambda entry:entry[0],reverse=True)
            matches=[scores[0][1]]
        pictures=[]
        for image in paragraph.select('img'):
            if image.find_parent('div',class_='paragraph') is not paragraph:continue
            if image.find_parent('div',class_='info-pdd') or image.find_parent(class_='comment_question'):continue
            raw=image.get('data-src') or image.get('src','')
            if '/storage/app/media/books/' not in raw:continue
            if not (image.find_parent(class_='img-pdd') or image.find_parent('div',class_='text') is text):continue
            url=urljoin(page,raw)
            if Path(urlsplit(url).path).suffix.lower() not in ('.jpg','.jpeg','.png','.webp','.svg','.gif'):continue
            pictures.append((image,url))
        if not pictures:continue
        if not matches:raise ValueError('No normative candidate: '+paragraph['id']+' '+body[:100])
        contexts.append({'context':paragraph['id'],'point':current,'source_text':body,'candidates':[{'locator':b['locator'],'point_code':b['point_code'],'body':b['body']} for b in matches]})
        for image,url in pictures:
            b=matches[-1]  # final paragraph before the source illustration group
            key=(b['locator'],url)
            if key in seen:continue
            seen.add(key)
            assets=[]
            for attr in ('data-original','data-full','data-src','src'):
                value=image.get(attr,'')
                if value and not value.startswith('data:'):assets.append(urljoin(page,value))
            for attr in ('data-srcset','srcset'):
                assets.extend(urljoin(page,entry.strip().split()[0]) for entry in image.get(attr,'').split(',') if entry.strip())
            link=image.find_parent('a',href=True)
            if link and Path(urlsplit(link['href']).path).suffix.lower() in ('.jpg','.jpeg','.png','.webp','.svg'):assets.append(urljoin(page,link['href']))
            assets=list(dict.fromkeys(u for u in assets if urlsplit(u).hostname=='green-way.com.ua' and '/storage/app/media/books/' in u))
            exact=any(canonical(b['body']) in canonical(chunk) for chunk in chunks)
            if signs is not None:exact=False  # Exact number is an identity, not visual approval.
            code=f'gw-s{section}-{digest(url)[:14]}-{b["locator"]}'
            rows.append({'code':code,'section':section,'point_code':b['point_code'],'locator':b['locator'],
                         'body_sha256':digest(b['body']),'title':image.get('alt','').removeprefix('ПДР: ').strip() or b['point_code'],
                         'source_url':url,'context_url':page+'#'+paragraph['id'],'source_context':paragraph['id'],
                         'source_text':body,'local_text':b['body'],'binding_candidates':[m['locator'] for m in matches],
                         'text_match':'exact_normalized' if exact else 'requires_review',
                         'candidates':assets,'status':'unavailable','copyright_holder':'Green-Way — публікатор; авторське позначення перевіряється на оригіналі.',
                         'usage_permission':'Використання для degree-pdr-ai за дорученням користувача; погодження авторів через автошколу.',
                         'permission_url':None,'local_path':None})
    data={'format':'degree-pdr-illustrations/1','section':section,'edition_date':blocks[0]['edition_date'],
          'source_sha256':blocks[0]['source_sha256'],'source_page':page,'page_sha256':digest(html.read_text(encoding='utf8')),'items':rows}
    write_json(out/'source-inventory.json',data)
    write_json(out/'source-contexts.json',contexts)
    print(json.dumps({'section':section,'inventory':len(rows),'contexts':len(contexts),'text_review_count':sum(r['text_match']!='exact_normalized' for r in rows)},ensure_ascii=True),flush=True)
    return data


def existing_urls():
    result={}
    for path in BASE.glob('section-*/catalog.json'):
        for row in json.loads(path.read_text(encoding='utf8'))['items']:
            source=row.get('original_path') or row.get('local_path')
            if source and (ROOT/source).is_file():result[row['source_url']]=source
            for prefix,key,hash_key in [('sha256:','local_path','sha256'),('original-sha256:','original_path','original_sha256')]:
                if row.get(key) and row.get(hash_key) and (ROOT/row[key]).is_file():result.setdefault(prefix+row[hash_key],row[key])
    for path in BASE.glob('section-*/downloaded-artwork.json'):
        for row in json.loads(path.read_text(encoding='utf8'))['items']:
            if row.get('decoded') and (ROOT/row['original_path']).is_file():result[row.get('original_url') or row['source_url']]=row['original_path']
    return result


def decode_original(path):
    raw=path.read_bytes()
    if path.suffix=='.svg':
        # Some publisher SVG files merely wrap an embedded PNG. Extract those
        # exact bytes; this is not rasterization or replacement artwork.
        root=ET.fromstring(raw)
        payloads=[value for node in root.iter() for key,value in node.attrib.items() if key.split('}')[-1]=='href' and value.startswith(('data:image/png;base64,','data:img/png;base64,'))]
        if payloads:
            if len(payloads)!=1 or any(node.tag.split('}')[-1] not in ('svg','image') for node in root.iter()):
                raise ValueError('Inspect composite SVG manually; never discard vector layers or marks')
            rendered=base64.b64decode(payloads[0].split(',',1)[1],validate=True)
            with Image.open(io.BytesIO(rendered)) as image:image.load();size=image.size
            suffix='.png'
        else:
            size=svg_dimensions(raw);rendered=raw;suffix='.svg'
    else:
        with Image.open(io.BytesIO(raw)) as image:
            image.load();size=image.size
            if getattr(image,'n_frames',1)>1:raise ValueError('Animated source requires a separate reviewed decision')
            if path.suffix=='.gif':
                encoded=io.BytesIO();image.convert('RGBA').save(encoded,format='PNG');rendered=encoded.getvalue();suffix='.png'
            else:rendered=raw;suffix=path.suffix
    return raw,rendered,suffix,size


def fetch_one(row,cache):
    row={**row,'downloads':[]}
    best=None
    for url in row['candidates']:
        path=ROOT/cache[url] if url in cache else BASE/'assets'/('source-'+digest(url)[:24]+Path(urlsplit(url).path).suffix.lower())
        if not path.exists():
            temporary=path.with_suffix(path.suffix+'.tmp')
            result=subprocess.run(['curl.exe','--fail','--location','--silent','--show-error','--retry','2','--retry-delay','2','--connect-timeout','15','--max-time','60',quote(url,safe=':/?&=%#'),'--output',str(temporary)],capture_output=True)
            if result.returncode:
                row['downloads'].append({'url':url,'error':result.stderr.decode(errors='replace')[:300]});continue
            temporary.replace(path)
        try:
            raw,rendered,suffix,size=decode_original(path)
            sha=hashlib.sha256(rendered).hexdigest()
            # A shared content-addressed file may be used by many text blocks.
            existing=ROOT/cache['sha256:'+sha] if 'sha256:'+sha in cache else next((p for p in (BASE/'section-1/assets'/f'{sha}{suffix}',BASE/'assets'/f'{sha}{suffix}') if p.exists()),None)
            served=existing or BASE/'assets'/f'{sha}{suffix}'
            if not served.exists():served.write_bytes(rendered)
            # Keep a single byte-identical original: rename a just-downloaded
            # source to its hash, or reuse the existing original path.
            if raw==rendered and path.parent==BASE/'assets' and path.name.startswith('source-'):
                if path!=served:path.unlink()
                path=served
            original_key='original-sha256:'+hashlib.sha256(raw).hexdigest()
            if original_key in cache and (ROOT/cache[original_key]).is_file():
                canonical_original=ROOT/cache[original_key]
                if path!=canonical_original and path.parent==BASE/'assets' and path.name.startswith('source-'):path.unlink()
                path=canonical_original
            asset={'original_url':url,'original_path':path.relative_to(ROOT).as_posix(),'original_sha256':hashlib.sha256(raw).hexdigest(),
                   'local_path':served.relative_to(ROOT).as_posix(),'sha256':sha,'width':size[0],'height':size[1],'bytes':len(raw),'served_bytes':len(rendered)}
            row['downloads'].append({'url':url,**asset})
            if best is None or size[0]*size[1]>best['width']*best['height']:best=asset
        except Exception as error:
            row['downloads'].append({'url':url,'error':(type(error).__name__+': '+str(error))[:300]})
    row['decoded']=best is not None
    if best:row.update(best)
    return row


def sheets(section,rows):
    out=BASE/f'section-{section}'/'evidence'
    font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',18)
    vectors=[r for r in rows if r.get('decoded') and r['local_path'].endswith('.svg')]
    if vectors:
        from playwright.sync_api import sync_playwright
        (out/'vectors').mkdir(exist_ok=True)
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
            page=browser.new_page(viewport={'width':640,'height':640})
            for row in vectors:
                preview=out/'vectors'/f"{row['sha256']}.png"
                if preview.exists():continue
                data=base64.b64encode((ROOT/row['local_path']).read_bytes()).decode()
                page.set_content(f'<style>body{{margin:0}}img{{width:600px;height:600px;object-fit:contain}}</style><img src="data:image/svg+xml;base64,{data}">')
                page.locator('img').evaluate('(i)=>i.decode()')
                page.locator('img').screenshot(path=str(preview))
            browser.close()
    entries=[(index,row) for index,row in enumerate(rows,1) if row.get('decoded')]
    for offset in range(0,len(entries),12):
        sheet=Image.new('RGB',(1800,1520),'#f6f6f6');draw=ImageDraw.Draw(sheet)
        for slot,(index,row) in enumerate(entries[offset:offset+12]):
            x,y=slot%3*600,slot//3*380
            draw.text((x+7,y+3),f"{index:03d} {row['point_code']} {row['locator']}",font=font,fill='black')
            label=row['local_text']
            for line in range(2):draw.text((x+7,y+25+line*21),label[line*57:(line+1)*57],font=font,fill='black')
            preview=out/'vectors'/f"{row['sha256']}.png" if row['local_path'].endswith('.svg') else ROOT/row['local_path']
            with Image.open(preview) as image:
                image.thumbnail((582,294),Image.Resampling.LANCZOS)
                sheet.paste(image,(x+(600-image.width)//2,y+78))
        sheet.save(out/f'review-{offset//12+1:02d}.jpg',quality=93)


def fetch(section):
    data=inventory(section)
    out=BASE/f'section-{section}'
    (BASE/'assets').mkdir(exist_ok=True)
    prior=json.loads((out/'downloaded-artwork.json').read_text(encoding='utf8')) if (out/'downloaded-artwork.json').exists() else None
    if prior and all(row.get('decoded') and (ROOT/row['local_path']).is_file() for row in prior['items']) and {r['code'] for r in prior['items']}=={r['code'] for r in data['items']}:
        previous={r['code']:r for r in prior['items']}
        data['items']=[{**row,**{key:value for key,value in previous[row['code']].items() if key in ('downloads','decoded','original_url','original_path','original_sha256','local_path','sha256','width','height','bytes','served_bytes')}} for row in data['items']]
        for row in data['items']:
            if row['local_path'].endswith('.gif'):
                raw,rendered,suffix,size=decode_original(ROOT/row['original_path'])
                sha=hashlib.sha256(rendered).hexdigest();served=BASE/'assets'/f'{sha}{suffix}'
                if not served.exists():served.write_bytes(rendered)
                row.update(local_path=served.relative_to(ROOT).as_posix(),sha256=sha,served_bytes=len(rendered))
            if row['local_path'].endswith('.svg'):
                row['width'],row['height']=svg_dimensions((ROOT/row['local_path']).read_bytes())
        write_json(out/'downloaded-artwork.json',data);sheets(section,data['items'])
        print(f'Section {section}: verified saved downloads reused',flush=True);return data
    cache=existing_urls()
    # Fetch a URL once even when it illustrates several paragraphs.
    unique={}
    for row in data['items']:unique.setdefault(tuple(row['candidates']),row)
    with ThreadPoolExecutor(max_workers=4) as executor:
        fetched=list(executor.map(lambda row:fetch_one(row,cache),unique.values()))
    by_urls={tuple(row['candidates']):row for row in fetched}
    rows=[]
    for row in data['items']:
        downloaded=by_urls[tuple(row['candidates'])]
        rows.append({**row,**{key:value for key,value in downloaded.items() if key in ('downloads','decoded','original_url','original_path','original_sha256','local_path','sha256','width','height','bytes','served_bytes')}})
    data['items']=rows
    data['downloaded_at']=datetime.now(timezone.utc).isoformat()
    write_json(out/'downloaded-artwork.json',data)
    sheets(section,rows)
    print(json.dumps({'section':section,'images':len(rows),'downloaded':sum(bool(r.get('decoded')) for r in rows),'missing':[r['source_url'] for r in rows if not r.get('decoded')],
                      'sheets':len(list((out/'evidence').glob('review-*.jpg')))},ensure_ascii=True),flush=True)
    return data


def finalize(section):
    out=BASE/f'section-{section}'
    data=json.loads((out/'downloaded-artwork.json').read_text(encoding='utf8'))
    review=json.loads((DOC/f'section-{section}'/'review.json').read_text(encoding='utf8'))
    blocks={b['locator']:b for b in json.loads((out/'source-blocks.json').read_text(encoding='utf8'))}
    notes={n:entry for entry in review['observations'] for n in range(entry['start'],entry.get('end',entry['start'])+1)}
    if set(notes)!=set(range(1,len(data['items'])+1)):raise ValueError('Every inventoried image needs visual review')
    enabled=[];duplicates=[];missing=[];conflicts=[];within_block={}
    now=datetime.now(timezone.utc).isoformat()
    for index,row in enumerate(data['items'],1):
        entry=notes[index]
        if entry.get('locator'):
            b=blocks[entry['locator']]
            row.update(locator=b['locator'],point_code=b['point_code'],body_sha256=digest(b['body']),local_text=b['body'])
        row.update(review_note=entry['note'],reviewed_at=now,permission_url=None,
                   copyright_holder=entry.get('author','monolith.in.ua · публікатор Green-Way'),
                   permission_evidence='docs/illustrations/'+('sections-34' if section==34 else 'sections-12-33' if section>=12 else 'sections-2-11')+'-permission.md')
        row['title']=row['point_code']+' · '+entry.get('title',row['title'])
        if entry.get('conflict'):
            row['status']='conflict';row['conflict_reason']=entry['conflict'];conflicts.append(row);continue
        if not row.get('decoded'):
            row['status']='unavailable';missing.append(row);continue
        if row['text_match']=='requires_review' and not entry.get('text_verified'):
            raise ValueError('Text difference needs an explicit reviewed decision: '+str(index))
        identity=(row['locator'],row['sha256'])
        if identity in within_block:
            row['duplicate_of']=within_block[identity]['code'];row['status']='unavailable';duplicates.append(row);continue
        within_block[identity]=row
        row['status']='approved';enabled.append(row)
    # Same source URL repeated within one definition produces just one inline figure.
    catalog={**data,'items':[row for row in data['items'] if not row.get('duplicate_of')]}
    write_json(out/'catalog.json',catalog)
    write_json(DOC/f'section-{section}'/'registry.json',data)
    with ProjectPostgres().connect() as conn:
        ids=import_catalog(conn,catalog,update_reviewed=True)
        replay=import_catalog(conn,catalog)
        if ids!=replay:raise ValueError('Import is not idempotent')
    summary={'section':section,'inventoried':len(data['items']),'integrated':len(enabled),'text_blocks':len({r['locator'] for r in enabled}),
             'unique_files':len({r['sha256'] for r in enabled}),'missing':[r['source_url'] for r in missing],
             'conflicts':[{'source_url':r['source_url'],'point_code':r['point_code'],'reason':r['conflict_reason']} for r in conflicts],
             'duplicates_omitted':len(duplicates),'dimensions':dict(Counter(f"{r['width']}×{r['height']}" for r in enabled)),
             'ids':ids,'saved_at':now}
    write_json(out/'summary.json',summary)
    check(section)
    print(json.dumps({key:value for key,value in summary.items() if key not in ('ids','dimensions','conflicts')}|{'conflicts':len(conflicts)},ensure_ascii=True),flush=True)


def check(section):
    out=BASE/f'section-{section}'
    data=json.loads((out/'catalog.json').read_text(encoding='utf8'))
    with ProjectPostgres().connect() as conn:
        for row in data['items']:
            block=conn.execute('SELECT b.*,s.number AS section_number,regulation_illustration_point_code(b.id) AS point_code FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id WHERE b.locator=%s AND b.revision_id=(SELECT id FROM regulation_revision WHERE is_current)',(row['locator'],)).fetchone()
            assert block['section_number']==section and digest(block['body'])==row['body_sha256'] and block['point_code']==row['point_code']
            if row['status']=='approved':
                raw,kind=TheoryImageStore().read(row)
                if kind!='image/svg+xml':
                    with Image.open(io.BytesIO(raw)) as image:image.load();assert image.size==(row['width'],row['height'])
            stored=conn.execute('SELECT * FROM regulation_illustration WHERE code=%s',(row['code'],)).fetchone()
            assert stored and stored['status']==row['status']
    report={'section':section,'passed':True,'records':len(data['items']),'files_checked':sum(r['status']=='approved' for r in data['items']),'bindings_checked':len(data['items']),'checked_at':datetime.now(timezone.utc).isoformat()}
    write_json(out/'targeted-checks.json',report)
    print(json.dumps(report),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['inventory','fetch','finalize','check','sheets'])
    parser.add_argument('--section',type=int,required=True,choices=range(2,35))
    args=parser.parse_args()
    if args.action=='sheets':
        sheets(args.section,json.loads((BASE/f'section-{args.section}'/'downloaded-artwork.json').read_text(encoding='utf8'))['items'])
    else:globals()[args.action](args.section)
