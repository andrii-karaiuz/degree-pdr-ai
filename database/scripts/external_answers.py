"""Attach explicit external answer evidence without claiming a scanned-key review."""
from __future__ import annotations
import argparse,copy,json
from datetime import datetime,timezone
from html.parser import HTMLParser
from pathlib import Path
from import_official import ROOT,local_path,norm,sha,write_json
from build_final_bank import content_hash

EXTERNAL_STATUS='confirmed_external'


class QuestionPage(HTMLParser):
    """Read only visible question/numbered-option markup and its answer declaration."""
    BLOCK_BREAKS={'br','p','div','li','tr','td','section'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.questions=[];self.options=[];self.declarations=[];self.in_question=False
        self.current=None;self.span_depth=0;self.explanation_depth=0;self.explanation=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);classes=a.get('class','').split()
        if tag in self.BLOCK_BREAKS:self.handle_data(' ')
        if tag=='section' and 'data-correct-variant' in a:
            self.declarations.append((a.get('data-question-id'),int(a['data-correct-variant'])))
        if tag=='h1' and 'test2-question-text' in classes:
            self.in_question=True;self.questions.append([])
        if tag=='button' and 'test2-answer-btn' in classes:
            if self.current is not None:raise ValueError('Nested answer button')
            self.current={'ordinal':int(a['data-v']),'parts':[],'external_question_id':a['data-id']}
        if tag=='span' and self.current is not None:
            if self.span_depth:self.span_depth+=1
            elif 'test2-answer-text' in classes:self.span_depth=1
        if tag=='div':
            if self.explanation_depth:self.explanation_depth+=1
            elif 'test-help-correct-answer' in classes:self.explanation_depth=1
    def handle_data(self,data):
        if self.in_question:self.questions[-1].append(data)
        if self.current is not None and self.span_depth:self.current['parts'].append(data)
        if self.explanation_depth:self.explanation.append(data)
    def handle_endtag(self,tag):
        if tag=='h1':self.in_question=False
        if tag=='span' and self.span_depth:self.span_depth-=1
        if tag=='button' and self.current is not None:
            self.options.append({'ordinal':self.current['ordinal'],'body':''.join(self.current['parts']).strip(),
                                 'external_question_id':self.current['external_question_id']})
            self.current=None;self.span_depth=0
        if tag=='div' and self.explanation_depth:self.explanation_depth-=1
        if tag in self.BLOCK_BREAKS-{'br'}:self.handle_data(' ')

    def handle_startendtag(self,tag,attrs):
        if tag=='br':self.handle_starttag(tag,attrs)
        else:super().handle_startendtag(tag,attrs)


def parse_question_page(html):
    p=QuestionPage();p.feed(html);p.close()
    if len(p.questions)!=1 or len(p.declarations)!=1:raise ValueError('External question is not unique')
    external_id,answer=p.declarations[0]
    if any(o['external_question_id']!=external_id for o in p.options):raise ValueError('Mixed external identities')
    options=[{'ordinal':o['ordinal'],'body':o['body']} for o in p.options]
    if not 2<=len(options)<=5 or [o['ordinal'] for o in options]!=list(range(1,len(options)+1)):
        raise ValueError('External option numbering invalid')
    if answer not in [o['ordinal'] for o in options]:raise ValueError('Invalid external correct ordinal')
    return {'external_question_id':external_id,'body':''.join(p.questions[0]).strip(),'options':options,
            'correct_ordinal':answer,'answer_explanation':''.join(p.explanation).strip()}


def plain_options(q):return [{'ordinal':o['ordinal'],'body':o['body']} for o in q['options']]


