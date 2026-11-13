"""Offline QC release adapter. A sampling decision never creates a visual approval."""
from __future__ import annotations
import argparse,copy,json,re
from collections import Counter,defaultdict
from datetime import datetime,timezone
from pathlib import Path
from PIL import Image,ImageChops
from bank_adapter import (COMPONENTS,Context,FORCED_REVIEW,checks_ready,fingerprint,
                          prepare_bank,read,source_fingerprint)
from build_final_bank import content_hash,projection,validate_projection
from content_review import ContentStore
from import_official import ROOT,local_path,norm,sha,write_json
from pdf_text_cleanup import join_pdf_lines,without_page_counter,page_counter_chars
from pdf_illustrations import captioned_figure_specs
from release_quality import stratified_sample

POLICY='source-bound-stratified-qc/1'


def require(value,message):
    if not value:raise ValueError(message)


def evidence_ref(path):return {'path':path.relative_to(ROOT).as_posix(),'sha256':sha(path)}


def apply_repairs(base,repairs,caption,ctx,pdf_path):
    """Replay only proven source-layout changes; all answer evidence is immutable."""
    import pdfplumber
    records=copy.deepcopy(base['records']);bykey={q['source_key']:q for q in records}
    raw={q['source_key']:next(r for r in ctx.load(q['source_json'],q['source_json_sha256'])['questions'] if r['source_key']==q['source_key']) for q in records}
    filtered={}
    with pdfplumber.open(pdf_path) as pdf:
        for c in repairs['changes']:
            q=bykey[c['source_key']];kind=c['kind']
            if kind=='classify_already_composited_overlay':
                require(len(q['images'])==2,'Overlay asset count changed')
                main,overlay=q['images'];a=main['source_bbox'];b=overlay['source_bbox']
                require(main['source_page']==overlay['source_page'] and a[0]<=b[0]<b[2]<=a[2] and a[1]<=b[1]<b[3]<=a[3],'Overlay not inside primary figure')
                overlay.update(role='source_overlay_component',composited_in=main['path'])
                require(overlay==c['source_image'],'Overlay repair differs')
                continue
            field=c['field'];obj=q if field=='body' else next(o for o in q['options'] if o['ordinal']==int(field.split('.')[1]))
            require(obj['body']==c['before'],'Repair before-state changed')
            blocks=raw[q['source_key']]['source_blocks']
            if kind=='join_visible_compound_hyphen_across_pdf_lines':
                a,b=c['source_blocks'];require(any(x==a and y==b for x,y in zip(blocks,blocks[1:])),'Unproven source line boundary')
                tail=re.search(r'(\w+)-\s*$',a['text']);head=re.match(r'^\s*(\w+)',b['text'])
                require(tail and head and join_pdf_lines(a['text'],b['text'])==a['text'].rstrip()+b['text'].lstrip(),'Unsafe hyphen joining')
                old=tail[1]+'- '+head[1];require(obj['body'].count(old)==1,'Ambiguous compound')
                expected=obj['body'].replace(old,tail[1]+'-'+head[1],1)
            elif kind=='exclude_proven_page_counter_glyph':
                b=c['source_block'];require(b in blocks,'Unknown source block');p=pdf.pages[b['page']-1]
                require(fingerprint(page_counter_chars(p))==fingerprint(c['proven_page_counter']),'Header glyph proof changed')
                x0,y0,x1,y1=b['bbox'];clean=without_page_counter(p)
                clipped=clean.crop((max(0,x0-1),max(0,y0-1),min(p.width,x1+1),min(p.height,y1+1)))
                fresh=' '.join(l['text'] for l in clipped.extract_text_lines())
                require(fresh==c['filtered_source_text'],'Filtered source text differs')
                marker=r'^\d+\)\s*' if field!='body' else r'^\d+\.\s*'
                old=re.sub(marker,'',b['text']);new=re.sub(marker,'',fresh)
                require(obj['body'].count(old)==1,'Ambiguous header replacement')
                expected=obj['body'].replace(old,new,1);filtered[(q['source_key'],fingerprint(b))]=fresh
            else:raise ValueError('Unsupported correction kind')
            require(expected==c['after'],'Repair after-state is not derived from source')
            obj['body']=expected
    for c in caption['changes']:
        q=bykey[c['source_key']];require(q['images']==c['before_images'],'Caption component set changed')
        spec=captioned_figure_specs(raw[q['source_key']])
        require(spec==[c['source_spec']],'Caption geometry not derived from source')
        new=c['after_images'][-1];require(new['source_bbox']==spec[0]['bbox'] and new['source_page']==spec[0]['page'],'Incorrect composite source')
        require(new['role']=='illustration' and new['render_method']=='pdf_figure_with_native_captions','Unknown rendered figure type')
        ctx.verify(new['path'],new['sha256'],image=True)
        from quality_audit import PDFSource
        source=PDFSource(pdf_path)
        try:
            page=source.page(new['source_page']);render=source.render(new['source_page']);b=new['source_bbox']
            pixels=[round(b[0]*render.width/page['width']),round(b[1]*render.height/page['height']),round(b[2]*render.width/page['width']),round(b[3]*render.height/page['height'])]
            crop=render.crop(pixels)
            with Image.open(ROOT/new['path']) as im:
                require(list(im.size)==list(crop.size) and ImageChops.difference(im.convert('RGB'),crop.convert('RGB')).getbbox() is None,'Captioned crop does not match PDF pixels')
            crop.close()
        finally:source.close()
        expected=copy.deepcopy(q['images'])
        for a in expected:
            if a['source_page']==spec[0]['page']:a.update(role='source_component',composited_in=new['path'])
        require(expected+[new]==c['after_images'],'Component image modified')
        q['images']=copy.deepcopy(c['after_images'])
    for q in records:q['content_sha256']=content_hash(q['body'],q['options'])
    return records,raw,filtered


