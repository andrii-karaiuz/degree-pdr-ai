"""Real integration tests in a private, disposable instance; uses installed binaries."""
from __future__ import annotations
import argparse,copy,json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from bank_adapter import fingerprint,read,source_fingerprint
from import_official import ROOT,sha,local_path,write_json
from pg_test_cluster import LocalTestCluster
from postgres_importer import apply_migrations,load_bundle,_load_prepared,ImportConflict,refresh_bundle


def rehash(b):
    for r in b['records']:r['source_fingerprint']=source_fingerprint(r['payload'])
    b['bundle_sha256']=fingerprint({k:v for k,v in b.items() if k not in {'bundle_sha256','input_bank','input_bank_sha256'}})
    return b


def input_snapshot(bundle):
    paths={ROOT/bundle['input_bank'],*(ROOT/d['path'] for d in bundle['source_documents'])}
    paths.update((ROOT/bundle['input_bank']).parent.glob('*.json'))
    paths.update(ROOT/r['payload']['source_json'] for r in bundle['records'])
    return {p.relative_to(ROOT).as_posix():sha(p) for p in sorted(paths)}


def run(bin_dir,bundle_path,out):
    bundle=read(bundle_path);before=input_snapshot(bundle);checks=[]
    current=refresh_bundle(bundle)
    def passed(name):checks.append(name);print('PASS '+name,flush=True)
    with LocalTestCluster(bin_dir) as cluster:
        def connect():return psycopg.connect(**cluster.connect_args(),autocommit=True,row_factory=dict_row)
        with connect() as conn:
            assert Path(conn.execute('SHOW data_directory').fetchone()['data_directory']).resolve()==cluster.data.resolve()
            version=conn.execute('SHOW server_version').fetchone()['server_version']
            apply_migrations(conn);apply_migrations(conn)
            assert conn.execute('SELECT count(*) AS n FROM bank_schema_migration').fetchone()['n']==2
            passed('migrations_and_migration_rerun')
            result=load_bundle(conn,bundle);rid=result['release_id']
            assert result['staged']==2332 and result['active']==79
            assert conn.execute('SELECT count(*) AS n FROM bank_record_review').fetchone()['n']==2332
            assert conn.execute('SELECT count(*) AS n FROM question').fetchone()['n']==79
            assert conn.execute("SELECT count(*) AS n FROM bank_record_review WHERE source_key IN ('53:39','54:24') AND NOT ready_for_use AND question_id IS NULL AND payload->>'status'='needs_review'").fetchone()['n']==2
            passed('full_bank_2332_staged_79_active_two_forced_pending')
            ids=conn.execute('SELECT id,source_key FROM question ORDER BY id').fetchall()
            stamps=conn.execute('SELECT source_key,updated_at FROM bank_record_review ORDER BY source_key').fetchall()
            result2=_load_prepared(conn,current)
            assert result2==result
            assert conn.execute('SELECT id,source_key FROM question ORDER BY id').fetchall()==ids
            assert conn.execute('SELECT source_key,updated_at FROM bank_record_review ORDER BY source_key').fetchall()==stamps
            assert conn.execute('SELECT count(*) AS n FROM bank_ingest_run').fetchone()['n']==1
            passed('identical_rerun_preserves_ids_counts_review_timestamps')
            for statement,args in [
                ('UPDATE question SET body=body WHERE id=%s',(ids[0]['id'],)),
                ('UPDATE answer_option SET body=body WHERE question_id=%s',(ids[0]['id'],)),
                ("UPDATE bank_record_review SET ready_for_use=true WHERE source_key='53:39'",()),
                ("UPDATE bank_record_review SET question_id=%s WHERE source_key='53:39'",(ids[0]['id'],)),
            ]:
                try:
                    with conn.transaction():conn.execute(statement,args)
                except psycopg.Error:pass
                else:raise AssertionError('Database guard did not reject unsafe SQL')
            assert conn.execute("SELECT bank_checks_ready('{}'::jsonb) AS ready").fetchone()['ready'] is False
            passed('immutable_rows_pending_activation_and_review_identity_db_guards')
            # A failure after a staged change must roll back the whole transaction.
            changed=copy.deepcopy(current)
            changed['records'][0]['payload']['diagnostic_note']='must roll back'
            target=changed['records'][1]['payload'];target['correct_ordinal']=1 if target['correct_ordinal']!=1 else 2
            rehash(changed)
            try:_load_prepared(conn,changed)
            except ImportConflict:pass
            else:raise AssertionError('Confirmed answer change accepted')
            assert conn.execute("SELECT payload ? 'diagnostic_note' AS changed FROM bank_record_review WHERE source_key=%s",(changed['records'][0]['source_key'],)).fetchone()['changed'] is False
            passed('confirmed_answer_conflict_rolls_back_earlier_stage_changes')
            changed=copy.deepcopy(current);changed['records'][0]['payload']['body']+=' changed';rehash(changed)
            try:_load_prepared(conn,changed)
            except ImportConflict:pass
            else:raise AssertionError('Source content change accepted')
            passed('source_content_changes_refused_in_same_release')

            # Separate synthetic test release: never claims new official reviews.
            small=copy.deepcopy(current);small['release']['edition']='integration-fixture-only'
            active=copy.deepcopy(next(r for r in small['records'] if r['ready_for_use']))
            unreviewed=copy.deepcopy(next(r for r in small['records'] if not r['ready_for_use'] and r['payload']['status']=='confirmed'))
            for i,r in enumerate([active,unreviewed],1):
                r['source_key']=r['payload']['source_key']=f'99:{i}';r['payload']['topic_code']='99';r['payload']['question_number']=i
            small['topics']=[{'code':'99','title':'Synthetic importer integration fixture'}]
            small['records']=[active,unreviewed];small['expected_question_count']=2;rehash(small)
            def concurrent_load():
                with connect() as c:return _load_prepared(c,small)
            with ThreadPoolExecutor(max_workers=2) as pool:
                concurrent=list(pool.map(lambda _:concurrent_load(),range(2)))
            assert concurrent[0]==concurrent[1];sid=concurrent[0]['release_id']
            assert conn.execute('SELECT count(*) AS n FROM bank_ingest_run WHERE release_id=%s',(sid,)).fetchone()['n']==1
            passed('concurrent_writers_serialize_without_duplicates')
            # Promote only synthetic checks to test the mechanism; no source file changes.
            promoted=copy.deepcopy(small)
            for part in promoted['records'][1]['verification'].values():part.update(automatic='passed',review='verified')
            promoted['records'][1]['ready_for_use']=True;rehash(promoted)
            assert _load_prepared(conn,promoted)['active']==2
            passed('review_promotion_inserts_once_without_updating_existing_questions')
            qid=conn.execute("SELECT id FROM question WHERE release_id=%s AND source_key='99:1'",(sid,)).fetchone()['id']
            conn.execute("INSERT INTO learner(id) VALUES('00000000-0000-0000-0000-000000000001')")
            session=conn.execute("INSERT INTO test_session(learner_id,release_id,mode) VALUES('00000000-0000-0000-0000-000000000001',%s,'practice') RETURNING id",(sid,)).fetchone()['id']
            conn.execute('INSERT INTO session_question(session_id,release_id,position,question_id) VALUES(%s,%s,1,%s)',(session,sid,qid))
            conn.execute('INSERT INTO answer_event(session_id,question_id,selected_ordinal,elapsed_ms) VALUES(%s,%s,1,100)',(session,qid))
            downgraded=copy.deepcopy(promoted);downgraded['records'][0]['verification']['text']['review']='needs_review';downgraded['records'][0]['ready_for_use']=False;rehash(downgraded)
            assert _load_prepared(conn,downgraded)['active']==1
            session2=conn.execute("INSERT INTO test_session(learner_id,release_id,mode) VALUES('00000000-0000-0000-0000-000000000001',%s,'practice') RETURNING id",(sid,)).fetchone()['id']
            try:
                with conn.transaction():conn.execute('INSERT INTO session_question(session_id,release_id,position,question_id) VALUES(%s,%s,1,%s)',(session2,sid,qid))
            except psycopg.Error:pass
            else:raise AssertionError('Inactive question was accepted by a new session')
            assert conn.execute('SELECT count(*) AS n FROM answer_event').fetchone()['n']==1
            passed('review_downgrade_blocks_new_sessions_preserves_answer_history')
            # Deferred options validation at COMMIT, and atomic rollback.
            count=conn.execute('SELECT count(*) AS n FROM question').fetchone()['n']
            try:
                with conn.transaction():
                    tid=conn.execute('SELECT id FROM topic WHERE release_id=%s LIMIT 1',(sid,)).fetchone()['id']
                    bad=conn.execute("INSERT INTO question(release_id,topic_id,source_key,body,source_pages,content_sha256,reviewed_at) VALUES(%s,%s,'99:bad','Synthetic invalid options',ARRAY[1],%s,now()) RETURNING id",(sid,tid,'a'*64)).fetchone()['id']
                    conn.execute("INSERT INTO answer_option(question_id,ordinal,body,is_correct,answer_source_page) VALUES(%s,1,'Only one synthetic option',true,1)",(bad,))
            except psycopg.Error:pass
            else:raise AssertionError('Deferred option check failed')
            assert conn.execute('SELECT count(*) AS n FROM question').fetchone()['n']==count
            passed('deferred_option_constraint_rejects_incomplete_question_at_commit')
            # Explicitly exercise the forced-key SQL check with a valid matching qid.
            with conn.transaction():
                tid=conn.execute('SELECT id FROM topic WHERE release_id=%s LIMIT 1',(sid,)).fetchone()['id']
                forced=conn.execute("INSERT INTO question(release_id,topic_id,source_key,body,source_pages,content_sha256,reviewed_at) VALUES(%s,%s,'53:39','Synthetic blocked key',ARRAY[1],%s,now()) RETURNING id",(sid,tid,'b'*64)).fetchone()['id']
                conn.execute("INSERT INTO answer_option(question_id,ordinal,body,is_correct,answer_source_page) VALUES(%s,1,'Synthetic A',true,1),(%s,2,'Synthetic B',false,1)",(forced,forced))
            q=copy.deepcopy(active['payload']);q['source_key']='53:39'
            try:
                with conn.transaction():
                    conn.execute('INSERT INTO bank_record_review(release_id,source_key,source_fingerprint,payload,verification,question_id,ready_for_use) VALUES(%s,%s,%s,%s,%s,%s,true)',
                                 (sid,'53:39','c'*64,Jsonb(q),Jsonb(active['verification']),forced))
            except psycopg.errors.CheckViolation:pass
            else:raise AssertionError('Forced key SQL check did not reject activation')
            passed('forced_key_cannot_be_activated_even_with_matching_question_and_checks')
            official_counts={t:conn.execute('SELECT count(*) AS n FROM '+t+' WHERE release_id=%s',(rid,)).fetchone()['n']
                             for t in ['bank_record_review','question','active_question','topic','media_asset','question_media','bank_ingest_run']}
        log_path=str(cluster.root.relative_to(ROOT)).replace('\\','/')
    after=input_snapshot(bundle);assert before==after
    passed('canonical_bank_splits_source_sections_and_pdfs_unchanged')
    report={'passed':True,'postgres_version':version,'isolated_instance_stopped':True,'main_service_accessed':False,
            'checks':checks,'check_count':len(checks),'official_release_counts':official_counts,
            'source_checksums_unchanged':True,'input_checksums':before,'logs':log_path}
    write_json(out,report);print(json.dumps({k:v for k,v in report.items() if k not in {'input_checksums','checks'}},indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--bin',type=Path,required=True)
    p.add_argument('--bundle',default='postgres-preparation/import-bundle.json');p.add_argument('--out',default='postgres-preparation/postgres-test.json');a=p.parse_args()
    run(a.bin,local_path(a.bundle),local_path(a.out))
