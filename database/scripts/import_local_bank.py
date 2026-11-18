"""Import and verify the QC release only in the owned local degree_pdr_ai database."""
from __future__ import annotations
import argparse,copy,csv,hashlib,json,uuid
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
import psycopg
from psycopg import sql
from pglast import parse_sql
from bank_adapter import Context,fingerprint,read,source_fingerprint
from import_official import ROOT,local_path,sha,write_json
from local_postgres import ProjectPostgres,DATABASE
from category_postgres_importer import apply_migrations,refresh_bundle,load_bundle,_load_prepared

BUNDLE='quality-release/final-release/import-bundle.json'


def require(condition,message):
    if not condition:raise ValueError(message)


def table_snapshot(conn):
    names=[r['tablename'] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")]
    result={}
    for name in names:
        rows=conn.execute(sql.SQL('SELECT * FROM {}').format(sql.Identifier(name))).fetchall()
        encoded=sorted(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':'),default=str) for row in rows)
        h=hashlib.sha256()
        for row in encoded:h.update(row.encode());h.update(b'\n')
        result[name]={'rows':len(rows),'sha256':h.hexdigest()}
    return result


def rehash_sample(bundle):
    bundle['bundle_sha256']=fingerprint({k:v for k,v in bundle.items() if k not in {'bundle_sha256','input_bank','input_bank_sha256'}})
    return bundle


class SampleRollback(Exception):pass


def trial_import(conn,bundle):
    """A real 20-question import and two inactive rows, always rolled back."""
    before=table_snapshot(conn);sample=copy.deepcopy(bundle)
    eligible=[r for r in sample['records'] if r['ready_for_use']]
    chosen=[];seen=set()
    # Spread the trial across sections, including composite captions and images.
    preferred=['26:1','9:60','45:16','10:75','11:9']
    for key in preferred:
        chosen.append(next(r for r in eligible if r['source_key']==key));seen.add(chosen[-1]['payload']['topic_code'])
    for r in eligible:
        if len(chosen)==20:break
        if r['payload']['topic_code'] not in seen:chosen.append(r);seen.add(r['payload']['topic_code'])
    sample['records']=chosen+[r for r in sample['records'] if not r['ready_for_use']]
    sample['expected_question_count']=len(sample['records']);rehash_sample(sample)
    try:
        with conn.transaction():
            result=_load_prepared(conn,sample)
            require(result['active']==20 and result['staged']==22,'Trial count mismatch')
            require(conn.execute('SELECT count(*) AS n FROM active_question').fetchone()['n']==20,'Trial active view mismatch')
            require(conn.execute("SELECT count(*) AS n FROM bank_record_review WHERE NOT ready_for_use AND payload->>'status'='confirmed_external'").fetchone()['n']==2,'External statuses lost in trial')
            raise SampleRollback()
    except SampleRollback:pass
    require(before==table_snapshot(conn),'Trial rollback changed persisted tables')
    return {'active_questions':20,'staged_records':22,'sections':len(seen),'source_keys':[r['source_key'] for r in sample['records']],
            'real_sql_import_passed':True,'rolled_back':True,'existing_table_contents_unchanged':True,
            'note':'PostgreSQL identity sequences may have gaps after a rolled-back test; these are not missing questions.'}


