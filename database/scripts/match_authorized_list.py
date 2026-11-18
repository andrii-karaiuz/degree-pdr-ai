"""Offline alignment of an authorized selection. No downloader or bank mutation."""
import argparse,hashlib,json,re,unicodedata
from collections import Counter
from datetime import datetime,timezone
from difflib import SequenceMatcher
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]


def normal(text):
    if not isinstance(text,str):return ''
    text=unicodedata.normalize('NFC',text).translate(str.maketrans({'’':"'",'ʼ':"'",'\u00a0':' '}))
    return re.sub(r'\s+',' ',text).strip().casefold()


def validate_permission(permission,root=ROOT):
    """A recorded human rights review, never an inference from public access."""
    if permission.get('status')!='granted' or permission.get('covers_ranking_selection') is not True:
        raise ValueError('Explicit permission covering the ranking selection is required')
    for field in ['source_url','rights_holder','permission_reference','reviewer','reviewed_at']:
        if not isinstance(permission.get(field),str) or not permission[field].strip():raise ValueError('Missing permission field: '+field)
    if not permission['source_url'].startswith(('https://','http://')):raise ValueError('Invalid source URL')
    if not {'match','redistribute_ranking'}<=set(permission.get('allowed_uses',[])):raise ValueError('Permission does not cover intended uses')
    reviewed=datetime.fromisoformat(permission['reviewed_at'])
    if reviewed.tzinfo is None or reviewed>datetime.now(timezone.utc):raise ValueError('Invalid review timestamp')
    if permission.get('expires_at'):
        expiry=datetime.fromisoformat(permission['expires_at'])
        if expiry.tzinfo is None or expiry<=datetime.now(timezone.utc):raise ValueError('Permission has expired')
    evidence=permission.get('evidence',{});path=(root/str(evidence.get('path',''))).resolve()
    if not any(path.is_relative_to((root/'database'/name).resolve()) for name in ['generated','raw']):raise ValueError('Permission evidence must remain in local excluded storage')
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=evidence.get('sha256'):raise ValueError('Permission evidence missing or changed')


def options(record):
    values=record.get('options',[])
    if not isinstance(values,list) or not 2<=len(values)<=5:return None
    if any(not isinstance(o,dict) for o in values):return None
    if any(type(o.get('ordinal')) is not int for o in values) or [o.get('ordinal') for o in values]!=list(range(1,len(values)+1)):return None
    bodies=[normal(o.get('body')) for o in values]
    return tuple(bodies) if all(bodies) else None


def match_records(bank,external,permission,root=ROOT):
    validate_permission(permission,root)
    keys=[q['source_key'] for q in bank]
    if len(keys)!=len(set(keys)):raise ValueError('Duplicate official source keys')
    duplicates=Counter(str(q.get('external_id','')) for q in external)
    output=[]
    for position,entry in enumerate(external,1):
        external_id=str(entry.get('external_id',''));section=str(entry.get('section_code',''))
        body=normal(entry.get('body'));answers=options(entry)
        result={'external_id':external_id,'external_position':position,'status':'needs_review','source_key':None,'candidates':[]}
        if not external_id or duplicates[external_id]>1:result['reason']='missing_or_duplicate_external_id'
        elif not body or answers is None or not re.fullmatch(r'\d+(?:\.\d+)?',section):result['reason']='incomplete_external_record'
        else:
            in_section=[q for q in bank if q['source_key'].split(':')[0]==section]
            exact=[q for q in in_section if normal(q.get('body'))==body and options(q)==answers]
            if len(exact)==1:
                result.update(status='matched_exact',source_key=exact[0]['source_key'],reason='section_text_and_ordered_options_match')
            elif len(exact)>1:
                result.update(reason='ambiguous_official_duplicates',candidates=[{'source_key':q['source_key']} for q in exact])
            else:
                same_text=[q for q in bank if normal(q.get('body'))==body]
                result['reason']='section_or_options_mismatch' if same_text else 'text_mismatch_or_unknown_edition'
                candidates=same_text or sorted(in_section,key=lambda q:SequenceMatcher(None,body,normal(q.get('body'))).ratio(),reverse=True)[:3]
                result['candidates']=[{'source_key':q['source_key'],'text_similarity':round(SequenceMatcher(None,body,normal(q.get('body'))).ratio(),4)} for q in candidates[:5]]
        output.append(result)
    counts=Counter(row['source_key'] for row in output if row['source_key'])
    for row in output:
        if row['source_key'] and counts[row['source_key']]>1:
            row.update(status='needs_review',reason='duplicate_official_target',candidates=[{'source_key':row['source_key']}],source_key=None)
    return {'source_url':permission['source_url'],'permission_reference':permission['permission_reference'],
            'permission_evidence_sha256':permission['evidence']['sha256'],'records':output,
            'matched':sum(r['status']=='matched_exact' for r in output),'needs_review':sum(r['status']=='needs_review' for r in output),
            'activated':False,'answer_fields_imported':False,
            'notice':'Evidence and the human review must establish permission; a matching hash is not legal authorization.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['permission','external','bank','out']:parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();permission=json.loads(args.permission.read_text('utf-8'));validate_permission(permission)
    bank=json.loads(args.bank.read_text('utf-8'));external=json.loads(args.external.read_text('utf-8'))
    if external.get('source_url')!=permission['source_url']:raise ValueError('External source differs from permission scope')
    result=match_records(bank['records'],external['records'],permission)
    out=args.out.resolve()
    if not out.is_relative_to((ROOT/'database/generated').resolve()):raise ValueError('Output must remain outside Git in database/generated')
    result['input_sha256']={k:hashlib.sha256(getattr(args,k).read_bytes()).hexdigest() for k in ['permission','external','bank']}
    out.mkdir(parents=True,exist_ok=False);(out/'matches.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'matched':result['matched'],'needs_review':result['needs_review'],'activated':False}))


if __name__=='__main__':main()