def assembly_errors(records,raw,filtered):
    errors=[]
    for q in records:
        r=raw[q['source_key']]
        if q.get('source_option_repair'):continue  # Independently validated native ordinal proof in prepare_bank.
        body='';options=[]
        for i,b in enumerate(r['source_blocks']):
            t=filtered.get((q['source_key'],fingerprint(b)),b['text'])
            if any(a['page']==b['page'] and a['text']==b['text'] for a in r.get('source_annotations',[])):continue
            if i==0:t=re.sub(r'^\d+\.\s*','',t)
            m=re.match(r'^(\d+)\)\s*(.*)$',t)
            if not m and any(o.get('source_marker')=='dot' for o in r['options']):m=re.match(r'^([1-5])\.\s*(.*)$',t)
            if m:options.append({'ordinal':int(m[1]),'body':m[2]})
            elif options:options[-1]['body']=join_pdf_lines(options[-1]['body'],t)
            else:body=join_pdf_lines(body,t).strip()
        if norm(body)!=norm(q['body']) or [(o['ordinal'],norm(o['body'])) for o in options]!=[(o['ordinal'],norm(o['body'])) for o in q['options']]:errors.append(q['source_key'])
    return errors


def inspected_evidence(out,store,ctx):
    bykey=defaultdict(list);repaired=defaultdict(list);work_cache={'baseline':store}
    for path in sorted((out/'inspection-events').glob('*.json')):
        e=read(path);proof=ctx.load(e['proof_path'],e['proof_sha256']);key=e['source_key']
        if e['phase'] not in work_cache:work_cache[e['phase']]=ContentStore(out/('recheck-caption' if e['phase']=='repaired_caption' else 'recheck'))
        work=work_cache[e['phase']]
        require(e['text_options_images_checked'] is True and e['answer_changed'] is False,'Incomplete visual event')
        require(e['bank_sha256']==work.identity['bank_sha256'] and proof['source_key']==key and proof['pdf_sha256']==store.identity['pdf_sha256'],'Visual evidence identity mismatch')
        require(proof['audit_record_sha256']==fingerprint(work.records[key]) and e['question_payload_sha256']==fingerprint(work.records[key]['record']),'Inspected payload changed')
        for f in proof['files']:ctx.verify(f['path'],f['sha256'],image=True)
        (bykey if e['phase']=='baseline' else repaired)[key].append(evidence_ref(path))
    previous=store.latest();prior=defaultdict(list)
    for (key,component),e in previous.items():prior[key].append(e)
    return bykey,repaired,prior


