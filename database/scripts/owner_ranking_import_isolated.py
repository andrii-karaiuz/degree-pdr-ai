"""Serve a reference-only copy of the imported ranking; never copy learner data."""
import argparse,sys
from pathlib import Path
from local_postgres import ProjectPostgres,OWNER
from psycopg.rows import dict_row
import psycopg
import video_lectures_7_10_isolated as isolation
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
DATABASE='degree_pdr_owner_ranking_import_test'
OUT=ROOT/'database/generated/editorial-ranking/owner-import-20261118'


def kwargs(write=False):
    args=ProjectPostgres().connection_args(admin=True)
    args.update(dbname=DATABASE,application_name='degree-pdr-owner-ranking-isolated',
        options=f'-c role={OWNER} -c default_transaction_read_only={"off" if write else "on"} -c search_path=public,pg_catalog')
    return args


def connect():
    c=psycopg.connect(**kwargs(True),autocommit=True,row_factory=dict_row)
    assert c.info.dbname==DATABASE
    return c


def prepare():
    isolation.DATABASE=DATABASE;isolation.BATCH=OUT
    isolation.REFERENCE|={'hardest_question_seed','hardest_question_source','hardest_question_rating',
        'hardest_editorial_import','hardest_editorial_member','hardest_collection_state','hardest_collection_event'}
    isolation.prepare()
    from psycopg import sql
    with connect() as c:
        for r in c.execute("SELECT matviewname FROM pg_matviews WHERE schemaname='public' AND NOT ispopulated").fetchall():
            c.execute(sql.SQL('REFRESH MATERIALIZED VIEW {}').format(sql.Identifier(r['matviewname'])))
        assert c.execute('SELECT count(*) n FROM hardest_editorial_member').fetchone()['n']==120
    print('Reference-only owner ranking test DB ready',flush=True)


def settings():
    from backend.app.config import Settings
    class IsolatedSettings(Settings):
        def connection_kwargs(self,write=False):return kwargs(write)
    return IsolatedSettings(analytics_origin='test',allowed_origins=['http://127.0.0.1:5198','http://127.0.0.1:8038'])


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--serve',action='store_true');args=p.parse_args();prepare()
    if args.serve:
        import uvicorn
        from backend.app.main import create_app
        uvicorn.run(create_app(settings()),host='127.0.0.1',port=8038,access_log=False)
