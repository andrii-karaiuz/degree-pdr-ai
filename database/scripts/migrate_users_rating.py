"""Back up the verified project cluster before additive rating/account migrations."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from local_postgres import ProjectPostgres, OWNER
from author_notes_isolated import DATABASE as ISOLATED
from category_postgres_importer import apply_migrations
from backend.app.name_moderation import sync_names

OUT=ROOT/'database/generated/users-rating-checks'


def fingerprints(conn,columns=None):
    if columns is None:
        columns={}
        for row in conn.execute("""SELECT table_name,column_name FROM information_schema.columns
            WHERE table_schema='public' AND table_name IN(SELECT tablename FROM pg_tables WHERE schemaname='public')
                AND table_name<>'bank_schema_migration' ORDER BY table_name,ordinal_position"""):
            columns.setdefault(row['table_name'],[]).append(row['column_name'])
    result={}
    for table,names in columns.items():
        query=sql.SQL("""SELECT count(*) AS n,md5(coalesce(string_agg(md5(row_to_json(t)::text),'' ORDER BY md5(row_to_json(t)::text)),'')) AS sha
            FROM (SELECT {} FROM {}) t""").format(sql.SQL(',').join(map(sql.Identifier,names)),sql.Identifier(table))
        result[table]=dict(conn.execute(query).fetchone())
    return columns,result


def migrate(database,apply=False):
    assert database in (ISOLATED,'degree_pdr_ai')
    cluster=ProjectPostgres();cluster.identity()
    config=cluster.connection_args(admin=True);config['dbname']=database
    out=OUT/('migration-'+database+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    out.mkdir(parents=True,exist_ok=False)
    dump=out/'before.dump'
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('PG')}
    env['PGPASSWORD']=config['password']
    binary=Path(cluster.settings()['bin'])
    subprocess.run([str(binary/'pg_dump.exe'),'-Fc','--host',config['host'],'--port',str(config['port']),
        '--username',config['user'],'--dbname',database,'--file',str(dump)],env=env,check=True,capture_output=True,timeout=60)
    inspected=subprocess.run([str(binary/'pg_restore.exe'),'--list',str(dump)],env=env,check=True,capture_output=True,timeout=30)
    assert b'TABLE DATA public learner_account' in inspected.stdout
    report={'database':database,'backup':str(dump),'backup_bytes':dump.stat().st_size,
            'backup_sha256':hashlib.sha256(dump.read_bytes()).hexdigest(),'restore_catalog_verified':True,'applied':False}
    with psycopg.connect(**config,autocommit=True,row_factory=dict_row) as conn:
        assert conn.info.dbname==database
        conn.execute(sql.SQL('SET ROLE {}').format(sql.Identifier(OWNER)))
        if apply:
            columns,before=fingerprints(conn)
            apply_migrations(conn)
            with conn.transaction():
                for row in conn.execute('SELECT id FROM learner_account WHERE deleted_at IS NULL'):
                    sync_names(conn,row['id'])
                conn.execute('SELECT sync_account_rating()')
            _,after=fingerprints(conn,columns)
            changed=[table for table in before if before[table]!=after[table]]
            assert not changed,changed
            first=conn.execute('SELECT count(*) AS events,coalesce(sum(points),0) AS points FROM account_rating_event').fetchone()
            conn.execute('SELECT sync_account_rating()')
            assert conn.execute('SELECT count(*) AS events,coalesce(sum(points),0) AS points FROM account_rating_event').fetchone()==first
            report.update(applied=True,existing_columns_unchanged=True,protected_tables=len(before),
                recalculation_idempotent=True,rating=dict(first),
                bank_questions=conn.execute('SELECT count(*) AS n FROM practice_question').fetchone()['n'],
                official_source_questions=conn.execute('SELECT count(*) AS n FROM question').fetchone()['n'],
                active_questions=conn.execute('SELECT count(*) AS n FROM active_question').fetchone()['n'],
                legacy_topics_without_proof=conn.execute("""SELECT count(*) AS n FROM learning_run
                    WHERE mode='practice' AND run_type='standard' AND finished_at IS NOT NULL AND ranking_topic_id IS NULL""").fetchone()['n'])
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=True))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--database',choices=[ISOLATED,'degree_pdr_ai'],required=True)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    migrate(args.database,args.apply)