def derive(out):
    """Recompute acceptance from immutable base, source proofs and actual review events."""
    ctx=Context();store=ContentStore(local_path('content-quality-v2'));base=read(store.bank_path)
    baseline=read(out/'baseline-manifest.json');require(sha(store.bank_path)==baseline['bank_sha256'] and sha(store.pdf_path)==baseline['pdf_sha256'],'Original bank or PDF changed')
    require(sha(store.work/'completion.json')==baseline['audit_completion_sha256'],'Historical completion changed')
    for rel,digest in read(store.work/'artifact-checksums.json').items():ctx.verify((store.work/rel).relative_to(ROOT).as_posix(),digest)
    require({p.relative_to(ROOT).as_posix() for p in store.events.glob('*.json')}==set(baseline['previous_visual_events']),'Historical visual event set changed')
    require(sha(ROOT/'database/scripts/quality_audit.py')==store.identity['audit_code_sha256'],'Source audit algorithm changed')
    for path,digest in baseline['previous_visual_events'].items():ctx.verify(path,digest)
    original=prepare_bank(store.bank_path);require(not original['global_errors'],'Original bank failed preflight')
    require(all(c['automatic']=='passed' for r in original['records'] for c in r['verification'].values()),'Original structural/evidence error')
    repairs=read(out/'repair-proposals.json');caption=read(out/'caption-repairs.json')
    require(repairs['base_bank_sha256']==sha(store.bank_path) and repairs['pdf_sha256']==caption['pdf_sha256']==sha(store.pdf_path),'Corrections refer to different sources')
    records,raw,filtered=apply_repairs(base,repairs,caption,ctx,store.pdf_path)
    require(records==read(out/'repaired-records-complete.json')['records'],'Candidate differs from replayed corrections')
    require(not assembly_errors(records,raw,filtered),'Reassembled source text/options differ')
    bykey,repaired,prior=inspected_evidence(out,store,ctx)
    sample=read(out/'sample-design.json');design=stratified_sample(base['records'],150,sample['seed'])
    require(all(sample[k]==v for k,v in design.items()),'Sample design was modified')
    require(sample['bank_sha256']==sha(store.bank_path),'Sample from another population')
    require(set(sample['source_keys'])<=set(bykey),'Random sample not fully inspected')
    flagged=set(read(out/'triage-plan.json')['source_keys']);require(flagged=={k for k,r in store.records.items() if r['issues']},'Flagged population changed')
    require(flagged<=set(bykey)|set(prior),'Flagged records not all reviewed')
    changed={c['source_key'] for c in repairs['changes']+caption['changes']}
    require(changed<=set(repaired),'Every corrected record needs fresh visual inspection')
    final_bykey={q['source_key']:q for q in records}
    # The final viewed payload, not merely a rendered page, must be exactly the released record.
    for key in changed:
        require(any(read(ROOT/r['path'])['question_payload_sha256']==fingerprint(final_bykey[key]) for r in repaired[key]),'Corrected payload not inspected: '+key)
    observed={read(ROOT/r['path'])['source_key'] for refs in bykey.values() for r in refs if read(ROOT/r['path']).get('parser_defect')}
    require(observed<=changed,'An observed parser defect is unresolved')
    known_codes={'rendered_illustration_difference','hyphen_space_inside_word','independent_complete_span_difference','independent_pdf_line_difference','pdf_line_end_hyphen','vector_context_requires_visual_review','mixed_script_token','unbalanced_brackets'}
    require(all(i['code'] in known_codes and i['severity']!='error' for k in flagged for i in store.records[k]['issues']),'Unknown or structural problem needs review')
    triage=[]
    for key in sorted(flagged):
        row=store.records[key];decisions=[]
        for issue in row['issues']:
            code=issue['code']
            if key in changed and code in {'hyphen_space_inside_word','pdf_line_end_hyphen','independent_complete_span_difference','independent_pdf_line_difference','vector_context_requires_visual_review'}:resolution='source_proven_repair_visually_rechecked'
            elif code=='rendered_illustration_difference':resolution='visually_matching_figure_resampling_difference'
            elif code=='vector_context_requires_visual_review':resolution='vector_context_visually_verified'
            elif code in {'hyphen_space_inside_word','mixed_script_token','unbalanced_brackets'}:resolution='source_typography_preserved_as_annotation'
            else:resolution='source_span_visually_matches_font_or_header_extraction_difference'
            decisions.append({**issue,'resolution':resolution,'resolved':True})
        triage.append({'source_key':key,'issues':decisions,'fresh_inspection':bykey.get(key,[]),'previous_evidence_reused':prior.get(key,[]) if key not in bykey else [],'repair_recheck':repaired.get(key,[])})
    duplicates=defaultdict(list);checks=[];original_bykey={r['source_key']:r for r in original['records']}
    visual_keys=set(bykey)|set(prior);policy={'id':POLICY,'scope':'general_practice','sample_size':150,'unresolved_content':0,'source_bound':True,'individual_visual_approval_required':False}
    for q in records:
        key=q['source_key'];old=original_bykey[key];row=store.records[key];verification={}
        require(q['categories']==[],'New category mapping needs source evidence')
        for part in COMPONENTS:
            previous=old['verification'][part];c=copy.deepcopy(previous)
            c['visual']='inherited_verified' if previous['review']=='verified' else 'not_reviewed'
            if part in {'text','options','images'} and key in visual_keys:c['visual']='verified';c['visual_evidence']=repaired.get(key) or bykey.get(key) or prior[key]
            if part!='answer':
                c['automatic']='passed';c['review']='verified' if c['visual'] in {'verified','inherited_verified'} else 'qa_accepted'
                c['review_basis']='individual_source_comparison' if c['visual']=='verified' else ('preserved_source_review' if c['visual']=='inherited_verified' else POLICY)
                c['issues']=[]
            if part=='category':c.update(scope='unassigned_general_practice_only',category_specific_testing_ready=False)
            verification[part]=c
        verification['_quality_policy']=copy.deepcopy(policy)
        annotations=[{'component':i['component'],'code':i['code'],'basis':'visually_reproduced_in_source; original text retained'} for i in row['issues'] if i['code'] in {'unbalanced_brackets','mixed_script_token'} or (i['code']=='hyphen_space_inside_word' and key not in changed)]
        for ref in bykey.get(key,[]):
            note=read(ROOT/ref['path']).get('note','')
            if key in {'34:5','53:5','53:1','16.1:34','49:1','52:31'}:annotations.append({'component':'source','code':'source_typography_or_printed_pagination','note':note})
        q['quality']={'verification':verification,'source_annotations':annotations,'heading_category_candidates':row['heading_category_candidates'],
            'corrections':[c for c in repairs['changes']+caption['changes'] if c['source_key']==key],
            'active_scope':'general_practice' if q['status']=='confirmed' else None,'category_specific_testing_ready':False}
        q['quality']['eligible_for_general_practice']=q['status']=='confirmed' and key not in FORCED_REVIEW and checks_ready(verification)
        checks.append({'source_key':key,'payload':q,'source_fingerprint':source_fingerprint(q),'verification':verification,'ready_for_use':q['quality']['eligible_for_general_practice']})
        sig=(norm(q['body']),tuple(norm(o['body']) for o in q['options']),tuple(a['sha256'] for a in q['images'] if a['role']=='illustration'))
        duplicates[sig].append(q)
        for a in q['images']:ctx.verify(a['path'],a['sha256'],image=True)
    require(all(len({q['correct_ordinal'] for q in group})==1 for group in duplicates.values()),'Conflicting duplicate records')
    release=copy.deepcopy(base['release']);release['edition']+='-qa1'
    sample_errors=sorted(set(sample['source_keys'])&observed)
    weighted=sum(s['population']*len(set(s['source_keys'])&observed)/s['sample_size'] for s in sample['strata'])/len(records)
    report={'total_records':len(records),'automatic_structure_and_source_checks_passed':len(records),'flagged_records_reviewed':len(flagged),
        'previous_11_findings_records':len({e['source_key'] for e in read(store.work/'final-reviewed/visual-findings.json')['events']}),
        'corrected_records':len(changed),'correction_kind_counts':dict(Counter(c['kind'] for c in repairs['changes']+caption['changes'])),
        'random_sample':{'size':150,'sections':len({s['section_id'] for s in sample['strata']}),'strata':len(sample['strata']),
            'illustrated_questions':sum(s['sample_size'] for s in sample['strata'] if s['illustrated']),
            'baseline_parser_error_questions':sample_errors,'baseline_parser_error_fraction':len(sample_errors)/150,
            'baseline_design_weighted_error_estimate':weighted,'post_repair_observed_errors':0,
            'limitations':'Same fixed sample rechecked after repairs, not an independent holdout. Unequal stratified sampling; no simple-random confidence interval claimed. Zero observed residual errors does not prove zero population errors.'},
        'distinct_new_comparisons':len(set(bykey)|set(repaired)),'distinct_compared_including_reused_evidence':len(visual_keys),
        'general_practice_qa_accepted':sum(r['ready_for_use'] for r in checks),'individual_visual_status_not_inferred_from_sampling':True,
        'official_key_confirmed':sum(q['status']=='confirmed' for q in records),'confirmed_external':sum(q['status']=='confirmed_external' for q in records),
        'held_from_active_testing':sorted(q['source_key'] for q in records if q['status']=='confirmed_external'),
        'official_content_repeats':[[q['source_key'] for q in group] for group in duplicates.values() if len(group)>1],
        'unresolved_content_defects':[],'category_assignments_created':0,'category_specific_testing_ready':False,
        'image_resources':sum(len(q['images']) for q in records),'display_illustrations':sum(a['role']=='illustration' for q in records for a in q['images']),
        'rights_status':release['rights_status'],'postgresql_accessed':False,'commit_performed':False,'push_performed':False}
    return base,release,records,checks,triage,report


