"""Validate canonical bank records and prepare an auditable PostgreSQL import bundle."""
from __future__ import annotations
import argparse,copy,hashlib,json,re
from collections import Counter,defaultdict
from datetime import datetime,timezone
from pathlib import Path
from PIL import Image
from import_official import ROOT,local_path,norm,sha,write_json
from build_final_bank import content_hash
from review_tool import verified_label_options
from external_answers import EXTERNAL_STATUS,verify_external_confirmation

COMPONENTS=('answer','text','options','category','images')
FORCED_REVIEW={'53:39','54:24'}
CATEGORY=re.compile(r'(A1?|B1?|C1?E?|D1?E?|BE|T)')


def read(path):return json.loads(path.read_text(encoding='utf-8'))
def fingerprint(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def source_fingerprint(q):
    """Review promotions and previously unknown answers may change; source content may not."""
    return fingerprint({k:q.get(k) for k in ['source_key','topic_code','question_number','body','source_pages','images']} |
                       {'options':([{'ordinal':o.get('ordinal'),'body':o.get('body')} if isinstance(o,dict) else o
                                    for o in q['options']] if isinstance(q.get('options'),list) else q.get('options'))})


def checks_ready(checks):
    policy=checks.get('_quality_policy',{})
    accepted=(policy.get('id')=='source-bound-stratified-qc/1' and policy.get('scope')=='general_practice'
              and type(policy.get('sample_size')) is int and policy['sample_size']>=150
              and type(policy.get('unresolved_content')) is int and policy['unresolved_content']==0
              and policy.get('source_bound') is True)
    return all(checks.get(k,{}).get('automatic')=='passed' and
               (checks[k].get('review')=='verified' or (k!='answer' and accepted and checks[k].get('review')=='qa_accepted')) for k in COMPONENTS)


class Context:
    def __init__(self,root=ROOT):self.root=Path(root).resolve();self.hashes={};self.json={};self.images=set()
    def path(self,value):
        if not isinstance(value,str) or not value:raise ValueError('missing_path')
        path=(self.root/value).resolve()
        if not path.is_relative_to(self.root):raise ValueError('path_outside_project')
        return path
    def verify(self,value,digest,image=False):
        path=self.path(value)
        if not re.fullmatch('[0-9a-f]{64}',str(digest or '')):raise ValueError('invalid_sha256')
        if path not in self.hashes:self.hashes[path]=sha(path)
        if self.hashes[path]!=digest:raise ValueError('file_hash_mismatch')
        if image and path not in self.images:
            with Image.open(path) as im:im.verify()
            self.images.add(path)
        return path
    def load(self,value,digest=None):
        path=self.verify(value,digest) if digest else self.path(value)
        if path not in self.json:self.json[path]=read(path)
        return self.json[path]


def component():return {'automatic':'passed','review':'needs_review','issues':[],'review_basis':None}


def validate_record(q,topics,documents,ctx):
    checks={k:component() for k in COMPONENTS};key=q['source_key']
    def issue(part,code,severity='error',detail=None):
        checks[part]['issues'].append({'code':code,'severity':severity,**({'detail':detail} if detail else {})})
        if severity=='error':checks[part]['automatic']='failed'
    # Invalid JSON shapes are quarantined, not allowed to abort validation of
    # the rest of the bank or silently lose their source identity.
    if (not isinstance(q.get('options'),list) or any(not isinstance(o,dict) for o in q['options']) or
        not isinstance(q.get('images'),list) or any(not isinstance(a,dict) for a in q['images'])):
        for part in COMPONENTS:issue(part,'invalid_record_array_structure')
        return {'source_key':key,'payload':q,'source_fingerprint':source_fingerprint(q),
                'verification':checks,'ready_for_use':False}
    raw=None;source_ok=False;repair=None
    try:
        source=ctx.load(q.get('source_json'),q.get('source_json_sha256'))
        matches=[r for r in source.get('questions',[]) if r.get('source_key')==key]
        if len(matches)!=1:raise ValueError('source_record_not_unique')
        raw=matches[0];source_ok=True
        if q.get('source_option_repair'):
            ref=q['source_option_repair'];repair=ctx.load(ref['path'],ref['sha256'])
            recovered=verified_label_options(raw,repair,q['source_json_sha256'],documents['questions']['sha256'])
            raw={**raw,'options':recovered}
    except (OSError,ValueError,KeyError,TypeError) as error:
        source_ok=False
        for part in ['text','options','category','images']:issue(part,'source_evidence_invalid',detail=type(error).__name__)
    text=q.get('body');options=q.get('options',[])
    if not isinstance(text,str) or not text.strip():issue('text','missing_question_text')
    elif source_ok:
        blocks=norm(' '.join(b['text'] for b in raw.get('source_blocks',[])))
        if norm(text)!=norm(raw.get('body','')) or norm(text) not in blocks:issue('text','question_text_not_matched_to_source')
        else:checks['text']['source_match']=True
        if q.get('question_text_review_status')=='reviewed' and raw.get('reviewed') is True:
            checks['text'].update(review='verified',review_basis='preserved_explicit_source_page_review')
    if not isinstance(options,list):options=[];issue('options','options_not_an_array')
    ordinals=[o.get('ordinal') for o in options if isinstance(o,dict)]
    if not 2<=len(options)<=5 or len(ordinals)!=len(options):issue('options','option_count_out_of_range')
    if any(type(n) is not int for n in ordinals) or ordinals!=list(range(1,len(options)+1)):issue('options','non_contiguous_or_duplicate_options')
    if any(not isinstance(o.get('body'),str) or not o['body'].strip() for o in options):issue('options','empty_option_text')
    bodies=[norm(o['body']) for o in options if isinstance(o.get('body'),str)]
    if len(bodies)!=len(set(bodies)):issue('options','duplicate_option_text')
    if source_ok:
        expected=[{'ordinal':o.get('ordinal'),'body':norm(o['body']) if isinstance(o.get('body'),str) else ''} for o in raw.get('options',[])]
        actual=[{'ordinal':o.get('ordinal'),'body':norm(o['body']) if isinstance(o.get('body'),str) else ''} for o in options]
        blocks=norm(' '.join(b['text'] for b in raw.get('source_blocks',[])))
        if expected!=actual or any(body not in blocks for body in bodies):issue('options','option_text_or_number_not_matched_to_source')
        else:checks['options']['source_match']=True
        if raw.get('reviewed') is True or repair is not None:
            checks['options'].update(review='verified',review_basis='native_pdf_label_review' if repair else 'preserved_explicit_source_page_review')
    answer=q.get('correct_ordinal');status=q.get('status')
    if status==EXTERNAL_STATUS:
        try:
            if type(answer) is not int or answer not in ordinals:raise ValueError('External answer is absent from options')
            if any(type(o.get('is_correct')) is not bool or o['is_correct']!=(o['ordinal']==answer) for o in options):
                raise ValueError('External correct flags disagree')
            if q.get('answer_source_page') is not None or q.get('official_key_review_status')!='needs_review' or q.get('official_key_correct_ordinal') is not None:
                raise ValueError('External confirmation must preserve unknown official-key answer')
            ev=q['answer_evidence']
            if ev.get('method')!='external_source_confirmation' or ev.get('official_key_2025_verified') is not False:
                raise ValueError('External confirmation misclassified as official')
            proof=verify_external_confirmation(q,ev['external_confirmation'],ctx)
            checks['answer'].update(review='verified_external',review_basis=proof['basis'],official_key_review='needs_review')
            issue('answer','external_confirmation_not_official_key_review','review_required')
        except (OSError,ValueError,KeyError,TypeError) as error:issue('answer','external_evidence_invalid',detail=type(error).__name__)
    elif key in FORCED_REVIEW or status=='needs_review':
        checks['answer']['automatic']='pending';issue('answer','answer_needs_review','review_required')
        if answer is not None or any(o.get('is_correct') is not None for o in options):issue('answer','unconfirmed_answer_must_be_null')
    elif status!='confirmed':issue('answer','unknown_answer_status')
    elif type(answer) is not int or answer not in ordinals:issue('answer','correct_answer_not_an_existing_option')
    elif any(type(o.get('is_correct')) is not bool or o['is_correct']!=(o['ordinal']==answer) for o in options):issue('answer','correct_flags_disagree_with_ordinal')
    else:
        try:
            if not 1<=q['answer_source_page']<=documents['answers']['page_count']:raise ValueError('answer_page_out_of_range')
            if datetime.fromisoformat(q['reviewed_at']).tzinfo is None:raise ValueError('review_needs_timezone')
            ev=q['answer_evidence'];ctx.verify(ev['scan_path'],ev['scan_sha256'],image=True)
            if ev.get('review_event'):
                event=ctx.load(ev['review_event'],ev['review_event_sha256'])
                from answer_key_corrections import corrected_event_answer
                if event['source_key']!=key or corrected_event_answer(q,event)!=answer or event['identity_checked'] is not True or event['answer_read_from_scan'] is not True:
                    raise ValueError('review_event_disagrees')
                for kind,d in documents.items():
                    if event['source_hashes'][kind]!=d['sha256']:raise ValueError('wrong_review_edition')
                if event['question_json_sha256']!=q['source_json_sha256']:raise ValueError('review_source_changed')
                if (event['evidence']['source_page']!=q['answer_source_page'] or
                    event['scan_path']!=ev['scan_path'] or event['scan_sha256']!=ev['scan_sha256']):
                    raise ValueError('review_scan_or_page_disagrees')
                for extra in list(event['evidence'].get('source_slices',{}).values())+event.get('additional_visual_evidence',[])+event.get('supporting_evidence',[]):
                    ctx.verify(extra.get('scan_path',extra.get('path')),extra.get('scan_sha256',extra.get('sha256')))
            else:
                if not source_ok or raw.get('correct_ordinal')!=answer:raise ValueError('legacy_answer_not_bound_to_source')
                details=ev.get('details',{})
                if details.get('source_page',details.get('key_page',q['answer_source_page']))!=q['answer_source_page']:
                    raise ValueError('legacy_review_page_disagrees')
                if details.get('document_sha256',documents['answers']['sha256'])!=documents['answers']['sha256']:
                    raise ValueError('legacy_review_edition_disagrees')
                if details.get('correct_ordinal',answer)!=answer:raise ValueError('legacy_review_answer_disagrees')
            checks['answer'].update(review='verified',review_basis='preserved_visual_key_evidence')
        except (OSError,ValueError,KeyError,TypeError) as error:issue('answer','answer_evidence_invalid',detail=type(error).__name__)
    sid=q.get('topic_code');number=q.get('question_number')
    if sid not in topics:issue('category','unknown_topic')
    if type(number) is not int or number<1 or key!=f'{sid}:{number}':issue('category','question_identity_mismatch')
    cats=q.get('categories')
    if not isinstance(cats,list) or any(not isinstance(c,str) or CATEGORY.fullmatch(c) is None for c in cats):issue('category','invalid_category_code')
    elif len(cats)!=len(set(cats)):issue('category','duplicate_category_code')
    elif source_ok:
        if cats!=raw.get('categories',[]):issue('category','category_assignment_not_bound_to_source')
        if q.get('categories_status')=='reviewed' and raw.get('categories_status')=='reviewed':
            checks['category'].update(review='verified',review_basis='preserved_explicit_category_review',
                scope='explicit_mapping' if cats else 'reviewed_without_explicit_mapping')
    pages=q.get('source_pages')
    if not isinstance(pages,list) or not pages or any(type(p) is not int or p<1 or p>documents['questions']['page_count'] for p in pages):issue('text','invalid_source_pages')
    elif len(pages)!=len(set(pages)):issue('text','duplicate_source_page')
    if source_ok and pages!=raw.get('source_pages'):issue('text','source_page_association_changed')
    images=q.get('images',[])
    if not isinstance(images,list):images=[];issue('images','images_not_an_array')
    if source_ok:
        expected=[(i['sha256'],i['source_page']) for i in raw.get('images',[])]
        if expected!=[(i.get('sha256'),i.get('source_page')) for i in images]:issue('images','missing_or_reordered_source_images')
    for asset in images:
        try:
            ctx.verify(asset['path'],asset['sha256'],image=True)
            if asset['source_page'] not in (pages or []):raise ValueError('wrong_image_page')
            if asset.get('role') not in {'illustration','source_option_label'}:raise ValueError('unknown_image_role')
            if asset.get('role')=='source_option_label' and repair is None:raise ValueError('unproven_option_label_role')
        except (OSError,ValueError,KeyError,TypeError) as error:issue('images','missing_or_corrupt_image',detail=type(error).__name__)
    if source_ok and q.get('images_visual_review_status')=='reviewed':
        if raw.get('images_status')=='reviewed':checks['images'].update(review='verified',review_basis='preserved_explicit_image_review')
        elif q.get('source_renders'):
            try:
                for render in q['source_renders']:ctx.verify(render['path'],render['sha256'],image=True)
                checks['images'].update(review='verified',review_basis='preserved_rendered_vector_context_review')
            except (OSError,ValueError,KeyError,TypeError):issue('images','source_render_invalid')
    if isinstance(text,str) and len(options)==len(ordinals) and all(isinstance(o.get('body'),str) for o in options):
        if content_hash(text,options)!=q.get('content_sha256'):issue('text','content_sha256_mismatch')
    for part in COMPONENTS:
        if checks[part]['review']!='verified' and not any(i['severity']=='review_required' for i in checks[part]['issues']):
            issue(part,part+'_review_not_completed','review_required')
    return {'source_key':key,'payload':q,'source_fingerprint':source_fingerprint(q),
            'verification':checks,'ready_for_use':status=='confirmed' and key not in FORCED_REVIEW and checks_ready(checks)}


def prepare_bank(bank_path,expected_count=2332):
    bank_path=Path(bank_path).resolve();ctx=Context();bank=read(bank_path);global_errors=[]
    def fail(code,detail=None):global_errors.append({'code':code,**({'detail':detail} if detail else {})})
    records=bank.get('records',[])
    if len(records)!=expected_count or bank.get('expected_question_count')!=expected_count:fail('question_count_mismatch')
    if bank.get('format') not in {'degree-pdr-bank/1','degree-pdr-bank/2'} or bank.get('asset_path_base')!='project_root':fail('unsupported_canonical_format')
    topics={t.get('code'):t for t in bank.get('topics',[])}
    if len(topics)!=len(bank.get('topics',[])) or any(not k or not t.get('title','').strip() for k,t in topics.items()):fail('invalid_or_duplicate_topic')
    docs={d['kind']:d for d in bank.get('source_documents',[])}
    if set(docs)!={'questions','answers'} or len(docs)!=len(bank.get('source_documents',[])):fail('source_documents_missing_or_duplicate')
    for d in docs.values():
        try:ctx.verify(d['path'],d['sha256'])
        except (OSError,ValueError,KeyError):fail('source_document_hash_mismatch',d.get('kind'))
    partitions=[('confirmed.json','confirmed'),('needs-review.json','needs_review')]
    if bank.get('format')=='degree-pdr-bank/2':partitions.append(('external-confirmed.json',EXTERNAL_STATUS))
    elif any(q.get('status')==EXTERNAL_STATUS for q in records):fail('external_confirmation_requires_format_2')
    for name,state in partitions:
        try:
            split=read(bank_path.parent/name)['records'];expected=[q for q in records if q.get('status')==state]
            if split!=expected:fail('split_does_not_match_bank',name)
        except (OSError,KeyError,ValueError):fail('split_missing_or_invalid',name)
    keys=[q.get('source_key') for q in records]
    if any(not isinstance(k,str) or not k for k in keys) or len(set(keys))!=len(keys):fail('missing_or_duplicate_source_key')
    if global_errors and (len(set(keys))!=len(keys) or set(docs)!={'questions','answers'}):
        return {'global_errors':global_errors,'records':[],'topics':list(topics.values()),'source_documents':list(docs.values()),'release':bank.get('release',{})}
    adapted=[validate_record(q,topics,docs,ctx) for q in records]
    by_topic=defaultdict(list);content=defaultdict(list);source_keys=set()
    for row in adapted:
        q=row['payload'];by_topic[q.get('topic_code')].append(q.get('question_number'))
        if isinstance(q.get('body'),str) and isinstance(q.get('options'),list) and all(isinstance(o,dict) and isinstance(o.get('body'),str) for o in q['options']) and isinstance(q.get('images'),list) and all(isinstance(a,dict) for a in q['images']):
            content[(norm(q['body']),tuple(norm(o['body']) for o in q['options']),tuple(a.get('sha256') for a in q['images'] if a.get('role')=='illustration'))].append(row)
        try:source_keys.update(r['source_key'] for r in ctx.load(q['source_json'],q['source_json_sha256'])['questions'])
        except (OSError,ValueError,KeyError):pass
    if source_keys!=set(keys):fail('canonical_source_coverage_mismatch',{'missing':sorted(source_keys-set(keys)),'extra':sorted(set(keys)-source_keys)})
    for sid in topics:
        numbers=by_topic[sid]
        if not numbers or any(type(n) is not int for n in numbers) or sorted(numbers)!=list(range(1,max(numbers,default=0)+1)):fail('question_numbering_gap_or_duplicate',sid)
    repeats=[]
    for group in content.values():
        if len(group)<2:continue
        confirmed={r['payload']['correct_ordinal'] for r in group if r['payload'].get('status') in {'confirmed',EXTERNAL_STATUS}}
        ids=[r['source_key'] for r in group];repeats.append(ids)
        if len(confirmed)>1:
            for r in group:
                r['verification']['answer']['automatic']='failed';r['verification']['answer']['issues'].append({'code':'duplicate_content_answer_conflict','severity':'error','detail':ids});r['ready_for_use']=False
    if global_errors:
        for r in adapted:r['ready_for_use']=False
    prepared={'format':'degree-pdr-import/1','release':bank['release'],'source_documents':bank['source_documents'],
              'topics':bank['topics'],'records':adapted,'expected_question_count':expected_count,
              'global_errors':global_errors,'official_content_repeats':repeats}
    prepared['bundle_sha256']=fingerprint(prepared)
    return prepared


def readiness_report(bundle):
    issues=[];counts={part:Counter() for part in COMPONENTS};ready=0
    for r in bundle['records']:
        ready+=r['ready_for_use']
        for part in COMPONENTS:
            c=r['verification'][part]
            counts[part][c['automatic']]+=1;counts[part]['review_'+c['review']]+=1
            for i in c['issues']:issues.append({'source_key':r['source_key'],'component':part,**i})
    return {'total_records':len(bundle['records']),'fully_ready':ready,'not_ready':len(bundle['records'])-ready,
            'answer_confirmed':sum(r['verification']['answer']['review']=='verified' for r in bundle['records']),
            'answer_external_confirmed':sum(r['verification']['answer']['review']=='verified_external' for r in bundle['records']),
            'answer_supported_total':sum(r['verification']['answer']['review'] in {'verified','verified_external'} for r in bundle['records']),
            'component_counts':{k:dict(v) for k,v in counts.items()},'global_errors':bundle['global_errors'],
            'records_with_structural_errors':len({i['source_key'] for i in issues if i['severity']=='error'}),
            'question_ids_with_issues':sorted({i['source_key'] for i in issues}),
            'issues':issues,'official_content_repeats':bundle.get('official_content_repeats',[])}


def prepare_files(bank_path,out):
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    prepared=prepare_bank(bank_path);report=readiness_report(prepared)
    prepared['input_bank']=str(Path(bank_path).resolve().relative_to(ROOT)).replace('\\','/')
    prepared['input_bank_sha256']=sha(Path(bank_path))
    write_json(out/'import-bundle.json',prepared);write_json(out/'readiness.json',report)
    write_json(out/'issues.json',{'global_errors':report['global_errors'],'issues':report['issues']})
    write_json(out/'ready.json',{'records':[r for r in prepared['records'] if r['ready_for_use']]})
    write_json(out/'quarantine.json',{'records':[r for r in prepared['records'] if not r['ready_for_use']]})
    write_json(out/'checksums.json',{p.name:sha(p) for p in out.glob('*.json')})
    print(json.dumps({k:report[k] for k in ['total_records','fully_ready','not_ready','answer_confirmed','records_with_structural_errors','global_errors']},ensure_ascii=False,indent=2))
    return prepared,report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bank',default='official-reconciliation/final/bank.json')
    parser.add_argument('--out',required=True);args=parser.parse_args()
    prepare_files(local_path(args.bank),local_path(args.out))
