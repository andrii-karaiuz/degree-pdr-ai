"""Resumable PDF content audit. Automated agreement is never a visual approval."""
from __future__ import annotations
import argparse,json,re,unicodedata
from collections import Counter,defaultdict,OrderedDict
from pathlib import Path
import numpy as np
from PIL import Image,ImageOps
import pypdfium2 as pdfium
from bank_adapter import prepare_bank,readiness_report,Context,fingerprint
from import_official import ROOT,local_path,sha,write_json,norm


def compact(text):return re.sub(r'\s+','',unicodedata.normalize('NFC',text)).casefold()
def strip_page_number(text):return '\n'.join(s for s in text.splitlines() if not re.fullmatch(r'\s*\d+\s*',s))
def point(value):return (value['page'],value['top'])
def start_of(raw):
    b=raw['source_blocks'][0]
    return raw.get('start',{'page':b['page'],'top':b['bbox'][1]})
def owns(start,end,page,box):return point(start)<=(page,box[1]) and (page,box[3])<=point(end)


def text_warnings(text):
    flags=[]
    if '\ufffd' in text or any(unicodedata.category(c)=='Cc' and c not in '\n\r\t' for c in text):flags.append('invalid_unicode_or_control')
    if '\u00ad' in text:flags.append('soft_hyphen_present')
    if re.search(r'\w-\s+\w',text):flags.append('hyphen_space_inside_word')
    if text.rstrip().endswith('-'):flags.append('trailing_hyphen')
    for a,b in [('(',')'),('[',']')]:
        if text.count(a)!=text.count(b):flags.append('unbalanced_brackets');break
    if re.search(r'[А-Яа-яІіЇїЄєҐґ][A-Za-z]|[A-Za-z][А-Яа-яІіЇїЄєҐґ]',text):flags.append('mixed_script_token')
    return flags


def section_category_candidates(title):
    """Only explicit heading labels, never inferred from question subject matter."""
    m=re.search(r'категорі[йї]\s*([A-ETАВСЕТ0-9,\s]+)',title,re.I)
    if not m:return []
    labels=[]
    for token in re.findall(r'[A-DTАВСТ](?:1)?(?:E|Е)?',m[1],re.I):
        token=token.upper().translate(str.maketrans({'А':'A','В':'B','С':'C','Е':'E','Т':'T'}))
        if token not in labels:labels.append(token)
    return labels


class PDFSource:
    def __init__(self,path):self.pdf=pdfium.PdfDocument(path);self.cache=OrderedDict()
    def page(self,n):
        if n not in self.cache:
            p=self.pdf[n-1];t=p.get_textpage();h=p.get_height();images=[];vectors=[]
            for obj in p.get_objects():
                if obj.type not in {2,3}:continue
                l,b,r,top=obj.get_bounds();box=[l,h-top,r,h-b]
                (images if obj.type==3 else vectors).append(box)
            # GetBoundedText may include an unrelated page number or the next
            # heading due to PDF text stream order. Select actual glyph centres.
            chars=[]
            for i in range(t.count_chars()):
                code=pdfium.raw.FPDFText_GetUnicode(t,i)
                if not code:continue
                l,b,r,top=t.get_charbox(i)
                chars.append(((l+r)/2,h-(b+top)/2,chr(code)))
            self.cache[n]={'page':p,'text':t,'width':p.get_width(),'height':h,'images':images,'vectors':vectors,'render':None,'chars':chars}
        self.cache.move_to_end(n)
        while len(self.cache)>3:
            _,old=self.cache.popitem(last=False);self.close_page(old)
        return self.cache[n]
    @staticmethod
    def close_page(item):
        if item['render'] is not None:item['render'].close()
        item['text'].close();item['page'].close()
    def bounded(self,n,box):
        p=self.page(n);x0,y0,x1,y1=box
        return ''.join(c for x,y,c in p['chars'] if x0<=x<=x1 and y0<=y<=y1)
    def render(self,n):
        p=self.page(n)
        if p['render'] is None:
            bitmap=p['page'].render(scale=150/72);p['render']=bitmap.to_pil().convert('RGB');bitmap.close()
        return p['render']
    def close(self):
        for item in self.cache.values():self.close_page(item)
        self.pdf.close()


def compare_image(path,source,n,box,pixel_box=None):
    with Image.open(path) as original:
        original.load();im=original.convert('RGB')
    p=source.page(n);render=source.render(n)
    calculated=[round(box[0]*render.width/p['width']),round(box[1]*render.height/p['height']),
                round(box[2]*render.width/p['width']),round(box[3]*render.height/p['height'])]
    crop=render.crop(tuple(calculated))
    exact=crop.size==im.size and np.array_equal(np.asarray(crop),np.asarray(im))
    target=(min(360,im.width),min(240,im.height))
    a=np.asarray(ImageOps.grayscale(im).resize(target),dtype=float)
    b=np.asarray(ImageOps.grayscale(crop).resize(target),dtype=float)
    mae=float(np.mean(np.abs(a-b)));ink=float(np.mean(a<235))
    correlation=float(np.corrcoef(a.ravel(),b.ravel())[0,1]) if a.std()>1 and b.std()>1 else None
    result={'exact_source_pixels':exact,'mean_absolute_pixel_difference':round(mae,3),
            'grayscale_correlation':None if correlation is None else round(correlation,5),
            'ink_fraction':round(ink,5),'pixel_size':list(im.size),'fresh_pixel_bbox':calculated,
            'source_geometry_exists':any(max(abs(x-y) for x,y in zip(box,b))<1 for b in p['images']),
            'pixel_bbox_matches_fresh_geometry':pixel_box is None or all(abs(x-y)<=1 for x,y in zip(pixel_box,calculated))}
    im.close();crop.close()
    return result


