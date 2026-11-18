"""Disposable browser/API target. No production application or learner records."""
import argparse,sys,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import video_lectures_7_10_isolated as isolation
from local_postgres import ProjectPostgres,OWNER
from review_publication import OUT,plan,apply_records,write,ensure_migration

DATABASE='degree_pdr_review_publication_test'
isolation.DATABASE=DATABASE
isolation.BATCH=OUT

def connection_kwargs(write=False):
    args=ProjectPostgres().connection_args(admin=True)
    args.update(dbname=DATABASE,application_name='degree-pdr-review-isolated',
        options=f'-c role={OWNER} -c default_transaction_read_only={"off" if write else "on"} -c search_path=public,pg_catalog')
    return args

def settings():
    from backend.app.config import Settings
    class IsolatedSettings(Settings):
        def connection_kwargs(self,write=False):return connection_kwargs(write)
    return IsolatedSettings(analytics_origin='test',allowed_origins=['http://127.0.0.1:5187','http://127.0.0.1:8027'])

def migrate(c):
    c.execute('SET default_transaction_read_only=off')
    with c.transaction():ensure_migration(c)

def prepare():
    isolation.prepare()
    with isolation.connect() as c:
        assert c.info.dbname==DATABASE
        migrate(c)
        for row in c.execute("SELECT matviewname FROM pg_matviews WHERE schemaname='public' AND NOT ispopulated").fetchall():
            from psycopg import sql
            c.execute(sql.SQL('REFRESH MATERIALIZED VIEW {}').format(sql.Identifier(row['matviewname'])))
        with c.transaction():result=apply_records(c,plan())
        with c.transaction():repeat=apply_records(c,plan())
        assert repeat['counts']=={'unchanged':374},repeat['counts']
        write(OUT/'isolated-publication.json',{'first':result['counts'],'repeat':repeat['counts'],'database':DATABASE})
    print('Isolated publication ready',flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--serve',action='store_true');args=parser.parse_args()
    prepare()
    if args.serve:
        import uvicorn
        from backend.app.main import create_app
        uvicorn.run(create_app(settings()),host='127.0.0.1',port=8027,access_log=False)
