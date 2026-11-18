"""Separate reference-only database: editorial imports never touch real profiles."""
import sys,argparse
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres,OWNER
from import_ranking_editorial import migrate,OUT
import video_lectures_7_10_isolated as isolation
DATABASE='degree_pdr_editorial_ranking_test'


def kwargs(write=False):
    args=ProjectPostgres().connection_args(admin=True)
    args.update(dbname=DATABASE,application_name='degree-pdr-editorial-isolated',
        options=f'-c role={OWNER} -c default_transaction_read_only={"off" if write else "on"} -c search_path=public,pg_catalog')
    return args


def connect():
    c=psycopg.connect(**kwargs(True),autocommit=True,row_factory=dict_row)
    if c.info.dbname!=DATABASE:c.close();raise ValueError('Wrong isolated DB')
    return c


def settings():
    from backend.app.config import Settings
    class IsolatedSettings(Settings):
        def connection_kwargs(self,write=False):return kwargs(write)
    return IsolatedSettings(analytics_origin='test',allowed_origins=['http://127.0.0.1:5190','http://127.0.0.1:8030'])


def prepare():
    isolation.DATABASE=DATABASE;isolation.BATCH=OUT
    # This reference-only export deliberately excludes every personal table.
    isolation.REFERENCE|={'hardest_question_seed','hardest_question_source','hardest_question_rating'}
    isolation.prepare()
    from psycopg import sql
    with connect() as c:
        for r in c.execute("SELECT matviewname FROM pg_matviews WHERE schemaname='public' AND NOT ispopulated").fetchall():
            c.execute(sql.SQL('REFRESH MATERIALIZED VIEW {}').format(sql.Identifier(r['matviewname'])))
        with c.transaction():migrate(c)
    print('Editorial ranking schema ready in reference-only DB',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--serve',action='store_true');a=p.parse_args();prepare()
    if a.serve:
        from backend.app.main import create_app
        import uvicorn
        uvicorn.run(create_app(settings()),host='127.0.0.1',port=8030,access_log=False)
