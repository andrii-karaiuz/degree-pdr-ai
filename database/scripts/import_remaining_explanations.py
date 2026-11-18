"""Import owner approvals from the 94-card offline queue.

Usage: .venv/Scripts/python database/scripts/import_remaining_explanations.py EXPORT.json
       ... EXPORT.json --apply
No --apply means validation only, with no database writes. A valid signature is
an integrity check, not evidence of expert qualification. Changed learner prose
requires a new content review; editorial approval itself is never disabled.
"""
import argparse, json, shutil, subprocess, sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from psycopg import sql
from psycopg.types.json import Jsonb

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres, OWNER, clean_environment
from review_publication import canonical, sha, write, fingerprints, FIELDS
from backend.app.explanations import question_snapshot, text_sha, external_publication_sha, ExplanationStore

UI=ROOT/'database/review-ui'
OUT=ROOT/'database/generated/review-finalization/20261117'
DATA=UI/'manual-review-remaining.json'
CONTENT=UI/'remaining-content-review.json'

def load_export(path):
    node=ROOT/'database/generated/frontend-tools/node-v24.22.3-win-x64/node.exe'
    code="""const fs=require('fs'),M=require('./database/review-ui/model.js');
    const data=JSON.parse(fs.readFileSync(process.argv[1],'utf8'));
    const envelope=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
    M.importEnvelope(data,envelope);process.stdout.write(JSON.stringify(envelope));"""
    checked=subprocess.run([str(node),'-e',code,str(DATA),str(path)],cwd=ROOT,
        capture_output=True,text=True,encoding='utf8',check=True)
    return json.loads(checked.stdout)

def plan(c,path):
    data=json.loads(DATA.read_text(encoding='utf8'))
    manifest=json.loads(CONTENT.read_text(encoding='utf8'))
    raw=load_export(path);decisions={d['question_id']:d for d in raw['payload']['decisions']}
    authorization_path=path.with_suffix('.authorization.json')
    authorization=None
    if authorization_path.exists():
        authorization=json.loads(authorization_path.read_text(encoding='utf8'))
        assert authorization['format']=='pdr-explicit-owner-approval/1'
        assert authorization['decision_file_sha256']==sha(path)
        assert authorization['dataset_sha256']==sha(DATA)
        assert authorization['content_manifest_sha256']==sha(CONTENT)
        assert authorization['origin']=='explicit_owner_instruction'
        approved={d['question_id']:text_sha(d['final_explanation']) for d in decisions.values() if d['status']=='approved'}
        assert authorization['approved_texts']=={str(k):v for k,v in approved.items()}
    content={r['question_id']:r for r in manifest['items']}
    assert len(decisions)==len(content)==len(data['questions'])==94
    revision=c.execute('SELECT id,source_sha256 FROM regulation_revision WHERE is_current').fetchone()
    now=datetime.now(timezone.utc).isoformat();records=[];held=[]
    blocked={b['question_id'] for b in raw['payload'].get('publication_blocks',[])}
    for q in data['questions']:
        d=decisions[q['id']]
        if d['status']!='approved':continue
        check=content[q['id']];text=d['final_explanation'];reasons=[]
        snapshot=question_snapshot(c,q['id'])
        if snapshot['sha256']!=q['question_sha256'] or d['question_sha256']!=snapshot['sha256']:
            reasons.append('question_changed')
        if check['question_sha256']!=snapshot['sha256']:reasons.append('content_review_snapshot_changed')
        if check['status']!='ready' or text_sha(text)!=check['text_sha256']:
            reasons.append('changed_text_requires_content_review')
        if check['source_bundle_sha256']!=text_sha(canonical(q['sources'])):reasons.append('sources_changed')
        if q['id'] in blocked:reasons.append('export_contains_publication_block')
        if not d['updated_at']:reasons.append('approval_timestamp_missing')
        if reasons:
            held.append({'question_id':q['id'],'source_key':q['source_key'],'reasons':reasons});continue
        old=c.execute('SELECT * FROM question_explanation WHERE question_id=%s',(q['id'],)).fetchone() or {}
        source=next((s for s in reversed(q['sources']) if s.get('source_url','').startswith('https://')),None)
        assert source,q['source_key']+' has no source'
        r={'question_id':q['id'],'question_sha256':snapshot['sha256'],
           'explanation_type':old.get('explanation_type','pdr_rule'),
           'content_group':old.get('content_group') or 'owner-reviewed-'+q['topic']['code'],
           'explanation_text':text,'source_title':source.get('source_title') or source.get('label'),
           'source_url':source['source_url'],
           'source_section':'Правило, умови застосування та наявні відмінності від формулювання тесту пояснені в погодженому тексті.',
           'source_date':None,'source_checked_at':now,'review_status':'editor_approved',
           'review_notes':'Особисте редакторське погодження з JSON. Зміст перевірено за джерелами; незалежної експертної кваліфікації не заявлено. Ключі не змінено.',
           'expert_required':old.get('expert_required',False),'expert_reviewed_by':old.get('expert_reviewed_by'),
           'reviewed_by':'owner:remaining-export','reviewed_at':now}
        r['evidence']={'method':'owner_authorized_editorial_approval','approval_kind':'manual_export',
            'publication_blocked':False,'independent_expert_review':False,'has_images':bool(snapshot['images']),
            'decision_file_sha256':sha(path),'decision_sha256':text_sha(canonical(d)),
            'source_bundle_sha256':check['source_bundle_sha256'],'explanation_sha256':text_sha(text),
            'public_sha256':external_publication_sha(r),'revision_id':revision['id'],'revision_sha256':revision['source_sha256'],
            'content_review_manifest_sha256':sha(CONTENT),'content_review':check,
            'key_assessment':q['editorial_status'],'legacy_warning':q.get('publication_conflict_text','')}
        if authorization:
            r['evidence'].update(approval_origin=authorization['origin'],authorization_sha256=sha(authorization_path))
            r['review_notes']='Редакторське погодження за прямим дорученням власника в розмові; точні тексти зафіксовані у JSON. Це не натискання кнопок офлайн-сторінки й не незалежна експертна атестація. Ключі не змінено.'
            r['reviewed_by']='owner:explicit-instruction'
        r['source_key']=q['source_key'];r['expected_previous_row']=old or None;records.append(r)
    return {'format':'pdr-remaining-publication/1','decision_file_sha256':sha(path),
        'dataset_sha256':sha(DATA),'content_manifest_sha256':sha(CONTENT),
        'approved':sum(d['status']=='approved' for d in decisions.values()),'ready':len(records),
        'held':held,'not_approved':94-sum(d['status']=='approved' for d in decisions.values()),'records':records}

