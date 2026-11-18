"""Export audit annotations only; no question text, options or saved bank keys are published as authority."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from backend.app.question_review import content_fingerprint


def export(source):
    data=json.loads(source.read_text(encoding='utf8'));cases={}
    for case in data['cases']:
        images=[{'ordinal':i+1,'sha256':image['sha256']} for i,image in enumerate(case['images'])]
        cases[case['source_key']]={'content_sha256':content_fingerprint(case['text'],case['options'],images),
            'expected_saved_ordinal':case['saved_key_now'],'status':case['status'],'proposed_ordinal':case['proposed_key'],
            'reason':case['reason_uk'],'reviewed_at':'2026-11-16','independent_expert_confirmation':False,
            'sources':[s for s in case.get('additional_sources',[]) if s['url_or_path'].startswith('https://')]}
    decision=ROOT/'database/generated/user-key-decisions/20261116/database-correction.json'
    if decision.exists():
        approved=json.loads(decision.read_text(encoding='utf8'))
        from resolve_user_key_decisions import NOTE53,NOTE56
        from answer_key_corrections import require_corrected_key
        for key in ('53:37','56:17'):require_corrected_key(approved['payloads'][key])
        assert approved['proof']['user_personally_verified'] and approved['proof']['correct_ordinal']==1
        q=approved['questions']['56:17'];cases['56:17'].update(expected_saved_ordinal=1,proposed_ordinal=1,
            status='corrected_key_error',reason=NOTE56,content_sha256=content_fingerprint(q['body'],q['options'],[]))
        q=approved['questions']['53:37'];cases['53:37']={'expected_saved_ordinal':3,'proposed_ordinal':None,
            'status':'open_official_pdf_discrepancy','reason':NOTE53,'official_ordinal':2,'official_key_verified':False,
            'reviewed_at':'2026-11-16','independent_expert_confirmation':False,'sources':[],
            'content_sha256':content_fingerprint(q['body'],q['options'],[])}
    return {'format':'degree-pdr-answer-key-review/1',
        'origin':'full-semantic-findings 2026-11-16; proposals only; PostgreSQL remains authoritative','cases':cases}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--write',action='store_true');args=parser.parse_args()
    source=ROOT/'database/generated/answer-key-audit/20261116/full-semantic-findings.json'
    target=ROOT/'backend/app/data/answer-key-review.json';data=export(source)
    if args.write:target.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    else:assert json.loads(target.read_text(encoding='utf8'))==data,'Export is stale; review the source audit before regenerating'
    print('Audit annotations:',len(data['cases']),'(proposals only; no DB writes)')