def verify_external_confirmation(q,reference,ctx):
    """Bind an explicit review to frozen source bytes, exact local content and ordinal."""
    proof=ctx.load(reference['path'],reference['sha256'])
    if proof['format']!='degree-pdr-external-confirmation/1' or proof['official_key_2025_verified'] is not False:
        raise ValueError('External evidence must not assert official key verification')
    if (proof['source_key']!=q['source_key'] or proof['correct_ordinal']!=q['correct_ordinal'] or
        proof['body']!=q['body'] or proof['options']!=plain_options(q) or
        proof['content_sha256']!=content_hash(q['body'],q['options']) or
        proof['source_json_sha256']!=q['source_json_sha256']):
        raise ValueError('External evidence does not match local content or selected ordinal')
    if (datetime.fromisoformat(proof['reviewed_at']).tzinfo is None or not proof.get('reviewer') or
        q.get('reviewed_at')!=proof['reviewed_at']):
        raise ValueError('External review identity missing')
    base=ctx.load(proof['base_bank']['path'],proof['base_bank']['sha256'])
    originals=[r for r in base['records'] if r['source_key']==q['source_key']]
    if len(originals)!=1 or originals[0]['status']!='needs_review' or originals[0]['correct_ordinal'] is not None:
        raise ValueError('External supplement may only fill a previously unknown answer')
    old=originals[0]
    if old['body']!=q['body'] or plain_options(old)!=plain_options(q) or old['source_json_sha256']!=q['source_json_sha256']:
        raise ValueError('External supplement changed original question or option order')
    source=proof['source'];path=ctx.verify(source['path'],source['sha256'])
    comparison=proof['comparison']
    if proof['basis']=='third_party_question_and_answer_match':
        page=parse_question_page(path.read_text(encoding='utf-8'))
        if (norm(page['body'])!=norm(q['body']) or
            [(o['ordinal'],norm(o['body'])) for o in page['options']]!=[(o['ordinal'],norm(o['body'])) for o in q['options']] or
            page['correct_ordinal']!=q['correct_ordinal'] or page['external_question_id']!=source['external_question_id']):
            raise ValueError('Cached external question/option order/answer mismatch')
        selected=next(o['body'] for o in page['options'] if o['ordinal']==page['correct_ordinal'])
        if norm(selected).rstrip('.') not in norm(page['answer_explanation']):
            raise ValueError('External answer explanation disagrees')
        if comparison!={'question_text':'matched','all_options_in_order':'matched','answer':'explicitly_declared_by_external_site'}:
            raise ValueError('Wrong external comparison scope')
    elif proof['basis']=='legislation_support_for_local_option':
        excerpt=ctx.load(source['path'],source['sha256'])
        if (excerpt['url']!=source['url'] or excerpt['paragraph']!=proof['support_excerpt'] or
            excerpt['contains_exam_question_and_numbered_options'] is not False or
            excerpt['official_answer_key_2025_verified'] is not False):
            raise ValueError('Legislation excerpt provenance or scope mismatch')
        if (comparison!={'question_text':'not_present_in_legislation','all_options_in_order':'not_present_in_legislation',
                         'answer':'explicit_semantic_review_of_legal_rule'} or proof.get('semantic_review_completed') is not True or
            not proof.get('semantic_review_note')):
            raise ValueError('Legal support requires explicit, accurately scoped semantic review')
    else:raise ValueError('Unsupported external confirmation basis')
    return proof