def normalized(row):return json.loads(json.dumps(row,default=str))

def apply(c,bundle,path):
    """Caller owns the transaction. This function never commits."""
    assert bundle['dataset_sha256']==sha(DATA) and bundle['content_manifest_sha256']==sha(CONTENT)
    assert bundle['decision_file_sha256']==sha(path)
    # Revalidate raw approval, content and current source snapshots at write time.
    fresh=plan(c,path)
    expected={r['question_id']:r for r in fresh['records']}
    assert set(expected)=={r['question_id'] for r in bundle['records']}
    assert len(expected)==len(bundle['records'])
    protected=json.loads((OUT/'published-374-before.json').read_text(encoding='utf8'))
    if isinstance(protected,dict):protected=protected.get('records',protected.get('rows'))
    assert isinstance(protected,list) and len(protected)==374
    protected_ids={r['question_id'] for r in protected}
    assert not protected_ids & set(expected),'Never modify the previously published 374'
    c.execute('SELECT pg_advisory_xact_lock(173742119)')
    before_protected=c.execute('SELECT * FROM question_explanation WHERE question_id=ANY(%s) ORDER BY question_id',(list(protected_ids),)).fetchall()
    counts=Counter();journal=[]
    for r in bundle['records']:
        new=expected[r['question_id']]
        assert r['explanation_text']==new['explanation_text']
        for field in ('question_sha256','evidence'):assert r[field]==new[field]
        old=c.execute('SELECT * FROM question_explanation WHERE question_id=%s FOR UPDATE',(r['question_id'],)).fetchone()
        # Idempotency uses the exact final learner text plus its source proof.
        if old and old.get('review_status')=='editor_approved' and all(old.get(k)==r.get(k) for k in ('question_sha256','explanation_text','evidence')):
            counts['unchanged']+=1;continue
        assert normalized(old)==normalized(r['expected_previous_row']),'Concurrent content change; replan instead of overwriting'
        journal.append({'question_id':r['question_id'],'before':old})
        values={k:r[k] for k in FIELDS};values['evidence']=Jsonb(values['evidence'])
        c.execute(sql.SQL('INSERT INTO question_explanation ({}) VALUES ({}) ON CONFLICT(question_id) DO UPDATE SET {},updated_at=clock_timestamp()').format(
            sql.SQL(',').join(map(sql.Identifier,FIELDS)),sql.SQL(',').join(sql.Placeholder() for _ in FIELDS),
            sql.SQL(',').join(sql.SQL('{}=excluded.{}').format(sql.Identifier(k),sql.Identifier(k)) for k in FIELDS if k!='question_id')),tuple(values.values()))
        counts['published']+=1
    after=c.execute('SELECT * FROM question_explanation WHERE question_id=ANY(%s) ORDER BY question_id',(list(protected_ids),)).fetchall()
    assert normalized(before_protected)==normalized(after),'Published 374 changed'
    return {'counts':dict(counts),'journal':journal,'protected_374_unchanged':True}