def audit_record(row,raw,heading,end,source):
    q=row['payload'];key=q['source_key'];start=start_of(raw);issues=[];blocks=[]
    def flag(component,code,detail=None,severity='review_required'):
        issues.append({'component':component,'code':code,'severity':severity,**({'detail':detail} if detail is not None else {})})
    for part,check in row['verification'].items():
        for issue in check['issues']:
            if issue['severity']=='error':flag(part,issue['code'],issue.get('detail'),'error')
    for b in raw['source_blocks']:
        x0,y0,x1,y1=b['bbox'];fresh=source.bounded(b['page'],[x0-1,y0-1,x1+1,y1+1])
        matched=compact(fresh)==compact(b['text'])
        blocks.append({'page':b['page'],'bbox':b['bbox'],'matched':matched,
                       **({'expected':b['text'],'fresh':fresh} if not matched else {})})
    if any(not b['matched'] for b in blocks):flag('text','independent_pdf_line_difference',sum(not b['matched'] for b in blocks))
    fragments=[];span_parts=[];vectors=[];source_images=[]
    for n in range(start['page'],end['page']+1):
        p=source.page(n);top=start['top']-1 if n==start['page'] else 40
        bottom=end['top']-1 if n==end['page'] else p['height']
        if bottom<=top:continue
        box=[0,max(0,top),p['width'],min(p['height'],bottom)]
        fresh=source.bounded(n,box);span_parts.append(strip_page_number(fresh))
        fragments.append({'page':n,'bbox':box})
        vectors.extend({'page':n,'bbox':b} for b in p['vectors'] if owns(start,end,n,b))
        source_images.extend({'page':n,'bbox':b} for b in p['images'] if owns(start,end,n,b))
    expected=strip_page_number('\n'.join(b['text'] for b in raw['source_blocks']))
    whole_match=compact(expected)==compact(' '.join(span_parts))
    if not whole_match:flag('text','independent_complete_span_difference',{'expected':expected,'fresh':'\n'.join(span_parts)})
    for component,texts in [('text',[q['body']]),('options',[o['body'] for o in q['options']])]:
        for i,text in enumerate(texts):
            for warning in text_warnings(text):flag(component,warning,{'ordinal':i+1} if component=='options' else None)
    for a,b in zip(raw['source_blocks'],raw['source_blocks'][1:]):
        if re.search(r'[\w]-\s*$',a['text']) and re.match(r'^\s*[а-яіїєґa-z]',b['text'],re.I):
            flag('text','pdf_line_end_hyphen',{'page':a['page'],'left':a['text'],'right':b['text']})
    assets=[]
    for asset in q['images']:
        try:
            box=asset['source_bbox'];n=asset['source_page']
            result=compare_image(ROOT/asset['path'],source,n,box,asset.get('pixel_bbox'))
            result.update(path=asset['path'],sha256=asset['sha256'],source_page=n,source_bbox=box,role=asset['role'],
                          belongs_to_question_interval=owns(start,end,n,box))
            if not result['source_geometry_exists'] or not result['belongs_to_question_interval']:
                flag('images','image_source_or_owner_mismatch',asset['path'],'error')
            if not result['pixel_bbox_matches_fresh_geometry']:flag('images','pixel_crop_geometry_difference',asset['path'])
            if asset['role']=='illustration':
                if result['ink_fraction']<.002:flag('images','blank_or_nearly_blank_illustration',asset['path'])
                if not result['exact_source_pixels'] and (result['grayscale_correlation'] is None or result['grayscale_correlation']<.96 or result['mean_absolute_pixel_difference']>12):
                    flag('images','rendered_illustration_difference',asset['path'])
        except (OSError,ValueError,KeyError) as e:
            result={'path':asset.get('path'),'error':type(e).__name__};flag('images','image_audit_failed',asset.get('path'),'error')
        assets.append(result)
    for im in source_images:
        if not any(a['source_page']==im['page'] and max(abs(x-y) for x,y in zip(a['source_bbox'],im['bbox']))<1 for a in q['images']):
            flag('images','unrepresented_source_image',im,'error')
    if vectors:flag('images','vector_context_requires_visual_review',len(vectors))
    # Heading-based categories are evidence candidates, not assigned categories.
    candidates=section_category_candidates(heading['title'])
    source_categories=q.get('categories',[])
    if source_categories and not set(source_categories)<=set(candidates):flag('category','category_needs_explicit_source_evidence')
    statuses={}
    for part,previous in row['verification'].items():
        own=[i for i in issues if i['component']==part]
        statuses[part]={'automatic':'failed' if any(i['severity']=='error' for i in own) else ('needs_review' if own else 'passed'),
                        'visual':'inherited_verified' if previous['review']=='verified' else 'not_reviewed',
                        'previous_review':previous['review']}
    return {'source_key':key,'record':q,'source_start':start,'source_end_exclusive':end,'source_fragments':fragments,
            'independent_line_checks':blocks,'independent_complete_span_match':whole_match,'images':assets,
            'vector_objects':vectors,'heading_category_candidates':candidates,'category_assignment_changed':False,
            'verification':statuses,'issues':issues,'baseline_ready_for_use':row['ready_for_use']}


