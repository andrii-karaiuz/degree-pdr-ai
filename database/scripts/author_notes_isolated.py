"""Dedicated reference-only database for the school-note publication checks."""
import argparse
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from local_postgres import ProjectPostgres, OWNER
from author_note_publication import OUT, load_bundle, apply_notes, audit, write, table_fingerprints

DATABASE = 'degree_pdr_author_notes_test_20261121'


def kwargs(write=False):
    args = ProjectPostgres().connection_args(admin=True)
    args.update(dbname=DATABASE, application_name='degree-pdr-author-notes-isolated',
                options=f'-c role={OWNER} -c default_transaction_read_only={"off" if write else "on"} -c search_path=public,pg_catalog')
    return args


def connect(write=False):
    c = psycopg.connect(**kwargs(write), autocommit=True, row_factory=dict_row)
    if c.info.dbname != DATABASE or c.info.dbname == 'degree_pdr_ai':
        c.close();raise ValueError('Wrong isolated database')
    return c


def settings():
    from backend.app.config import Settings
    class IsolatedSettings(Settings):
        def connection_kwargs(self, write=False):return kwargs(write)
    return IsolatedSettings(_env_file=None, analytics_origin='test', accounts_enabled=False, public_mode=False,
                            admin_alert_email='', allowed_origins=['http://127.0.0.1:5191', 'http://127.0.0.1:8031'])


def prepare():
    import video_lectures_7_10_isolated as isolation
    isolation.DATABASE = DATABASE;isolation.BATCH = OUT
    isolation.prepare()
    from psycopg import sql
    bundle = load_bundle()
    with connect(write=True) as c:
        for row in c.execute("SELECT matviewname FROM pg_matviews WHERE schemaname='public' AND NOT ispopulated"):
            c.execute(sql.SQL('REFRESH MATERIALIZED VIEW {}').format(sql.Identifier(row['matviewname'])))
        with c.transaction():
            before = table_fingerprints(c, omit_notes=True)
            first = apply_notes(c, bundle)
            if table_fingerprints(c, omit_notes=True) != before:raise ValueError('Import modified protected fields')
        with c.transaction():
            before = table_fingerprints(c)
            repeat = apply_notes(c, bundle)
            if table_fingerprints(c) != before:raise ValueError('Repeat import wrote to a table')
        assert repeat == {'unchanged': 52, 'rejected_skipped': 2}, repeat
        result = audit(c, bundle)
    report = {'passed': True, 'database': DATABASE, 'first': first, 'repeat': repeat, **result,
              'repeat_unchanged': True, 'real_profiles_copied': 0,
              'decision_file_sha256': bundle['decision_file_sha256']}
    write(OUT / 'isolated-import.json', report)
    print('Isolated note publication ready: 52 notes; repeat import unchanged', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser();parser.add_argument('--serve', action='store_true');args = parser.parse_args()
    prepare()
    if args.serve:
        import uvicorn
        from backend.app.main import create_app
        uvicorn.run(create_app(settings()), host='127.0.0.1', port=8031, access_log=False)