def backup(path,folder):
    folder.mkdir(parents=True,exist_ok=False);shutil.copy2(path,folder/'owner-decisions.json')
    authorization=path.with_suffix('.authorization.json')
    if authorization.exists():shutil.copy2(authorization,folder/'owner-authorization.json')
    db=ProjectPostgres();args=db.connection_args();binary=Path(db.settings()['bin'])
    env=clean_environment();env['PGPASSFILE']=str(db.root/'owner.pgpass')
    dump=folder/'database.dump'
    subprocess.run([str(binary/'pg_dump.exe'),'-h','127.0.0.1','-p','55432','-U',OWNER,
        '-d',args['dbname'],'--no-password','--format=custom','--no-owner','--no-acl','--file='+str(dump)],
        env=env,check=True,capture_output=True,timeout=180)
    listing=subprocess.run([str(binary/'pg_restore.exe'),'--list',str(dump)],env=env,check=True,capture_output=True,timeout=30)
    (folder/'archive-list.txt').write_bytes(listing.stdout)
    write(folder/'manifest.json',{'dump_sha256':sha(dump),'decision_file_sha256':sha(path),'bytes':dump.stat().st_size})

def audit(c):
    # Exercise the actual read/manifest checks without creating a profile or run.
    # Authorization is tested separately against a disposable API, never here.
    store=object.__new__(ExplanationStore);store.authorize=lambda *args:None
    rows=[]
    for q in c.execute('SELECT id,source_key FROM practice_question ORDER BY id').fetchall():
        payload=store._read(c,None,None,q['id'])
        prose=payload['status']=='ready' and bool(payload.get('external',{}).get('explanation_text') or
            any(r.get('application_text') for r in payload.get('rules',[])))
        ready=payload['status']=='ready' and bool(prose or any(r.get('body') for r in payload.get('rules',[])))
        rows.append({**q,'ready':ready,'has_learner_prose':prose,'kind':'external' if payload.get('external') else 'normative','status':payload['status']})
    ready=sum(r['ready'] for r in rows)
    return {'total':len(rows),'published':ready,'with_learner_prose':sum(r['has_learner_prose'] for r in rows),
        'normative_citation_only':sum(r['ready'] and not r['has_learner_prose'] for r in rows),
        'not_ready':len(rows)-ready,'rows':rows}

def main():
    p=argparse.ArgumentParser();p.add_argument('export',type=Path,nargs='?');p.add_argument('--apply',action='store_true');p.add_argument('--audit',action='store_true');a=p.parse_args()
    if a.audit:
        with ProjectPostgres().connect() as c:
            with c.transaction():
                c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY');report=audit(c)
        write(OUT/'coverage.json',report);print(json.dumps({k:v for k,v in report.items() if k!='rows'}));return
    if not a.export:p.error('Specify the approved JSON export, or --audit')
    path=a.export.resolve();assert path.is_file()
    with ProjectPostgres().connect() as c:bundle=plan(c,path)
    summary={k:v for k,v in bundle.items() if k!='records'}
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    write(OUT/'imports'/f'{stamp}-validation.json',bundle)
    if a.apply and bundle['records']:
        folder=OUT/'imports'/stamp;backup(path,folder)
        with ProjectPostgres().connect() as c:
            before=fingerprints(c);c.execute('SET default_transaction_read_only=off')
            with c.transaction():result=apply(c,bundle,path)
            after=fingerprints(c)
        changed=[t for t in before if before[t]!=after[t]]
        write(folder/'result.json',{**result,'changed_tables':changed,'before':before,'after':after})
        summary['applied']=result['counts'];summary['backup']=str(folder)
        if any(t!='question_explanation' for t in changed):summary['concurrent_activity_detected']=changed
    else:summary['applied']=False
    print(json.dumps(summary,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
