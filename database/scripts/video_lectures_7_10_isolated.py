"""Disposable database containing public reference data and no learner records.

Production is accessed read-only for export. All test imports and synthetic
answers go to a different, explicitly checked database on the private cluster.
"""
import json
import subprocess
from pathlib import Path
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from local_postgres import ProjectPostgres, OWNER, clean_environment
from video_lectures_7_10 import BATCH
from transcribe_video_pilot import atomic_json

DATABASE = 'degree_pdr_video_7_10_test'
PERSONAL = {'anonymous_profile','answer_event','cleared_run_request','exam_attempt','learner',
    'learner_topic_state','learning_attempt','learning_bookmark','learning_run','learning_run_question',
    'progress_clear_challenge','recommendation','regulation_bookmark','regulation_preference',
    'regulation_progress','session_question','test_session','user_preference'}
REFERENCE = {'answer_option','bank_ingest_run','bank_record_review','bank_release','bank_schema_migration',
    'explanation_artwork_permission','explanation_illustration','external_practice_admission',
    'learning_question_ref','lecture_chapter','lecture_regulation','lecture_rule_candidate',
    'lecture_transcript_chunk','lecture_transcription','media_asset','model_version','pdr_reference',
    'question','question_category','question_explanation','question_media','question_pdr',
    'question_rule_review','question_study_topic','question_video','regulation_block','regulation_group',
    'regulation_illustration','regulation_question','regulation_revision','regulation_section',
    'regulation_video_segment','source_document','study_subtopic','topic','topic_category_scope',
    'topic_video','vehicle_category','video_lecture','video_segment'}


def connect():
    original = ProjectPostgres()
    # Existing pg_hba authorizes the administrator for separate databases.
    # Drop to the normal owner role immediately; do not change authentication.
    args = original.connection_args(admin=True)
    args.update(dbname=DATABASE, connect_timeout=20,
        application_name='degree-pdr-video-7-10-isolated',
        options=f'-c role={OWNER} -c default_transaction_read_only=on')
    c = psycopg.connect(**args, autocommit=True, row_factory=dict_row)
    if c.execute('SELECT current_database() AS name').fetchone()['name'] != DATABASE:
        c.close();raise ValueError('Test database identity mismatch')
    return c


class IsolatedPostgres:
    def connect(self): return connect()


def prepare():
    assert not PERSONAL & REFERENCE
    folder = BATCH/'isolation';folder.mkdir(parents=True, exist_ok=True)
    marker = folder/'database.json'
    original = ProjectPostgres()
    admin = original.connection_args(admin=True)
    with psycopg.connect(**admin, autocommit=True, row_factory=dict_row) as c:
        exists = c.execute('SELECT 1 FROM pg_database WHERE datname=%s', (DATABASE,)).fetchone()
        if exists:
            if marker.exists():
                state=json.loads(marker.read_text())
                if state['database'] != DATABASE:raise ValueError('Unexpected test database marker')
                if state.get('stage')=='ready':return
            else:
                # Resume a failed connection setup only if the named test DB is empty.
                with connect() as test:
                    assert test.execute("SELECT count(*) AS n FROM pg_tables WHERE schemaname='public'").fetchone()['n']==0
        else:
            c.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(DATABASE), sql.Identifier(OWNER)))
    if not marker.exists():atomic_json(marker, {'database':DATABASE,'stage':'created'})
    args = original.connection_args()
    env = clean_environment();env['PGPASSWORD'] = args['password']
    binary = Path(original.settings()['bin'])
    connection = ['--host=127.0.0.1','--port=55432','--username='+OWNER,'--no-password']
    schema, data = folder/'schema.sql', folder/'public-reference.sql'
    for flags,target in [(['--schema-only'],schema),(['--data-only','--disable-triggers',*[f'--table=public.{t}' for t in sorted(REFERENCE)]],data)]:
        subprocess.run([str(binary/'pg_dump.exe'),*connection,'--dbname='+args['dbname'],
            '--no-owner','--no-privileges',*flags,'--file='+str(target)],env=env,check=True,capture_output=True)
    env['PGPASSWORD']=admin['password'];env['PGOPTIONS']=f'-c role={OWNER}'
    restore_connection=['--host=127.0.0.1','--port=55432','--username='+admin['user'],'--no-password']
    stages={'created':0,'schema_ready':1,'data_ready':2}
    completed=stages[json.loads(marker.read_text())['stage']]
    for index,path in enumerate((schema,data)):
        if index<completed:continue
        # Trigger suspension is confined to this disposable reference import.
        env['PGOPTIONS']=f'-c role={OWNER}' if index==0 else ''
        result=subprocess.run([str(binary/'psql.exe'),*restore_connection,'--dbname='+DATABASE,
            '--set=ON_ERROR_STOP=1','--single-transaction','--file='+str(path)],env=env,capture_output=True)
        if result.returncode:raise RuntimeError(result.stderr.decode('utf8',errors='replace'))
        atomic_json(marker,{'database':DATABASE,'stage':'schema_ready' if index==0 else 'data_ready'})
    with connect() as c:
        c.execute('SET default_transaction_read_only=off')
        for table in sorted(PERSONAL):
            assert c.execute(sql.SQL('SELECT count(*) AS n FROM {}').format(sql.Identifier(table))).fetchone()['n']==0,table
        for row in c.execute("""SELECT t.relname AS table_name,a.attname AS column_name,
            pg_get_serial_sequence(format('%I.%I',n.nspname,t.relname),a.attname) AS sequence_name
            FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
            JOIN pg_attribute a ON a.attrelid=t.oid WHERE n.nspname='public' AND t.relkind='r'
            AND a.attnum>0 AND NOT a.attisdropped"""):
            if row['sequence_name']:
                maximum=c.execute(sql.SQL('SELECT max({}) AS m FROM {}').format(sql.Identifier(row['column_name']),sql.Identifier(row['table_name']))).fetchone()['m']
                c.execute('SELECT setval(%s,%s,%s)',(row['sequence_name'],max(maximum or 1,1),maximum is not None))
    atomic_json(marker, {'database':DATABASE,'stage':'ready','source_access':'pg_dump read-only public reference tables only',
        'personal_tables_empty':sorted(PERSONAL),'copied_reference_tables':sorted(REFERENCE),
        'real_user_records_copied':0,'production_test_writes':0})


if __name__=='__main__': prepare()
