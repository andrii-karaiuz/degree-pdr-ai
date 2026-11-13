"""Idempotent, explicitly authorized practice-only admission of two external answers."""
import argparse,json,sys
from pathlib import Path
from import_official import ROOT,write_json
from local_postgres import ProjectPostgres
from postgres_importer import apply_migrations


def apply():
    sys.path.insert(0,str(ROOT));from backend.tests.test_database_api import snapshot
    with ProjectPostgres().connect() as conn:
        before=snapshot(conn)
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('degree-pdr:2025-10-29-225-qa1',0))")
            apply_migrations(conn)
            for key,answer in [('53:39',4),('54:24',1)]:
                r=conn.execute('''SELECT r.*,t.id AS topic_id FROM bank_record_review r JOIN bank_release b ON b.id=r.release_id
                   JOIN topic t ON t.release_id=r.release_id AND t.code=r.payload->>'topic_code'
                   WHERE b.edition='2025-10-29-225-qa1' AND r.source_key=%s''',(key,)).fetchone()
                if not r:raise ValueError('Expected reviewed record not found')
                q=r['payload'];options=q['options']
                if q['status']!='confirmed_external' or q['correct_ordinal']!=answer or r['verification']['answer']['review']!='verified_external':raise ValueError('External evidence differs')
                if q['answer_evidence']['official_key_2025_verified'] is not False:raise ValueError('Do not relabel provenance')
                if [o['ordinal'] for o in options]!=list(range(1,len(options)+1)) or not 2<=len(options)<=5 or sum(o['is_correct'] for o in options)!=1 or not next(o for o in options if o['ordinal']==answer)['is_correct']:raise ValueError('Invalid options')
                if not q['body'].strip() or any(not o['body'].strip() for o in options) or q['images']:raise ValueError('Unexpected source content')
                old=conn.execute('SELECT * FROM external_practice_admission WHERE release_id=%s AND source_key=%s',(r['release_id'],key)).fetchone()
                if old:
                    if (old['correct_ordinal'],old['source_fingerprint'],old['topic_id'])!=(answer,r['source_fingerprint'],r['topic_id']):raise ValueError('Existing admission differs')
                else:conn.execute('''INSERT INTO external_practice_admission(release_id,source_key,topic_id,source_fingerprint,correct_ordinal,approval_note)
                    VALUES(%s,%s,%s,%s,%s,%s)''',(r['release_id'],key,r['topic_id'],r['source_fingerprint'],answer,'Explicit user authorization: confirmed_external allowed for ordinary practice, excluded from official exam'))
            after=snapshot(conn)
            for name,value in before.items():
                if name!='bank_schema_migration' and after.get(name)!=value:raise ValueError('Previously stored table changed: '+name)
            counts={name:conn.execute('SELECT count(*) AS n FROM '+name).fetchone()['n'] for name in ['practice_question','active_question','admitted_external_practice']}
            if counts!={'practice_question':2332,'active_question':2330,'admitted_external_practice':2}:raise ValueError('Unexpected bank coverage')
            if conn.execute('SELECT id FROM practice_question GROUP BY id HAVING count(*)>1').fetchone():raise ValueError('Duplicate practice IDs')
        return {'counts':counts,'original_tables_and_provenance_unchanged':True,'before':before,'after':after}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--apply',action='store_true',required=True);parser.add_argument('--out',required=True);args=parser.parse_args()
    out=(ROOT/args.out).resolve()
    if not out.is_relative_to((ROOT/'database/generated').resolve()):raise ValueError('Report must stay ignored')
    out.mkdir(parents=True,exist_ok=False);report=apply();write_json(out/'report.json',report);print(json.dumps(report['counts']))