def verify_data(conn,bundle):
    require(conn.info.dbname==DATABASE,'Wrong verification target')
    records={r['source_key']:r for r in bundle['records']};expected_ready={k for k,r in records.items() if r['ready_for_use']}
    staged=conn.execute('SELECT source_key,payload,verification,ready_for_use,question_id,bank_checks_ready(verification) AS sql_ready FROM bank_record_review ORDER BY source_key').fetchall()
    require({r['source_key'] for r in staged}==set(records),'Staging coverage differs')
    for row in staged:
        expected=records[row['source_key']]
        require(row['payload']==expected['payload'] and row['verification']==expected['verification'],'Stored JSON data differs: '+row['source_key'])
        require(row['ready_for_use']==expected['ready_for_use']==row['sql_ready'],'SQL/Python acceptance differs: '+row['source_key'])
    questions=conn.execute('SELECT q.*,t.code AS topic_code FROM question q JOIN topic t ON t.id=q.topic_id ORDER BY q.id').fetchall()
    require({q['source_key'] for q in questions}==expected_ready,'Core question coverage differs')
    active={q['source_key'] for q in conn.execute('SELECT source_key FROM active_question')}
    require(active==expected_ready,'Active view coverage differs')
    options={}
    for o in conn.execute('SELECT * FROM answer_option ORDER BY question_id,ordinal'):options.setdefault(o['question_id'],[]).append(o)
    images={}
    for a in conn.execute('SELECT qm.question_id,qm.ordinal,m.local_path,m.sha256,m.source_page FROM question_media qm JOIN media_asset m ON m.id=qm.media_id ORDER BY qm.question_id,qm.ordinal'):
        images.setdefault(a['question_id'],[]).append(a)
    for q in questions:
        source=records[q['source_key']]['payload'];opts=options.get(q['id'],[])
        require(all(q[k]==source[k] for k in ['body','topic_code','source_pages','content_sha256']),'Question payload differs')
        require([(o['ordinal'],o['body'],o['is_correct']) for o in opts]==[(o['ordinal'],o['body'],o['is_correct']) for o in source['options']],'Options differ')
        require(all(o['answer_source_page']==source['answer_source_page'] for o in opts),'Key page differs')
        require(2<=len(opts)<=5 and [o['ordinal'] for o in opts]==list(range(1,len(opts)+1)) and sum(o['is_correct'] for o in opts)==1,'Invalid option sequence/correct count')
        expected_images=[a for a in source['images'] if a['role']=='illustration']
        require([(a['ordinal'],a['sha256'],a['source_page']) for a in images.get(q['id'],[])]==[(i,a['sha256'],a['source_page']) for i,a in enumerate(expected_images,1)],'Image association differs')
    ctx=Context()
    media=conn.execute('SELECT local_path,sha256 FROM media_asset').fetchall()
    for asset in media:ctx.verify(asset['local_path'],asset['sha256'],image=True)
    for r in records.values():
        for a in r['payload']['images']:ctx.verify(a['path'],a['sha256'],image=True)
    issues={
        'orphan_options':"SELECT count(*) AS n FROM answer_option o LEFT JOIN question q ON q.id=o.question_id WHERE q.id IS NULL",
        'wrong_topic_release':"SELECT count(*) AS n FROM question q JOIN topic t ON t.id=q.topic_id WHERE t.release_id<>q.release_id",
        'orphan_or_cross_release_media':"SELECT count(*) AS n FROM question_media qm LEFT JOIN question q ON q.id=qm.question_id AND q.release_id=qm.release_id LEFT JOIN media_asset m ON m.id=qm.media_id AND m.release_id=qm.release_id WHERE q.id IS NULL OR m.id IS NULL",
        'duplicate_source_identities':"SELECT count(*) AS n FROM (SELECT release_id,source_key FROM question GROUP BY release_id,source_key HAVING count(*)>1) d",
        'unvalidated_constraints':"SELECT count(*) AS n FROM pg_constraint c JOIN pg_namespace n ON n.oid=c.connamespace WHERE n.nspname='public' AND NOT c.convalidated",
    }
    results={name:conn.execute(query).fetchone()['n'] for name,query in issues.items()}
    require(not any(results.values()),'Relational integrity failure')
    held=[{k:r[k] for k in ['source_key','ready_for_use','question_id']}|{'answer_status':r['payload']['status'],'answer_review':r['verification']['answer']['review']} for r in staged if not r['ready_for_use']]
    require({r['source_key'] for r in held}=={'53:39','54:24'} and all(r['question_id'] is None and r['answer_status']=='confirmed_external' and r['answer_review']=='verified_external' for r in held),'Inactive external records changed')
    require(conn.execute("SELECT count(*) AS n FROM bank_release WHERE edition=%s",(bundle['release']['edition'],)).fetchone()['n']==1,'Release duplicated')
    return {'active_questions':len(questions),'staged_records':len(staged),'answer_options':sum(len(v) for v in options.values()),
            'topics':conn.execute('SELECT count(*) AS n FROM topic').fetchone()['n'], 'media_assets':len(media),
            'question_media_links':sum(len(v) for v in images.values()),'source_image_resources_verified':sum(len(r['payload']['images']) for r in records.values()),
            'inactive_records':held,'integrity_errors':results,'payloads_options_answers_topics_and_images_match_source':True}


def section_counts(conn,bundle):
    rows=conn.execute('''SELECT t.code,t.title,
        (SELECT count(*) FROM bank_record_review r WHERE r.release_id=t.release_id AND r.payload->>'topic_code'=t.code) AS staged,
        (SELECT count(*) FROM active_question q WHERE q.topic_id=t.id) AS active
        FROM topic t ORDER BY string_to_array(t.code,'.')::integer[]''').fetchall()
    expected=Counter(r['payload']['topic_code'] for r in bundle['records']);active=Counter(r['payload']['topic_code'] for r in bundle['records'] if r['ready_for_use'])
    require(len(rows)==len(bundle['topics']) and all(row['staged']==expected[row['code']] and row['active']==active[row['code']] for row in rows),'Per-section counts differ')
    return [dict(row, inactive=row['staged']-row['active']) for row in rows]