def build(out,name='final-release'):
    require(Path(name).name==name and name not in {'','.','..'},'Output must be a new directory name')
    base,release,records,rows,triage,report=derive(out);final=out/name;final.mkdir(exist_ok=False)
    # Freeze every dependency of the release, including unmodified original manifests and visual PNGs.
    ctx=Context();paths={}
    for p in (out/'inspection-events').glob('*.json'):
        e=read(p);paths[p.relative_to(ROOT).as_posix()]=sha(p);proof=ROOT/e['proof_path'];paths[e['proof_path']]=sha(proof)
        for f in read(proof)['files']:paths[f['path']]=f['sha256']
    for p in list((local_path('content-quality-v2')/'sections').glob('*.json'))+[local_path('content-quality-v2/run.json'),local_path('content-quality-v2/completion.json')]:paths[p.relative_to(ROOT).as_posix()]=sha(p)
    for name in ['sample-design.json','triage-plan.json','baseline-manifest.json','repair-proposals.json','caption-repairs.json','repaired-records-complete.json']:
        p=out/name;paths[p.relative_to(ROOT).as_posix()]=sha(p)
    for rel,digest in read(out/'baseline-manifest.json')['previous_visual_events'].items():
        paths[rel]=digest;e=read(ROOT/rel);paths[e['evidence']['path']]=e['evidence']['sha256']
        for f in read(ROOT/e['evidence']['path'])['files']:paths[f['path']]=f['sha256']
    paths[(ROOT/'database/scripts/quality_audit.py').relative_to(ROOT).as_posix()]=sha(ROOT/'database/scripts/quality_audit.py')
    for name in ['quality_release_adapter.py','bank_adapter.py','postgres_importer.py','pdf_text_cleanup.py','pdf_illustrations.py','release_quality.py','full_bank.py','batch_official.py']:
        p=ROOT/'database/scripts'/name;paths[p.relative_to(ROOT).as_posix()]=sha(p)
    for p in (ROOT/'database/migrations').glob('*.sql'):paths[p.relative_to(ROOT).as_posix()]=sha(p)
    manifest=final/'evidence-manifest.json';write_json(manifest,{'files':paths})
    bank={**{k:copy.deepcopy(base[k]) for k in ['asset_path_base','source_documents','topics','expected_question_count']},
        'format':'degree-pdr-bank/3','release':release,'records':records,
        'quality_release':{'policy':POLICY,'work_path':out.relative_to(ROOT).as_posix(),'base_bank':evidence_ref(local_path('external-answer-confirmations/final/bank.json')),
            'evidence_manifest':evidence_ref(manifest)},'readiness':report}
    write_json(final/'bank.json',bank);write_json(final/'summary.json',report);write_json(final/'triage-resolutions.json',{'records':triage})
    workstation=final/'review-workstation';workstation.mkdir();grouped=defaultdict(list);store=ContentStore(local_path('content-quality-v2'))
    write_json(workstation/'run.json',{'bank_path':(final/'bank.json').relative_to(ROOT).as_posix(),'bank_sha256':sha(final/'bank.json'),
        'pdf_path':store.identity['pdf_path'],'pdf_sha256':store.identity['pdf_sha256']})
    (workstation/'sections').mkdir()
    for q in records:
        row=copy.deepcopy(store.records[q['source_key']]);row['record']=q;row['issues']=[]
        row['verification']={part:{'automatic':c['automatic'],'visual':c['visual'],'previous_review':c['review']} for part,c in q['quality']['verification'].items() if part in COMPONENTS}
        grouped[q['topic_code']].append(row)
    for sid,items in grouped.items():write_json(workstation/'sections'/(sid+'.json'),{'records':items})
    write_json(final/'confirmed.json',{'records':[q for q in records if q['status']=='confirmed']})
    write_json(final/'external-confirmed.json',{'records':[q for q in records if q['status']=='confirmed_external']})
    write_json(final/'needs-review.json',{'records':[q for q in records if not q['quality']['eligible_for_general_practice']]})
    projected=projection([q for q in records if q['quality']['eligible_for_general_practice']],base['topics'],release,base['source_documents'])
    validate_projection(projected,ROOT/'database/migrations/001_initial.sql')
    from pglast import parse_sql
    for path in (ROOT/'database/migrations').glob('*.sql'):parse_sql(path.read_text(encoding='utf-8'))
    write_json(final/'postgres-projection.json',projected)
    bundle=prepare_quality_bank(final/'bank.json');write_json(final/'import-bundle.json',bundle)
    write_json(final/'offline-schema-check.json',{'records_staged':len(rows),'core_questions_projected':len(projected['tables']['question']),
        'table_rows':{k:len(v) for k,v in projected['tables'].items()},'sql_syntax_and_projection_checks':'passed',
        'required_migration':'003_quality_acceptance.sql','database_execution':False})
    write_json(final/'checksums.json',{p.relative_to(final).as_posix():sha(p) for p in final.rglob('*.json')})
    print(json.dumps(report,ensure_ascii=True,indent=2))


