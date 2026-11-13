"""Reproducible stratified QC and source-preserving final bank preparation."""
from __future__ import annotations
import argparse,copy,json,random,secrets,re,math
from datetime import datetime,timezone
import uuid
from collections import defaultdict,Counter
from pathlib import Path
from import_official import ROOT,local_path,sha,write_json
from bank_adapter import fingerprint
from content_review import ContentStore
from build_final_bank import content_hash
from pdf_text_cleanup import without_page_counter,page_counter_chars,join_pdf_lines
from difflib import SequenceMatcher


def stratified_sample(records,size,seed):
    strata=defaultdict(list)
    for q in records:
        strata[(q['topic_code'],any(a['role']=='illustration' for a in q['images']))].append(q['source_key'])
    if not len(strata)<=size<=len(records):raise ValueError('Sample cannot cover all strata with this size')
    keys=sorted(strata,key=lambda s:([int(n) for n in s[0].split('.')],s[1]))
    left=size-len(keys);capacity=len(records)-len(keys)
    quotas={s:1+(left*(len(strata[s])-1)//capacity if capacity else 0) for s in keys}
    remaining=size-sum(quotas.values())
    ranked=sorted(keys,key=lambda s:(-(left*(len(strata[s])-1)%capacity) if capacity else 0,s))
    for s in ranked[:remaining]:quotas[s]+=1
    rng=random.Random(seed);selected=[];design=[]
    for sid,illustrated in keys:
        s=(sid,illustrated);population=sorted(strata[s]);chosen=sorted(rng.sample(population,quotas[s]))
        selected+=chosen;design.append({'section_id':sid,'illustrated':illustrated,'population':len(population),
              'sample_size':quotas[s],'inclusion_probability':quotas[s]/len(population),'source_keys':chosen})
    return {'seed':seed,'sampling_algorithm':'python.random.Random.sample without replacement; section x illustration strata; at least one per nonempty stratum; remaining slots proportional to residual capacity by largest remainders',
            'population':len(records),'sample_size':size,'strata':design,'source_keys':selected}


def plan(work,out,size=150):
    store=ContentStore(work);out.mkdir(parents=True,exist_ok=False)
    bank=json.loads(store.bank_path.read_text(encoding='utf-8'));seed=secrets.randbits(128)
    sample=stratified_sample(bank['records'],size,seed)
    sample.update(bank_path=store.identity['bank_path'],bank_sha256=store.identity['bank_sha256'])
    flagged=sorted(k for k,r in store.records.items() if r['issues'])
    write_json(out/'sample-design.json',sample)
    write_json(out/'triage-plan.json',{'source_keys':flagged,'count':len(flagged),'audit_identity':store.identity})
    write_json(out/'baseline-manifest.json',{'bank_sha256':sha(store.bank_path),'pdf_sha256':sha(store.pdf_path),
        'audit_completion_sha256':sha(work/'completion.json'),'previous_visual_events':{p.relative_to(ROOT).as_posix():sha(p) for p in sorted(store.events.glob('*.json'))}})
    for i,key in enumerate(sorted(set(flagged+sample['source_keys'])),1):
        store.render_evidence(key)
        if i%25==0:print(f'Prepared original comparison {i}',flush=True)
    print(json.dumps({'random_sample':size,'strata':len(sample['strata']),'flagged':len(flagged),'union':len(set(flagged+sample['source_keys'])),'seed':seed},indent=2))


def propose_repairs(store,out):
    import pdfplumber
    from bank_adapter import Context
    ctx=Context();bank=json.loads(store.bank_path.read_text(encoding='utf-8'));records=copy.deepcopy(bank['records'])
    raw_by_key={};changes=[];header_blocks=defaultdict(list)
    for q in records:
        raw=next(r for r in ctx.load(q['source_json'],q['source_json_sha256'])['questions'] if r['source_key']==q['source_key'])
        raw_by_key[q['source_key']]=raw
        for block in raw['source_blocks']:
            if block['bbox'][1]<70:header_blocks[block['page']].append((q,block))
        for a,b in zip(raw['source_blocks'],raw['source_blocks'][1:]):
            tail=re.search(r'([а-яіїєґa-z]+)-\s*$',a['text'],re.I);head=re.match(r'^\s*([а-яіїєґa-z]+)',b['text'],re.I)
            if not tail or not head or join_pdf_lines(a['text'],b['text'])==a['text']+' '+b['text']:continue
            old=tail[1]+'- '+head[1];new=tail[1]+'-'+head[1]
            fields=[('body',q)]+[(f'options.{o["ordinal"]}',o) for o in q['options']]
            occurrences=[(name,obj) for name,obj in fields if old in obj['body']]
            if len(occurrences)!=1:raise ValueError('Ambiguous line-break repair: '+q['source_key'])
            field,obj=occurrences[0];before=obj['body'];obj['body']=obj['body'].replace(old,new,1)
            changes.append({'source_key':q['source_key'],'component':'text' if field=='body' else 'options','field':field,
                'kind':'join_visible_compound_hyphen_across_pdf_lines','before':before,'after':obj['body'],
                'source_blocks':[a,b],'source_json_sha256':q['source_json_sha256']})
    header_pages=[]
    with pdfplumber.open(store.pdf_path) as pdf:
        for n,blocks in sorted(header_blocks.items()):
            page=pdf.pages[n-1];counter=page_counter_chars(page)
            if counter:header_pages.append({'page':n,'glyphs':[{k:c[k] for k in ['text','x0','x1','top','bottom','fontname','size']} for c in counter]})
            clean=without_page_counter(page)
            for q,block in blocks:
                x0,y0,x1,y1=block['bbox']
                if not any(x0-1<=c['x0']<=x1+1 and y0-1<=c['top']<=y1+1 for c in counter):continue
                clipped=clean.crop((max(0,x0-1),max(0,y0-1),min(page.width,x1+1),min(page.height,y1+1)))
                fresh=' '.join(l['text'] for l in clipped.extract_text_lines())
                old=re.sub(r'\s+','',block['text']);new=re.sub(r'\s+','',fresh)
                if old==new:continue
                operations=SequenceMatcher(None,old,new,autojunk=False).get_opcodes()
                deleted=''.join(old[a:b] for op,a,b,c,d in operations if op=='delete')
                if any(op not in {'equal','delete'} for op,*_ in operations) or not deleted.isdigit():
                    raise ValueError('Unexpected header-filter difference: '+q['source_key'])
                if not all(c in ''.join(ch['text'] for ch in counter) for c in deleted):raise ValueError('Header glyphs not proven')
                option=re.match(r'^(\d+)\)\s*(.*)$',block['text']);clean_option=re.match(r'^(\d+)\)\s*(.*)$',fresh)
                if option and clean_option and option[1]==clean_option[1]:
                    target=next(o for o in q['options'] if o['ordinal']==int(option[1]));field=f'options.{option[1]}'
                    old_segment,new_segment=option[2],clean_option[2]
                else:
                    old_segment=re.sub(r'^\d+\.\s*','',block['text']);new_segment=re.sub(r'^\d+\.\s*','',fresh)
                    candidates=[(name,obj) for name,obj in [('body',q)]+[(f'options.{o["ordinal"]}',o) for o in q['options']] if old_segment in obj['body']]
                    if len(candidates)!=1:raise ValueError('Header repair needs explicit field review: '+q['source_key'])
                    field,target=candidates[0]
                before=target['body']
                if target['body'].count(old_segment)!=1:raise ValueError('Header repair segment is not unique')
                target['body']=target['body'].replace(old_segment,new_segment,1)
                changes.append({'source_key':q['source_key'],'component':'text' if field=='body' else 'options','field':field,
                    'kind':'exclude_proven_page_counter_glyph','before':before,'after':target['body'],
                    'source_block':block,'filtered_source_text':fresh,'proven_page_counter':counter,
                    'source_json_sha256':q['source_json_sha256']})
            page.close()
    # A tiny raster can be a composited overlay, not a second display figure.
    q=next(q for q in records if q['source_key']=='9:60')
    main,overlay=q['images']
    a=main['source_bbox'];b=overlay['source_bbox']
    if main['source_page']!=overlay['source_page'] or not(a[0]<=b[0]<b[2]<=a[2] and a[1]<=b[1]<b[3]<=a[3]):raise ValueError('Overlay relationship not spatially proven')
    overlay['role']='source_overlay_component';overlay['composited_in']=main['path']
    changes.append({'source_key':'9:60','component':'images','kind':'classify_already_composited_overlay','source_image':overlay,
                    'note':'Explicit visual inspection: ring already appears in the main rendered photo. Original resource preserved; exclude separate display.'})
    for q in records:q['content_sha256']=content_hash(q['body'],q['options'])
    write_json(out/'repair-proposals.json',{'base_bank_sha256':sha(store.bank_path),'pdf_sha256':sha(store.pdf_path),
               'changes':changes,'header_filter_inspected_pages':header_pages,'correct_answers_modified':False})
    write_json(out/'repaired-records.json',{'records':records})
    print(json.dumps({'repair_changes':len(changes),'repaired_records':len({c['source_key'] for c in changes}),
                      'kinds':dict(Counter(c['kind'] for c in changes))},indent=2))


def prepare_recheck(store,out,records_file='repaired-records.json',suffix=''):
    records=json.loads((out/records_file).read_text(encoding='utf-8'))['records']
    work=out/('recheck'+suffix);work.mkdir(parents=True,exist_ok=False)
    candidate=out/('preview-bank'+suffix+'.json');write_json(candidate,{'format':'degree-pdr-bank/3-preview','records':records})
    write_json(work/'run.json',{'bank_path':candidate.relative_to(ROOT).as_posix(),'bank_sha256':sha(candidate),
               'pdf_path':store.identity['pdf_path'],'pdf_sha256':store.identity['pdf_sha256']})
    grouped=defaultdict(list)
    for q in records:
        row=copy.deepcopy(store.records[q['source_key']]);row['record']=q;grouped[q['topic_code']].append(row)
    for sid,rows in grouped.items():write_json(work/'sections'/(sid+'.json'),{'records':rows})
    new=ContentStore(work)
    for key in sorted({c['source_key'] for c in json.loads((out/'repair-proposals.json').read_text(encoding='utf-8'))['changes']}):new.render_evidence(key)
    if suffix:new.render_evidence('26:1')


def repair_caption(store,out):
    from pdf_illustrations import captioned_figure_specs
    from bank_adapter import Context
    from quality_audit import PDFSource
    records=json.loads((out/'repaired-records.json').read_text(encoding='utf-8'))['records'];ctx=Context();source=PDFSource(store.pdf_path)
    changes=[];assets=out/'assets';assets.mkdir(exist_ok=False)
    try:
        for q in records:
            raw=next(x for x in ctx.load(q['source_json'],q['source_json_sha256'])['questions'] if x['source_key']==q['source_key'])
            for spec in captioned_figure_specs(raw):
                page=source.page(spec['page']);render=source.render(spec['page']);b=spec['bbox']
                pixels=[round(b[0]*render.width/page['width']),round(b[1]*render.height/page['height']),round(b[2]*render.width/page['width']),round(b[3]*render.height/page['height'])]
                path=assets/(q['source_key'].replace(':','-')+'-captioned.png');render.crop(pixels).save(path)
                rel=path.relative_to(ROOT).as_posix();before=copy.deepcopy(q['images'])
                for a in q['images']:
                    if a['source_page']==spec['page']:a.update(role='source_component',composited_in=rel)
                q['images'].append({'path':rel,'sha256':sha(path),'source_page':spec['page'],'source_bbox':b,'pixel_bbox':pixels,
                    'role':'illustration','render_method':'pdf_figure_with_native_captions','render_dpi':150})
                changes.append({'source_key':q['source_key'],'component':'images','kind':'preserve_native_figure_captions',
                    'before_images':before,'after_images':copy.deepcopy(q['images']),'source_spec':spec})
    finally:source.close()
    write_json(out/'caption-repairs.json',{'changes':changes,'pdf_sha256':sha(store.pdf_path)})
    write_json(out/'repaired-records-complete.json',{'records':records})
    prepare_recheck(store,out,'repaired-records-complete.json','-caption')


def record_inspection(out,keys,phase='baseline',errors=None,notes=None,work=None):
    """Called only after actual image inspection; never infers visual approvals."""
    work=work or (local_path('content-quality-v2') if phase=='baseline' else out/'recheck')
    store=ContentStore(work);events=out/'inspection-events';errors=errors or {};notes=notes or {}
    for key in keys:
        proof=store.render_evidence(key);path=store.evidence/(key.replace(':','-')+'.json')
        event={'source_key':key,'phase':phase,'reviewer':'Codex: actual original-PDF versus local-record image inspection',
               'created_at':datetime.now(timezone.utc).isoformat(),'bank_sha256':store.identity['bank_sha256'],
               'question_payload_sha256':fingerprint(store.records[key]['record']),
               'proof_path':path.relative_to(ROOT).as_posix(),'proof_sha256':sha(path),
               'text_options_images_checked':True,'answer_changed':False,'parser_defect':errors.get(key),
               'note':notes.get(key,'All visible question text, every numbered option, continuation pages and illustration association compared. This is not a fresh answer-key reading.')}
        write_json(events/(uuid.uuid4().hex+'.json'),event)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',default='content-quality-v2');p.add_argument('--out',required=True)
    p.add_argument('--repairs',action='store_true')
    p.add_argument('--prepare-recheck',action='store_true')
    p.add_argument('--caption-repair',action='store_true')
    a=p.parse_args()
    if a.caption_repair:repair_caption(ContentStore(local_path(a.work)),local_path(a.out))
    elif a.prepare_recheck:prepare_recheck(ContentStore(local_path(a.work)),local_path(a.out))
    elif a.repairs:propose_repairs(ContentStore(local_path(a.work)),local_path(a.out))
    else:plan(local_path(a.work),local_path(a.out))
