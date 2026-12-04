"""Apply the additive pilot migrations to an explicitly named project database."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys

import psycopg
from psycopg.rows import dict_row

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from local_postgres import DATABASE, OWNER, ProjectPostgres, clean_environment
from author_notes_isolated import DATABASE as TEST_DATABASE
from category_postgres_importer import apply_migrations
from migrate_users_rating import fingerprints
from backend.app.config import Settings
from backend.app.study_pilot import provision


def checked_backup(database):
    if database not in {DATABASE, TEST_DATABASE}:
        raise ValueError('Unexpected database')
    cluster=ProjectPostgres()
    cluster.identity()
    args=cluster.connection_args(admin=True)
    args['dbname']=database
    env=clean_environment()
    env['PGPASSWORD']=args['password']
    binary=Path(cluster.settings()['bin'])
    destination=cluster.root/'backups'/('pilot-'+database+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    destination.mkdir(parents=True,exist_ok=False)
    dump=destination/'before.dump'
    subprocess.run([str(binary/'pg_dump.exe'),'-Fc','--host',args['host'],'--port',str(args['port']),
        '--username',args['user'],'--dbname',database,'--file',str(dump)],env=env,check=True,capture_output=True,timeout=120)
    archive=subprocess.run([str(binary/'pg_restore.exe'),'--list',str(dump)],env=env,check=True,capture_output=True,timeout=30).stdout
    if b'TABLE DATA public learner_account' not in archive or b'TABLE DATA public learning_attempt' not in archive:
        raise RuntimeError('Backup does not include the expected data')
    subprocess.run([str(binary/'pg_restore.exe'),'-f',os.devnull,str(dump)],env=env,check=True,capture_output=True,timeout=120)
    return args,dump


def migrate(database, prepare_local=False):
    if prepare_local and database!=DATABASE:
        raise ValueError('Local preparation requires the verified local application database')
    args,_=checked_backup(database)
    with psycopg.connect(**args,autocommit=True,row_factory=dict_row) as conn,conn.transaction():
        assert conn.info.dbname==database
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        conn.execute(f'SET LOCAL ROLE {OWNER}')
        ledger={r['name'] for r in conn.execute('SELECT name FROM bank_schema_migration')}
        pending={path.name for path in (ROOT/'database/migrations').glob('*.sql')}-ledger
        if not pending.issubset({'077_pro_review_interest.sql','078_learning_pilot.sql','079_study_pilot_pro.sql',
                                 '080_study_roster_ready.sql','081_password_login_lock.sql',
                                 '082_android_offline_research.sql','083_pilot_offline_revocation.sql','084_pilot_full_topics.sql'}):
            raise RuntimeError(f'Unexpected unapplied migrations: {sorted(pending)}')
        columns,before=fingerprints(conn)
        roster=None
        if '080_study_roster_ready.sql' in pending and 'study_pilot_participant' in columns:
            roster_query='SELECT to_jsonb(p) AS participant FROM study_pilot_participant p ORDER BY alias'
            roster=[r['participant'] for r in conn.execute(roster_query)]
            for row in roster:
                if row['alias'] in ('test9','test12') and row['admission']=='pending' and row['cleared_at'] is None:
                    row['admission']='active'
        apply_migrations(conn)
        apply_migrations(conn)
        _,after=fingerprints(conn,columns)
        if roster is not None:
            if roster != [r['participant'] for r in conn.execute(roster_query)]:
                raise RuntimeError('Unexpected change to the study roster')
            before['study_pilot_participant']=after['study_pilot_participant']
        if before!=after:
            raise RuntimeError('Existing records changed during migration')
        if prepare_local:
            protected={k:v for k,v in columns.items() if k not in {
                'learner_account','anonymous_profile','study_pilot_participant','study_pilot_assignment','study_pilot_topic'}}
            def regular_accounts():
                return [conn.execute(f'''SELECT count(*) AS n,
                    md5(coalesce(string_agg(md5(row_to_json(a)::text),'' ORDER BY a.id),'')) AS sha
                    FROM {table} a WHERE NOT EXISTS (SELECT 1 FROM study_pilot_participant p WHERE p.account_id=a.id)''').fetchone()
                    for table in ('learner_account','anonymous_profile')]
            regular=regular_accounts()
            provision(conn,Settings().edition,issue_credentials=False)
            _,unchanged=fingerprints(conn,protected)
            if unchanged!={k:before[k] for k in protected} or regular!=regular_accounts():
                raise RuntimeError('Pilot preparation unexpectedly modified another table')
            statuses=conn.execute('''SELECT admission,count(*) AS participants,count(a.password_hash) AS issued
                FROM study_pilot_participant p JOIN learner_account a ON a.id=p.account_id GROUP BY admission ORDER BY admission''').fetchall()
        grants=conn.execute('SELECT count(*) AS active_pilot_grants FROM study_pilot_participant WHERE pro_revoked_at IS NULL').fetchone()
    print(f'{database}: {len(before)} existing tables verified. Backup archive decoded. Migrations: {", ".join(sorted(pending)) or "already applied"}.')
    if prepare_local:
        print(statuses)
    print(grants)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',required=True,choices=[DATABASE,TEST_DATABASE])
    parser.add_argument('--prepare-local',action='store_true',help='Prepare participant records without issuing passwords')
    arguments=parser.parse_args()
    migrate(arguments.database,arguments.prepare_local)
