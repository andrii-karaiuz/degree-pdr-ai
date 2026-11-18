"""Owner-approved explanation import. Full backups precede any production mutation."""
import argparse,hashlib,json,os,shutil,subprocess,sys
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
from psycopg import sql
from psycopg.types.json import Jsonb

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from local_postgres import ProjectPostgres,clean_environment,OWNER
from backend.app.explanations import question_snapshot,text_sha,external_publication_sha,EXTERNAL_PUBLIC_FIELDS

EXPORT=ROOT/'database/review-ui/pdr-review-decisions-2026-11-17T14-27-46-807Z.json'
OUT=ROOT/'database/generated/review-publication/20261117'

def canonical(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),default=str)
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp');tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str)+'\n',encoding='utf8');tmp.replace(path)

def fingerprints(c):
    with c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        return {r['tablename']:c.execute(sql.SQL("SELECT count(*) AS count,md5(coalesce(string_agg(to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text),'')) AS digest FROM public.{} t").format(sql.Identifier(r['tablename']))).fetchone()
            for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").fetchall()}

def validate_export():
    node=ROOT/'database/generated/frontend-tools/node-v24.22.3-win-x64/node.exe'
    code="const fs=require('fs'),M=require('./database/review-ui/model.js');const d=JSON.parse(fs.readFileSync('./database/review-ui/data.json','utf8')),e=JSON.parse(fs.readFileSync(process.argv[1],'utf8'));const s=M.importEnvelope(d,e);process.stdout.write(JSON.stringify(s));"
    result=subprocess.run([str(node),'-e',code,str(EXPORT)],cwd=ROOT,capture_output=True,text=True,encoding='utf8',check=True)
    return json.loads(result.stdout)

def backup():
    OUT.mkdir(parents=True,exist_ok=True)
    manifest=OUT/'backup/manifest.json'
    if manifest.exists():
        saved=json.loads(manifest.read_text(encoding='utf8'))
        assert saved['decision_file_sha256']==sha(EXPORT),'Export changed since backup'
        assert sha(OUT/saved['dump_file'])==saved['dump_sha256'],'Backup corrupted'
        print('Existing verified backup retained',flush=True);return saved
    source=OUT/'backup/decisions.json';source.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(EXPORT,source)
    for name in ('index.html','data.json','model.js','app.js'):
        shutil.copy2(ROOT/'database/review-ui'/name,source.parent/name)
    state=validate_export();write(OUT/'validated-decisions.json',state)
    db=ProjectPostgres();settings=db.settings();args=db.connection_args()
    with db.connect() as c:
        before=fingerprints(c);write(OUT/'backup/table-fingerprints.json',before)
        with c.transaction():
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            revision=c.execute('SELECT * FROM regulation_revision WHERE is_current').fetchone()
            rows=[]
            for d in state['decisions'].values():
                q=question_snapshot(c,d['question_id'])
                assert q['sha256']==d['question_sha256'],q['source_key']+' question snapshot changed'
                rows.append({'question':q,'review':c.execute('SELECT * FROM question_rule_review WHERE question_id=%s AND revision_id=%s',(q['id'],revision['id'])).fetchone(),
                    'external':c.execute('SELECT * FROM question_explanation WHERE question_id=%s',(q['id'],)).fetchone()})
            write(OUT/'backup/explanation-state.json',{'revision':revision,'records':rows})
    env=clean_environment();env['PGPASSFILE']=str(db.root/'owner.pgpass')
    dump=OUT/'backup/database.dump'
    command=[str(Path(settings['bin'])/'pg_dump.exe'),'-h','127.0.0.1','-p','55432','-U',OWNER,'-d',args['dbname'],
        '--no-password','--format=custom','--no-owner','--no-acl','--file='+str(dump)]
    subprocess.run(command,env=env,capture_output=True,check=True,timeout=180)
    listed=subprocess.run([str(Path(settings['bin'])/'pg_restore.exe'),'--list',str(dump)],env=env,capture_output=True,check=True,timeout=30)
    (OUT/'backup/archive-list.txt').write_bytes(listed.stdout)
    assert dump.stat().st_size>10000
    saved={'created_at':datetime.now(timezone.utc).isoformat(),'database':args['dbname'],'dump_file':'backup/database.dump','dump_sha256':sha(dump),
        'decision_file_sha256':sha(EXPORT),'decision_backup_sha256':sha(source),'dump_bytes':dump.stat().st_size,
        'archive_list_verified':True,'decisions':dict(Counter(d['status'] for d in state['decisions'].values()))}
    write(manifest,saved)
    print(json.dumps(saved,ensure_ascii=False),flush=True)
    return saved

def plan():
    backup()
    dataset=json.loads((ROOT/'database/review-ui/data.json').read_text(encoding='utf8'))
    state=validate_export();raw=json.loads(EXPORT.read_text(encoding='utf8'))
    original={r['question_id']:r for r in raw['payload']['decisions']}
    records=[];manual=[];now=datetime.now(timezone.utc).isoformat()
    saved=json.loads((OUT/'backup/explanation-state.json').read_text(encoding='utf8'))
    byid={r['question']['id']:r for r in saved['records']};revision=saved['revision']
    supplied_blocks={b['question_id'] for b in raw['payload']['publication_blocks']}
    for q in dataset['questions']:
        decision=state['decisions'][str(q['id'])]
        blocked=q['approval_blocked'] or q['id'] in supplied_blocks
        approved=decision['status']=='approved'
        if approved and blocked:raise ValueError('Approved decision retains a publication block: '+q['source_key'])
        automatic=(decision['status']=='unreviewed' and not q['images'] and not blocked and q['editorial_status']=='ready' and q['proposal']['complete'])
        if not approved and not automatic:manual.append(q['id']);continue
        text=original[q['id']]['final_explanation']
        assert text==decision['final_explanation'],'Never silently replace exported final text'
        assert len(text.strip())>100 and len(text.split('\n\n'))>=2,q['source_key']+' lacks substantive learner text'
        sources=[s for s in q['sources'] if s.get('source_url','').startswith('https://')]
        assert sources,q['source_key']+' has no cited source'
        source=sources[-1]
        old=byid[q['id']]['external'] or {}
        record={'question_id':q['id'],'source_key':q['source_key'],'question_sha256':q['question_sha256'],
            'explanation_type':old.get('explanation_type','pdr_rule'),'content_group':old.get('content_group') or 'owner-reviewed-'+q['topic']['code'],
            'explanation_text':text,'source_title':source.get('source_title') or source['label'],'source_url':source['source_url'],
            'source_section':source.get('source_section') or ('Джерело, наведене для запитання '+q['source_key']+'; норми та умови зазначені у погодженому поясненні'),
            'source_date':None,'source_checked_at':now,'review_status':'editor_approved',
            'review_notes':'Редакторське погодження власника проєкту з JSON; без заяви про незалежну експертну або медичну кваліфікацію. '+('Особисте погодження.' if approved else 'Автоматичне погодження без зображення за прямим дорученням власника.'),
            'expert_required':old.get('expert_required',False),'expert_reviewed_by':old.get('expert_reviewed_by'),
            'reviewed_by':'owner:export' if approved else 'codex:owner-authorized-no-image','reviewed_at':now}
        proof={'method':'owner_authorized_editorial_approval','approval_kind':'manual_export' if approved else 'authorized_automatic_no_image',
            'independent_expert_review':False,'publication_blocked':False,'has_images':bool(q['images']),
            'decision_file_sha256':sha(EXPORT),'decision_sha256':text_sha(canonical(original[q['id']])),
            'source_bundle_sha256':text_sha(canonical(q['sources'])),'explanation_sha256':text_sha(text),
            'public_sha256':external_publication_sha(record),'revision_id':revision['id'],'revision_sha256':revision['source_sha256']}
        record['evidence']=proof;records.append(record)
    result={'format':'pdr-owner-editorial-publication/1','decision_file_sha256':sha(EXPORT),'dataset_sha256':sha(ROOT/'database/review-ui/data.json'),
        'records':records,'manual_queue_ids':manual,'counts':dict(Counter(r['evidence']['approval_kind'] for r in records))}
    target=OUT/'publication-plan.json'
    if target.exists():
        previous=json.loads(target.read_text(encoding='utf8'))
        assert previous['decision_file_sha256']==result['decision_file_sha256'] and previous['dataset_sha256']==result['dataset_sha256']
        return previous
    write(target,result);print(json.dumps({'publication':result['counts'],'manual_queue':len(manual)},ensure_ascii=False));return result

FIELDS=('question_id','explanation_type','content_group','explanation_text','source_title','source_url','source_section','source_date','source_checked_at',
    'review_status','review_notes','question_sha256','evidence','expert_required','expert_reviewed_by','reviewed_by','reviewed_at')

def apply_records(c,bundle):
    assert bundle['decision_file_sha256']==sha(EXPORT),'Decision file changed'
    assert bundle['dataset_sha256']==sha(ROOT/'database/review-ui/data.json'),'Review dataset changed'
    assert len({r['question_id'] for r in bundle['records']})==len(bundle['records'])
    raw=json.loads(EXPORT.read_text(encoding='utf8'))['payload']
    exported={d['question_id']:d for d in raw['decisions']}
    blocked={b['question_id'] for b in raw['publication_blocks']}
    reviewed={q['id']:q for q in json.loads((ROOT/'database/review-ui/data.json').read_text(encoding='utf8'))['questions']}
    prior={r['question']['id']:r['external'] for r in json.loads((OUT/'backup/explanation-state.json').read_text(encoding='utf8'))['records']}
    counts=Counter();before=[]
    c.execute('SELECT pg_advisory_xact_lock(173742119)')
    revision=c.execute('SELECT * FROM regulation_revision WHERE is_current').fetchone()
    for r in bundle['records']:
        q=question_snapshot(c,r['question_id']);proof=r['evidence']
        decision=exported[q['id']];editorial=reviewed[q['id']]
        assert q['id'] not in blocked and not editorial['approval_blocked'],'Blocked question cannot be published'
        assert r['explanation_text']==decision['final_explanation'],'Must use exact exported final_explanation'
        assert proof['decision_sha256']==text_sha(canonical(decision))
        if proof['approval_kind']=='manual_export':assert decision['status']=='approved'
        else:
            assert proof['approval_kind']=='authorized_automatic_no_image'
            assert decision['status']=='unreviewed' and editorial['editorial_status']=='ready' and editorial['proposal']['complete']
        assert q['sha256']==r['question_sha256'] and q['source_key']==r['source_key'],'Changed question snapshot'
        assert proof['revision_id']==revision['id'] and proof['revision_sha256']==revision['source_sha256'],'Changed normative revision'
        assert proof['explanation_sha256']==text_sha(r['explanation_text']) and proof['public_sha256']==external_publication_sha(r)
        assert not proof['publication_blocked']
        assert proof['approval_kind']!='authorized_automatic_no_image' or not q['images']
        old=c.execute('SELECT * FROM question_explanation WHERE question_id=%s FOR UPDATE',(q['id'],)).fetchone()
        if old and old['review_status']=='editor_approved' and all(old.get(k)==r.get(k) for k in (*EXTERNAL_PUBLIC_FIELDS,'question_sha256','evidence')):
            counts['unchanged']+=1;continue
        assert json.loads(json.dumps(old,default=str))==prior[q['id']],'Explanation changed since backup; preserve concurrent editorial work'
        before.append({'question_id':q['id'],'before':old})
        values={k:r[k] for k in FIELDS};values['evidence']=Jsonb(values['evidence'])
        c.execute(sql.SQL('INSERT INTO question_explanation ({}) VALUES ({}) ON CONFLICT(question_id) DO UPDATE SET {},updated_at=clock_timestamp()').format(
            sql.SQL(',').join(map(sql.Identifier,FIELDS)),sql.SQL(',').join(sql.Placeholder() for _ in FIELDS),
            sql.SQL(',').join(sql.SQL('{}=excluded.{}').format(sql.Identifier(k),sql.Identifier(k)) for k in FIELDS if k!='question_id')),tuple(values.values()))
        counts[proof['approval_kind']]+=1
    return {'counts':dict(counts),'replaced_rows':before}

def ensure_migration(c):
    path=ROOT/'database/migrations/033_editor_approved_explanations.sql';digest=sha(path)
    old=c.execute('SELECT sha256 FROM bank_schema_migration WHERE name=%s',(path.name,)).fetchone()
    present=c.execute("SELECT 1 FROM pg_constraint WHERE conrelid='question_explanation'::regclass AND conname='editor_publication_evidence'").fetchone()
    if old:
        assert old['sha256']==digest and present,'Unexpected editorial migration state'
        return
    if not present:
        migration=path.read_text(encoding='utf8').strip()
        assert migration.startswith('BEGIN;') and migration.endswith('COMMIT;')
        c.execute(migration[len('BEGIN;'):-len('COMMIT;')])
    c.execute('INSERT INTO bank_schema_migration(name,sha256) VALUES(%s,%s)',(path.name,digest))

def rehearse_production():
    bundle=plan()
    with ProjectPostgres().connect() as c:
        c.execute('SET default_transaction_read_only=off')
        with c.transaction(force_rollback=True):
            ensure_migration(c);result=apply_records(c,bundle)
        after=c.execute("SELECT count(*) AS n FROM question_explanation WHERE review_status='editor_approved'").fetchone()['n']
    report={'passed':True,'rolled_back':True,'counts':result['counts'],'remaining_editor_approved':after,'plan_sha256':sha(OUT/'publication-plan.json')}
    write(OUT/'production-dry-run.json',report);print(json.dumps(report))

def publish_production():
    bundle=plan()
    # Only this explicit command can change production, after the full backup,
    # isolated publication/browser tests and a successful production dry-run.
    for name in ('isolated-publication.json','browser-app/report.json','browser-manual/report.json','production-dry-run.json'):
        evidence=OUT/name
        assert evidence.is_file(),'Missing validation: '+name
        if name.endswith('report.json') or name=='production-dry-run.json':assert json.loads(evidence.read_text(encoding='utf8'))['passed']
    with ProjectPostgres().connect() as c:
        before=fingerprints(c);write(OUT/'production-before.json',before)
        c.execute('SET default_transaction_read_only=off')
        with c.transaction():
            ensure_migration(c)
            result=apply_records(c,bundle)
        after=fingerprints(c);write(OUT/'production-after.json',after)
        changed=[t for t in before if before[t]!=after[t]]
        actual=c.execute("SELECT question_id,explanation_text FROM question_explanation WHERE review_status='editor_approved'").fetchall()
        expect={r['question_id']:r['explanation_text'] for r in bundle['records']}
        assert all(expect[r['question_id']]==r['explanation_text'] for r in actual if r['question_id'] in expect)
        assert set(expect).issubset({r['question_id'] for r in actual})
    write(OUT/'production-publication.json',{'counts':result['counts'],'published':len(expect),'changed_tables':changed,
        'protected_tables_unchanged':all(t in ('question_explanation','bank_schema_migration') for t in changed),'exact_final_texts':True,
        'decision_file_sha256':sha(EXPORT),'journal':result['replaced_rows']})
    print(json.dumps({'published':len(expect),'counts':result['counts'],'changed_tables':changed},ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['backup','plan','apply','rehearse-production','publish-production']);p.add_argument('--commit',action='store_true');a=p.parse_args()
    if a.command=='backup':backup()
    elif a.command=='plan':plan()
    elif a.command=='publish-production':publish_production()
    elif a.command=='rehearse-production':rehearse_production()
    elif a.command=='apply':
        bundle=plan()
        with ProjectPostgres().connect() as c:
            c.execute('SET default_transaction_read_only=off')
            with c.transaction(force_rollback=not a.commit):result=apply_records(c,bundle)
        write(OUT/('publication-result.json' if a.commit else 'publication-dry-run.json'),result)
        print(json.dumps({'applied':a.commit,'counts':result['counts']},ensure_ascii=False))
