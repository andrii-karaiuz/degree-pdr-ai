"""Resumable local extraction of the complete official PDF. Never writes to SQL or Git."""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from import_official import ROOT, local_path, norm, sha, write_json
from pdf_text_cleanup import without_page_counter,join_pdf_lines
from pdf_illustrations import captioned_figure_specs

HEADER = re.compile(r'^(\d+(?:\.\d+)*)\.\s*(.+)$')
OPTION = re.compile(r'^(\d+)\)\s*(.*)$')


def section_heading(text):
    m=HEADER.match(text.strip())
    return m if m and m[2].isupper() and any(c.isalpha() for c in m[2]) else None


def cache_pdf(path,folder):
    import pdfplumber
    folder.mkdir(parents=True,exist_ok=True)
    identity=folder/'source.json'
    source_hash=sha(path)
    if identity.exists():
        if json.loads(identity.read_text(encoding='utf-8'))['sha256']!=source_hash:
            raise ValueError('Cached PDF hash differs')
        if json.loads(identity.read_text(encoding='utf-8')).get('text_cleanup_sha256')!=sha(Path(__file__).with_name('pdf_text_cleanup.py')):
            raise ValueError('Page text cleanup changed; use a new cache folder and preserve the old one')
    else:write_json(identity,{'path':str(path.resolve()),'sha256':source_hash,'text_cleanup_sha256':sha(Path(__file__).with_name('pdf_text_cleanup.py'))})
    with pdfplumber.open(path) as pdf:
        for n,page in enumerate(pdf.pages,1):
            target=folder/f'{n:04}.json'
            if not target.exists():
                lines=[]
                for line in without_page_counter(page).extract_text_lines():
                    lines.append({k:line[k] for k in ('text','x0','top','x1','bottom')})
                write_json(target,{'page':n,'width':page.width,'height':page.height,
                                   'lines':lines,'images':[{k:im[k] for k in ('x0','top','x1','bottom')} for im in page.images],
                                   'vectors':[{k:s.get(k) for k in ('x0','top','x1','bottom')} for s in page.curves+page.rects]})
            page.close()
            if n%25==0:print(f'Cached {n}/{len(pdf.pages)} pages',flush=True)


def get_pages(cache):
    for path in sorted(cache.glob('[0-9][0-9][0-9][0-9].json')):
        yield json.loads(path.read_text(encoding='utf-8'))


def index_sections(cache,out):
    headings=[];pages=list(get_pages(cache))
    for page in pages:
        for i,line in enumerate(page['lines']):
            marker=section_heading(line['text'])
            if not marker:continue
            title=marker[2]
            for continuation in page['lines'][i+1:]:
                t=continuation['text'].strip()
                if HEADER.match(t) or not t.isupper():break
                title+=' '+t
            headings.append({'section_id':marker[1],'title':title,
                             'start':{'page':page['page'],'top':line['top']}})
    ids=[h['section_id'] for h in headings]
    if len(ids)!=len(set(ids)):raise ValueError('Ambiguous repeated section heading; inspect index candidates')
    for i,h in enumerate(headings):
        h['end_exclusive']=headings[i+1]['start'] if i+1<len(headings) else {'page':pages[-1]['page'],'top':pages[-1]['height'],'document_end':True}
    write_json(out,{'pdf_pages':len(pages),'units':len(headings),'top_level_sections':len({h['section_id'].split('.')[0] for h in headings}),
                    'sections':headings})
    print(f'Indexed {len(headings)} sections/subsections')