def build_external_bank(base_path,decisions_path,out):
    """Create a successor snapshot; never rewrite prior bank files or review events."""
    from bank_adapter import Context,prepare_files,source_fingerprint
    base_path=Path(base_path).resolve();decisions_path=Path(decisions_path).resolve();out=Path(out).resolve()
    if not out.is_relative_to(local_path('.')):raise ValueError('Output must remain outside Git in generated storage')
    base=json.loads(base_path.read_text(encoding='utf-8'));bank=copy.deepcopy(base)
    decisions=json.loads(decisions_path.read_text(encoding='utf-8'))
    records={q['source_key']:q for q in bank['records']}
    seen=set();updated=[];now=datetime.now(timezone.utc).isoformat()
    # Validate all decisions before creating any successor files.
    for d in decisions['records']:
        key=d['source_key'];q=records[key]
        if key in seen:raise ValueError('Duplicate external review decision')
        seen.add(key)
        if q['status']!='needs_review' or q['correct_ordinal'] is not None:raise ValueError('Never replace a known answer')
        if type(d['correct_ordinal']) is not int or d['correct_ordinal'] not in [o['ordinal'] for o in q['options']]:
            raise ValueError('Selected option is absent')
        source=d['source'];ctx=Context();source_path=ctx.verify(source['path'],source['sha256'])
        proof={'format':'degree-pdr-external-confirmation/1','source_key':key,'correct_ordinal':d['correct_ordinal'],
               'body':q['body'],'options':plain_options(q),'content_sha256':q['content_sha256'],
               'source_json_sha256':q['source_json_sha256'],'reviewed_at':now,'reviewer':decisions['reviewer'],
               'base_bank':{'path':base_path.relative_to(ROOT).as_posix(),'sha256':sha(base_path)},
               'source':source,'basis':d['basis'],'official_key_2025_verified':False}
        if d['basis']=='third_party_question_and_answer_match':
            page=parse_question_page(source_path.read_text(encoding='utf-8'))
            if norm(q['body'])!=norm(page['body']) or [(o['ordinal'],norm(o['body'])) for o in page['options']]!=[(o['ordinal'],norm(o['body'])) for o in q['options']] or page['correct_ordinal']!=d['correct_ordinal']:
                raise ValueError('External source disagrees with local record')
            proof['comparison']={'question_text':'matched','all_options_in_order':'matched','answer':'explicitly_declared_by_external_site'}
        elif d['basis']=='legislation_support_for_local_option':
            excerpt=json.loads(source_path.read_text(encoding='utf-8'))
            proof.update(support_excerpt=excerpt['paragraph'],semantic_review_completed=d['semantic_review_completed'],semantic_review_note=d['semantic_review_note'],
                         comparison={'question_text':'not_present_in_legislation','all_options_in_order':'not_present_in_legislation','answer':'explicit_semantic_review_of_legal_rule'})
        else:raise ValueError('Unsupported external basis')
        updated.append((q,proof))
    out.mkdir(parents=True,exist_ok=False)
    for q,proof in updated:
        proof_path=out/'evidence'/(q['source_key'].replace(':','-')+'.json');write_json(proof_path,proof)
        ref={'path':proof_path.relative_to(ROOT).as_posix(),'sha256':sha(proof_path)}
        q.update(status=EXTERNAL_STATUS,correct_ordinal=proof['correct_ordinal'],reviewed_at=now,
                 official_key_review_status='needs_review',official_key_correct_ordinal=None,
                 answer_evidence={'method':'external_source_confirmation','external_confirmation':ref,'official_key_2025_verified':False})
        for o in q['options']:o['is_correct']=o['ordinal']==q['correct_ordinal']
        verify_external_confirmation(q,ref,Context())
    before={q['source_key']:q for q in base['records']}
    for q in bank['records']:
        if q['source_key'] not in seen and q!=before[q['source_key']]:raise ValueError('Previously confirmed record changed')
        if source_fingerprint(q)!=source_fingerprint(before[q['source_key']]):raise ValueError('Question content changed')
    bank['format']='degree-pdr-bank/2';bank['parent_bank']={'path':base_path.relative_to(ROOT).as_posix(),'sha256':sha(base_path)}
    bank['supplemented_at']=now;bank['full_import_ready']=False
    bank['counts']={state:sum(q['status']==state for q in bank['records']) for state in ['confirmed',EXTERNAL_STATUS,'needs_review']}
    write_json(out/'bank.json',bank)
    for name,state in [('confirmed.json','confirmed'),('external-confirmed.json',EXTERNAL_STATUS),('needs-review.json','needs_review')]:
        write_json(out/name,{'records':[q for q in bank['records'] if q['status']==state]})
    write_json(out/'official-key-needs-review.json',{'records':[q for q in bank['records'] if q['status']!= 'confirmed'],
        'scope':'Only reading the 2025 official answer key can close this queue; external confirmations remain separately classified.'})
    prepared,report=prepare_files(out/'bank.json',out/'validation')
    if report['global_errors'] or report['records_with_structural_errors']:raise ValueError('Successor bank failed validation; inspect local report')
    write_json(out/'checksums.json',{p.relative_to(out).as_posix():sha(p) for p in sorted(out.rglob('*.json'))})
    return bank,report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base',default='official-reconciliation/final/bank.json');p.add_argument('--decisions',required=True);p.add_argument('--out',required=True)
    a=p.parse_args();bank,report=build_external_bank(local_path(a.base),local_path(a.decisions),local_path(a.out))
    print(json.dumps({'counts':bank['counts'],'total':len(bank['records']),'fully_ready':report['fully_ready']},indent=2))