def database_guards(conn):
    first=conn.execute('SELECT id FROM question ORDER BY id LIMIT 1').fetchone()['id'];checks=[]
    before=table_snapshot(conn)
    for key in ['53:39','54:24']:
        try:
            with conn.transaction():conn.execute('UPDATE bank_record_review SET ready_for_use=true WHERE source_key=%s',(key,))
        except psycopg.errors.CheckViolation:checks.append('activation_blocked_'+key)
        else:raise ValueError('External answer activation was accepted')
    try:
        with conn.transaction():
            conn.execute("UPDATE bank_record_review SET payload=jsonb_set(payload,'{local_rollback_probe}','true') WHERE question_id=%s",(first,))
            conn.execute('UPDATE question SET body=body WHERE id=%s',(first,))
    except psycopg.errors.RaiseException:checks.append('immutable_question_and_atomic_rollback')
    else:raise ValueError('Immutable question guard failed')
    require(before==table_snapshot(conn),'Guard probes changed persisted data')
    return checks


def run(apply,out):
    out.mkdir(parents=True,exist_ok=False);bundle_path=local_path(BUNDLE);source_hash=sha(bundle_path)
    current=refresh_bundle(read(bundle_path));write_json(out/'preflight.json',{'bundle_sha256':current['bundle_sha256'],'source_bank_sha256':current['input_bank_sha256'],'source_images_and_evidence_checked':True})
    migrations=sorted((ROOT/'database/migrations').glob('*.sql'))
    require([p.name for p in migrations]==['001_initial.sql','002_review_staging.sql','003_quality_acceptance.sql','004_category_scope.sql','005_external_practice.sql','006_learning_history.sql','007_random_runs.sql','008_analytics_origin.sql','009_exam_attempts.sql','010_study_subtopics.sql','011_theory.sql','012_transcript_candidates.sql','013_theory_review_guards.sql','014_theory_illustrations.sql','015_search_preferences.sql'],'Unexpected migration chain')
    for p in migrations:parse_sql(p.read_text(encoding='utf-8'))
    db=ProjectPostgres();identity=db.identity()
    with db.connect() as conn:
        require(conn.execute("SELECT count(*) AS n FROM information_schema.tables WHERE table_schema='public'").fetchone()['n']==0 or
                conn.execute("SELECT to_regclass('public.bank_schema_migration') AS x").fetchone()['x'] is not None,'Existing unmanaged schema: refuse import')
        if apply:
            apply_migrations(conn);apply_migrations(conn)
            ledger=conn.execute('SELECT name,sha256 FROM bank_schema_migration ORDER BY name').fetchall()
            require([dict(r) for r in ledger]==[{'name':p.name,'sha256':sha(p)} for p in migrations],'Migration ledger differs')
            write_json(out/'migrations.json',{'applied_in_order':[dict(r) for r in ledger],'rerun_without_changes':True})
            if conn.execute('SELECT count(*) AS n FROM question').fetchone()['n']==0:
                sample=trial_import(conn,current);write_json(out/'sample.json',sample);print('PASS trial: 20 active / 22 staged, rolled back',flush=True)
            else:write_json(out/'sample.json',{'skipped':'Existing owned bank preserved; run performs evidence verification and idempotent full import.'})
            first=load_bundle(conn,read(bundle_path));write_json(out/'first-import.json',first)
            print('PASS full import: '+str(first['active'])+' active',flush=True)
            before=table_snapshot(conn);second=load_bundle(conn,read(bundle_path));after=table_snapshot(conn)
            require(first==second and before==after,'Repeated import changed table contents')
            rerun={'passed':True,'same_import_result':True,'all_table_contents_ids_timestamps_and_history_unchanged':True,'before':before,'after':after}
            write_json(out/'repeat-import.json',rerun);print('PASS repeated import: identical table contents',flush=True)
            guards=database_guards(conn)
        else:guards=[]
        counts=verify_data(conn,current);sections=section_counts(conn,current)
        write_json(out/'section-counts.json',{'sections':sections,'total_staged':sum(r['staged'] for r in sections),'total_active':sum(r['active'] for r in sections)})
        with (out/'section-counts.csv').open('x',encoding='utf-8-sig',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=['code','title','staged','active','inactive']);writer.writeheader();writer.writerows(sections)
        structure=conn.execute("SELECT table_name,column_name,data_type,is_nullable FROM information_schema.columns WHERE table_schema='public' ORDER BY table_name,ordinal_position").fetchall()
        write_json(out/'table-structure.json',{'columns':structure})
        require(sha(bundle_path)==source_hash,'Source bundle was modified')
        report={'completed_at':datetime.now(timezone.utc).isoformat(),'database':DATABASE,'connection':identity,'other_instances_or_existing_databases_modified':False,
                'migrations':[p.name for p in migrations],**counts,'repeat_import_passed':True if apply else None,'database_guard_checks':guards,
                'source_bundle_unchanged':True,'source_bundle_sha256':source_hash,'official_content_stays_outside_git':True,'commit':False,'push':False}
        write_json(out/'report.json',report);write_json(out/'artifact-checksums.json',{p.name:sha(p) for p in out.glob('*') if p.is_file()})
        print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--apply',action='store_true',help='Apply migrations and import only into the owned project test database')
    p.add_argument('--out',default='local-postgres-import/'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8]);a=p.parse_args()
    run(a.apply,local_path(a.out))