def extract_sections(args):
    import pdfplumber
    import pypdfium2 as pdfium
    from PIL import Image
    base=local_path(args.work);cache=base/'pages'
    index=json.loads((base/'section-index.json').read_text(encoding='utf-8'))
    source=json.loads((cache/'source.json').read_text(encoding='utf-8'))
    all_pages={p['page']:p for p in get_pages(cache)}
    requested=set(args.sections)
    selected=[h for h in index['sections'] if h['section_id'] in requested]
    if requested-{s['section_id'] for s in selected}:raise ValueError('Unknown section requested')
    pdf=pdfium.PdfDocument(source['path'])
    font_pdf=pdfplumber.open(source['path'])
    font_pages={}
    batch=[]
    for section in selected:
        sid=section['section_id'];folder=base/getattr(args,'output_folder','sections')/f'section-{sid}'
        if (folder/'extracted.json').exists():
            print(f'Skip saved section {sid}',flush=True);continue
        folder.mkdir(parents=True,exist_ok=True);(folder/'assets').mkdir(exist_ok=True)
        questions=[];current=None;issues=[];text_lines=[];image_objects=[];vector_objects=[]
        start=section['start'];end=section['end_exclusive'];reading_title=True
        for n in range(start['page'],end['page']+1):
            page=all_pages[n]
            for line in page['lines']:
                pos=(n,line['top'])
                if not (start['page'],start['top'])<=pos<(end['page'],end['top']):continue
                text=line['text'].strip()
                if text.isdigit() and line['top']<55:continue
                if section_heading(text):continue
                if reading_title and text.isupper():continue
                reading_title=False
                m=HEADER.match(text)
                caption = bool(re.fullmatch(r'[0-9.\s,;/–-]+',text)) and not text.isdigit()
                dot_option=False
                if m and '.' not in m[1] and 1<=int(m[1])<=5 and current:
                    if n not in font_pages:
                        font_pages[n]={round(l['top'],4):sum('Bold' in c['fontname'] for c in l['chars'])/max(1,len(l['chars'])) for l in font_pdf.pages[n-1].extract_text_lines()}
                    dot_option=font_pages[n].get(round(line['top'],4),1.0)<.2
                if caption and current:
                    current.setdefault('source_annotations',[]).append({'page':n,'text':text,'kind':'numeric_illustration_label'})
                elif dot_option and current:
                    current['options'].append({'ordinal':int(m[1]),'body':m[2],'source_marker':'dot'})
                elif m and '.' not in m[1]:
                    number=int(m[1]);current={'section_id':sid,'section_number':int(sid.split('.')[0]),'question_number':number,
                                               'source_key':f'{sid}:{number}','body':m[2],'options':[],
                                               'start':{'page':n,'top':line['top']},'source_pages':[],
                                               'source_blocks':[],'images':[],'review_reasons':[]}
                    questions.append(current)
                elif current:
                    option=OPTION.match(text)
                    if option:current['options'].append({'ordinal':int(option[1]),'body':option[2]})
                    elif current['options']:current['options'][-1]['body']=join_pdf_lines(current['options'][-1]['body'],text)
                    else:current['body']=join_pdf_lines(current['body'],text)
                else:
                    issues.append({'code':'unassigned_text','page':n,'text':text});continue
                current['source_pages']=sorted(set(current['source_pages'])|{n})
                current['source_blocks'].append({'page':n,'text':text,'bbox':[line[k] for k in ('x0','top','x1','bottom')]})
                text_lines.append((n,line['top']))
            image_objects += [(n,i,im) for i,im in enumerate(page['images']) if (start['page'],start['top'])<=(n,im['top'])<(end['page'],end['top'])]
            vector_objects += [(n,v) for v in page['vectors'] if v.get('top') is not None and (start['page'],start['top'])<=(n,v['top'])<(end['page'],end['top'])]
        starts=[q['start'] for q in questions]+[end]
        renders={};assigned=[]
        for n,i,im in image_objects:
            owners=[q for q,a,b in zip(questions,starts,starts[1:]) if (a['page'],a['top'])<=(n,im['top']) and (n,im['bottom'])<=(b['page'],b['top'])]
            if len(owners)!=1:
                issues.append({'code':'unassigned_or_overlapping_image','page':n,'index':i});continue
            q=owners[0]
            if n not in renders:
                for previous_render in renders.values():previous_render.close()
                renders.clear()
                p=pdf[n-1];bitmap=p.render(scale=150/72);renders[n]=bitmap.to_pil().copy();bitmap.close();p.close()
            page=all_pages[n];render=renders[n];sx=render.width/page['width'];sy=render.height/page['height']
            pixel_bbox=(round(im['x0']*sx),round(im['top']*sy),round(im['x1']*sx),round(im['bottom']*sy))
            path=folder/'assets'/f'{sid}-{q["question_number"]}-{len(q["images"])+1}.png'
            # Resume preserves only complete section manifests; existing matching
            # temporary crop names can be regenerated before manifest creation.
            render.crop(pixel_bbox).save(path,format='PNG')
            q['images'].append({'path':str(path.relative_to(folder)).replace('\\','/'),'sha256':sha(path),
                                'source_page':n,'source_image_index':i,'source_bbox':[im[k] for k in ('x0','top','x1','bottom')],
                                'pixel_bbox':pixel_bbox})
            q['source_pages']=sorted(set(q['source_pages'])|{n});assigned.append((n,i))
        for q in questions:
            for spec in captioned_figure_specs(q):
                n=spec['page'];p=pdf[n-1];bitmap=p.render(scale=200/72);render=bitmap.to_pil().copy();bitmap.close();p.close()
                page=all_pages[n];sx=render.width/page['width'];sy=render.height/page['height'];b=spec['bbox']
                pixels=[round(b[0]*sx),round(b[1]*sy),round(b[2]*sx),round(b[3]*sy)]
                path=folder/'assets'/f'{sid}-{q["question_number"]}-captioned-{n}.png'
                render.crop(pixels).save(path);render.close()
                for asset in q['images']:
                    if asset['path'] in spec['component_paths']:asset.update(role='source_component',composited_in=str(path.relative_to(folder)).replace('\\','/'))
                q['images'].append({'path':str(path.relative_to(folder)).replace('\\','/'),'sha256':sha(path),'role':'illustration',
                    'source_page':n,'source_bbox':b,'pixel_bbox':pixels,'render_method':'pdf_figure_with_native_captions','render_dpi':200})
        for render in renders.values():render.close()
        for n,v in vector_objects:
            owners=[q for q,a,b in zip(questions,starts,starts[1:]) if (a['page'],a['top'])<=(n,v['top'])<(b['page'],b['top'])]
            for q in owners:q['review_reasons'].append('vector_graphics_need_visual_review')
        numbers=[q['question_number'] for q in questions]
        missing=sorted(set(range(1,max(numbers,default=0)+1))-set(numbers));duplicates=[n for n,c in Counter(numbers).items() if c>1]
        if missing or duplicates or numbers!=sorted(numbers):issues.append({'code':'question_numbering','missing':missing,'duplicates':duplicates})
        full_signatures={}
        for q in questions:
            opts=q['options'];source_text=norm(' '.join(b['text'] for b in q['source_blocks']))
            if not q['body'].strip() or any(not o['body'].strip() for o in opts):q['review_reasons'].append('empty_text')
            if not 2<=len(opts)<=5 or [o['ordinal'] for o in opts]!=list(range(1,len(opts)+1)):q['review_reasons'].append('invalid_option_numbering_or_count')
            if any(norm(t) not in source_text for t in [q['body']]+[o['body'] for o in opts]):q['review_reasons'].append('text_assembly_not_in_source')
            if len({norm(o['body']) for o in opts})!=len(opts):q['review_reasons'].append('duplicate_options')
            signature=json.dumps([norm(q['body']),[norm(o['body']) for o in opts],[im['sha256'] for im in q['images']]],ensure_ascii=False)
            full_signatures.setdefault(signature,[]).append(q)
            q.update({'correct_ordinal':None,'correct_answer':None,'answer_status':'unconfirmed','answer_evidence':None})
        for group in full_signatures.values():
            if len(group)>1:
                for q in group:q['review_reasons'].append('duplicate_full_record')
        for q in questions:
            if issues:q['review_reasons'].append('section_structure_needs_review')
        result={**section,'source_sha256':source['sha256'],'questions':questions,'issues':issues,
                'numbering':{'missing':missing,'duplicates':duplicates},
                'image_accounting':{'source_count':len(image_objects),'assigned_count':len(assigned),'vector_count':len(vector_objects)}}
        write_json(folder/'extracted.json',result)
        summary={'section_id':sid,'questions':len(questions),'images':len(assigned),'issues':len(issues),
                 'records_with_structure_issues':sum(bool(q['review_reasons']) for q in questions)}
        batch.append(summary);print(json.dumps(summary),flush=True)
    pdf.close();font_pdf.close()
    write_json(base/f'batch-{args.batch_name}.json',{'sections':batch,'created_at':datetime.now(timezone.utc).isoformat()})


def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    cache=sub.add_parser('cache');cache.add_argument('--pdf',type=Path,required=True);cache.add_argument('--work',required=True)
    index=sub.add_parser('index');index.add_argument('--work',required=True)
    extract=sub.add_parser('extract');extract.add_argument('--work',required=True);extract.add_argument('--sections',nargs='+',required=True);extract.add_argument('--batch-name',required=True)
    extract.add_argument('--output-folder',default='sections')
    args=parser.parse_args();base=local_path(args.work)
    if args.command=='cache':cache_pdf(args.pdf,base/'pages')
    elif args.command=='index':index_sections(base/'pages',base/'section-index.json')
    elif args.command=='extract':extract_sections(args)


if __name__=='__main__':main()