def prepare_quality_bank(bank_path,expected_count=2332):
    bank_path=Path(bank_path).resolve();bank=read(bank_path);ctx=Context()
    require(bank.get('format')=='degree-pdr-bank/3','Unsupported QA bank')
    ref=bank['quality_release']['evidence_manifest'];manifest=ctx.load(ref['path'],ref['sha256'])
    for path,digest in manifest['files'].items():ctx.verify(path,digest)
    ref=bank['quality_release']['base_bank'];ctx.verify(ref['path'],ref['sha256'])
    base,release,records,rows,triage,report=derive(ctx.path(bank['quality_release']['work_path']))
    require(bank['quality_release']['policy']==POLICY and bank['records']==records and bank['release']==release and bank['readiness']==report,'QA bank differs from evidence-derived release')
    require(len(records)==bank['expected_question_count']==expected_count and bank['topics']==base['topics'] and bank['source_documents']==base['source_documents'] and bank['asset_path_base']=='project_root','QA coverage or metadata changed')
    for name,status in [('confirmed.json','confirmed'),('external-confirmed.json','confirmed_external')]:
        require(read(bank_path.parent/name)['records']==[q for q in records if q['status']==status],'QA split changed')
    require(read(bank_path.parent/'needs-review.json')['records']==[q for q in records if not q['quality']['eligible_for_general_practice']],'QA review split changed')
    bundle={'format':'degree-pdr-import/1','release':release,'source_documents':base['source_documents'],'topics':base['topics'],'records':rows,
        'expected_question_count':expected_count,'global_errors':[],'official_content_repeats':report['official_content_repeats'], 'quality_policy':POLICY}
    bundle['bundle_sha256']=fingerprint(bundle);bundle['input_bank']=bank_path.relative_to(ROOT).as_posix();bundle['input_bank_sha256']=sha(bank_path)
    return bundle


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',default='quality-release');p.add_argument('--name',default='final-release');a=p.parse_args();build(local_path(a.work),a.name)