def run(bank_path,out):
    bank_path=Path(bank_path);out=Path(out);out.mkdir(parents=True,exist_ok=True)
    bank=json.loads(bank_path.read_text(encoding='utf-8'))
    doc=next(d for d in bank['source_documents'] if d['kind']=='questions')
    identity={'bank_path':bank_path.relative_to(ROOT).as_posix(),'bank_sha256':sha(bank_path),
              'pdf_path':doc['path'],'pdf_sha256':sha(ROOT/doc['path']),'audit_code_sha256':sha(Path(__file__))}
    if identity['pdf_sha256']!=doc['sha256']:raise ValueError('Question PDF changed')
    if (out/'run.json').exists():
        if json.loads((out/'run.json').read_text(encoding='utf-8'))!=identity:raise ValueError('Resume inputs or audit implementation changed; use a new output folder')
    else:write_json(out/'run.json',identity)
    prepared=prepare_bank(bank_path)
    if prepared['global_errors']:raise ValueError('Canonical bank validation failed')
    index=json.loads(local_path('full-bank/section-index.json').read_text(encoding='utf-8'))
    headings={h['section_id']:h for h in index['sections']};ctx=Context();grouped=defaultdict(list)
    for row in prepared['records']:grouped[row['payload']['topic_code']].append(row)
    source=PDFSource(ROOT/doc['path'])
    try:
        for sid,rows in grouped.items():
            path=out/'sections'/f'{sid}.json'
            if path.exists():continue
            raws=[]
            for row in rows:
                q=row['payload'];raw=next(r for r in ctx.load(q['source_json'],q['source_json_sha256'])['questions'] if r['source_key']==q['source_key'])
                raws.append(raw)
            starts=[start_of(r) for r in raws]+[headings[sid]['end_exclusive']]
            audited=[audit_record(row,raw,headings[sid],end,source) for row,raw,end in zip(rows,raws,starts[1:])]
            h=headings[sid];p=source.page(h['start']['page']);bottom=starts[0]['top']-1 if starts[0]['page']==h['start']['page'] else p['height']
            heading_text=source.bounded(h['start']['page'],[0,h['start']['top']-1,p['width'],bottom])
            heading_match=compact(h['title']) in compact(heading_text)
            if not heading_match:
                for r in audited:
                    r['issues'].append({'component':'category','code':'independent_section_heading_difference','severity':'review_required'})
                    if r['verification']['category']['automatic']=='passed':r['verification']['category']['automatic']='needs_review'
            write_json(path,{'section_id':sid,'heading_pdf_match':heading_match,'heading_text':heading_text,'records':audited})
            print(json.dumps({'section':sid,'audited':len(audited),'flagged':sum(bool(r['issues']) for r in audited)}),flush=True)
    finally:source.close()
    records=[r for sid in grouped for r in json.loads((out/'sections'/f'{sid}.json').read_text(encoding='utf-8'))['records']]
    counts=Counter(i['code'] for r in records for i in r['issues'])
    report={'total':len(records),'automatic_all_passed':sum(not r['issues'] for r in records),
            'automatic_needs_review':sum(bool(r['issues']) for r in records),'records_with_errors':sum(any(i['severity']=='error' for i in r['issues']) for r in records),
            'independent_pdf_line_agreement':sum(all(b['matched'] for b in r['independent_line_checks']) for r in records),
            'independent_complete_span_agreement':sum(r['independent_complete_span_match'] for r in records),
            'source_image_links':sum(len(r['images']) for r in records),'exact_image_pixel_matches':sum(a.get('exact_source_pixels',False) for r in records for a in r['images']),
            'issue_counts':dict(counts),'baseline_fully_ready':sum(r['baseline_ready_for_use'] for r in records),
            'visual_approvals_created_by_automatic_audit':0,'source_identity':identity,
            'adapter_report':{k:v for k,v in readiness_report(prepared).items() if k not in {'issues','question_ids_with_issues','official_content_repeats'}}}
    if not (out/'report.json').exists():write_json(out/'report.json',report)
    if not (out/'problem-records.json').exists():write_json(out/'problem-records.json',{'records':[{'source_key':r['source_key'],'issues':r['issues']} for r in records if r['issues']]})
    print(json.dumps({k:v for k,v in report.items() if k not in {'adapter_report','source_identity'}},indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--bank',default='external-answer-confirmations/final/bank.json');p.add_argument('--out',required=True)
    a=p.parse_args();run(local_path(a.bank),local_path(a.out))
