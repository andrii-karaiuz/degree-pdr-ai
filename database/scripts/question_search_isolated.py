"""Search/review QA in a dedicated database without real learner records."""
import argparse,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import video_lectures_7_10_isolated as isolation
from local_postgres import OWNER,ProjectPostgres

DATABASE='degree_pdr_question_search_test'
OUT=ROOT/'database/generated/question-search-review/20261116'
isolation.DATABASE=DATABASE
isolation.BATCH=OUT


def connection_kwargs(write=False):
    args=ProjectPostgres().connection_args(admin=True)
    args.update(dbname=DATABASE,connect_timeout=3,application_name='degree-pdr-search-isolated',
        options=f'-c role={OWNER} -c default_transaction_read_only={"off" if write else "on"} -c statement_timeout=5000 -c search_path=public,pg_catalog')
    return args


def settings():
    from backend.app.config import Settings
    class IsolatedSettings(Settings):
        def connection_kwargs(self,write=False):return connection_kwargs(write)
    return IsolatedSettings(analytics_origin='test',allowed_origins=[*Settings().allowed_origins,'http://127.0.0.1:5177'])


def prepare():
    isolation.prepare()
    from psycopg import sql
    with isolation.connect() as c:
        c.execute('SET default_transaction_read_only=off')
        for row in c.execute("SELECT matviewname FROM pg_matviews WHERE schemaname='public' AND NOT ispopulated ORDER BY matviewname").fetchall():
            c.execute(sql.SQL('REFRESH MATERIALIZED VIEW {}').format(sql.Identifier(row['matviewname'])))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--serve',action='store_true');parser.add_argument('--port',type=int,default=8017)
    parser.add_argument('--tests',action='store_true')
    parser.add_argument('--report-dir',type=Path,default=OUT/'backend-tests')
    args=parser.parse_args()
    prepare()
    if args.tests:
        import os,runpy
        from unittest.mock import patch
        os.environ['PDR_RUN_DB_TESTS']='1';os.environ['PDR_RUN_SEARCH_REVIEW_TESTS']='1'
        # Existing search regressions also use this disposable database. No
        # production test client or background expiry worker is ever started.
        sys.argv=['backend/run_tests.py','backend.tests.test_user_key_decisions','backend.tests.test_search_preferences','backend.tests.test_question_review',
                  '--report-dir',str(args.report_dir),'--suite-timeout','300']
        with patch('backend.app.config.Settings.connection_kwargs',lambda self,write=False:connection_kwargs(write)),\
             patch('local_postgres.ProjectPostgres.connect',lambda self:isolation.connect()):
            runpy.run_path(str(ROOT/'backend/run_tests.py'),run_name='__main__')
    elif args.serve:
        import uvicorn
        from backend.app.main import create_app
        uvicorn.run(create_app(settings()),host='127.0.0.1',port=args.port,access_log=False)
    else:print('Ready:',DATABASE,'(reference data only; zero real learner records)')
