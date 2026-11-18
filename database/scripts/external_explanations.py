"""Explicitly reviewed external explanations, with immutable source/question proofs.

This is an editorial CLI, not a public publication endpoint. Prepared batches and
source snapshots must remain in ignored database/generated/. No retrieval result
is promoted automatically. Existing PDR mappings and user data are never edited.
"""
import argparse, hashlib, json, sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from backend.app.explanations import question_snapshot,text_sha,external_publication_sha
from local_postgres import ProjectPostgres
from psycopg.types.json import Jsonb

TYPES={'medical','technical','driving_safety','legal','other'}
STATUSES={'verified','candidate','source_conflict','no_source'}

def local_file(value):
    path=(ROOT/value).resolve()
    if not path.is_relative_to(ROOT/'database/generated'):raise ValueError('Editorial evidence must stay outside Git')
    return path

def safe_source_url(value):
    u=urlsplit(value or '')
    if u.scheme!='https' or not u.hostname or u.username or u.password:raise ValueError('Expected a public HTTPS source')
    if u.hostname in ('localhost','127.0.0.1','::1') or any(x.isspace() for x in value):raise ValueError('Invalid source URL')
    return value

def validate_record(c,row,allow_verified=False):
    q=question_snapshot(c,row['question_id'])
    if row.get('source_key',q['source_key'])!=q['source_key']:raise ValueError('Source identifier does not match question ID')
    if row['question_sha256']!=q['sha256']:raise ValueError('Question/options/key/images changed: '+q['source_key'])
    decision=c.execute('''SELECT a.status FROM question_rule_review a JOIN regulation_revision r ON r.id=a.revision_id
        WHERE a.question_id=%s AND r.is_current''',(q['id'],)).fetchone()
    if not decision or decision['status']!='no_direct_rule':raise ValueError('Only the requested no_direct_rule cohort is editable')
    if row['explanation_type'] not in TYPES or row['review_status'] not in STATUSES:raise ValueError('Unknown type/status')
    if len(row['review_notes'].strip())<=20 or not row['content_group'].strip():raise ValueError('Missing content review')
    evidence=row['evidence']
    if evidence.get('explanation_sha256')!=text_sha(row['explanation_text']):raise ValueError('Explanation manifest mismatch')
    if evidence.get('public_sha256')!=external_publication_sha(row):raise ValueError('Public source manifest mismatch')
    if q['images'] and evidence.get('images_reviewed') is not True and row['review_status']=='verified':raise ValueError('Images require actual review')
    if row['source_url']:safe_source_url(row['source_url'])
    if row['review_status']=='verified':
        if not allow_verified or evidence.get('method')!='content_review':raise ValueError('Explicit reviewed publication required')
        if evidence.get('question_and_all_options_read') is not True:raise ValueError('Full question and option review required')
        if row['explanation_type']=='medical' and (not row.get('expert_required') or not row.get('expert_reviewed_by')):raise ValueError('Medical expert review required')
        if row.get('expert_required') and not row.get('expert_reviewed_by'):raise ValueError('Specialist review required')
        if len(row['explanation_text'].strip())<=30 or not row['source_section'] or not row['source_title']:raise ValueError('Missing direct support')
        source=local_file(evidence['source_local_path'])
        if hashlib.sha256(source.read_bytes()).hexdigest()!=evidence['source_sha256']:raise ValueError('Source snapshot changed')
        if not evidence.get('support_location') or not evidence.get('support_rationale') or evidence.get('key_matches') is not True:raise ValueError('Direct key support is required')
    return q

def publish(c,bundle,allow_verified=False):
    rows=bundle['records']
    if bundle.get('format')!='pdr-external-explanations/1' or len({r['question_id'] for r in rows})!=len(rows):raise ValueError('Invalid/duplicate batch')
    for r in rows:validate_record(c,r,allow_verified)
    counts=Counter()
    fields=['question_id','explanation_type','content_group','explanation_text','source_title','source_url','source_section','source_date',
            'source_checked_at','review_status','review_notes','question_sha256','evidence','expert_required','expert_reviewed_by','reviewed_by','reviewed_at']
    for row in rows:
        c.execute('SELECT pg_advisory_xact_lock(%s)',(row['question_id'],))
        old=c.execute('SELECT * FROM question_explanation WHERE question_id=%s FOR UPDATE',(row['question_id'],)).fetchone()
        values={k:row.get(k) for k in fields}
        def normalized(r):
            result=json.loads(json.dumps(r,default=str,sort_keys=True))
            for k in ('source_checked_at','reviewed_at'):
                if result.get(k):result[k]=datetime.fromisoformat(result[k].replace('Z','+00:00')).astimezone(timezone.utc).isoformat()
            return result
        if old:
            if normalized({k:old[k] for k in fields})!=normalized(values):raise ValueError('Existing explanation differs; use a documented correction')
            counts['unchanged']+=1;continue
        values['evidence']=Jsonb(values['evidence'])
        c.execute('INSERT INTO question_explanation('+','.join(fields)+') VALUES('+','.join(['%s']*len(fields))+')',tuple(values.values()))
        counts[row['review_status']]+=1
    return dict(counts)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',required=True);p.add_argument('--apply',action='store_true');p.add_argument('--publish-reviewed',action='store_true');a=p.parse_args()
    bundle=json.loads(local_file(a.input).read_text(encoding='utf8'))
    with ProjectPostgres().connect() as c:
        c.execute('SET default_transaction_read_only=off')
        with c.transaction(force_rollback=not a.apply):result=publish(c,bundle,a.publish_reviewed)
    print(json.dumps({'applied':a.apply,'counts':result}))
if __name__=='__main__':main()
