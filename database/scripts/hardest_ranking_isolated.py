"""No real profiles: disposable ranking database and browser/API runner."""
import argparse,sys
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
import video_lectures_7_10_isolated as isolation
from local_postgres import ProjectPostgres,OWNER
from import_hardest_ranking import apply,OUT
from review_publication import write
DATABASE='degree_pdr_hardest_ranking_test'

def kwargs(write=False):
    args=ProjectPostgres().connection_args(admin=True)
    args.update(dbname=DATABASE,application_name='degree-pdr-hardest-isolated',
        options=f'-c role={OWNER} -c default_transaction_read_only={"off" if write else "on"} -c search_path=public,pg_catalog')
    return args
def connect():
    c=psycopg.connect(**kwargs(),autocommit=True,row_factory=dict_row)
    if c.info.dbname!=DATABASE:c.close();raise ValueError('Wrong test database')
    return c
def settings():
    from backend.app.config import Settings
    class TestSettings(Settings):
        def connection_kwargs(self,write=False):return kwargs(write)
    return TestSettings(analytics_origin='test',allowed_origins=['http://127.0.0.1:5189','http://127.0.0.1:8029'])
def prepare():
    isolation.DATABASE=DATABASE;isolation.BATCH=OUT
    isolation.prepare()
    from psycopg import sql
    with connect() as c:
        c.execute('SET default_transaction_read_only=off')
        for row in c.execute("SELECT matviewname FROM pg_matviews WHERE schemaname='public' AND NOT ispopulated").fetchall():
            c.execute(sql.SQL('REFRESH MATERIALIZED VIEW {}').format(sql.Identifier(row['matviewname'])))
        with c.transaction():first=apply(c)
        before=c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
        with c.transaction():again=apply(c)
        after=c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
        assert before==after,'Repeat import changed existing ratings'
        write(OUT/'isolated-import.json',{'database':DATABASE,'first':first,'repeat':again,'repeat_unchanged':True,'personal_data_copied':0})
    print('Ranking migration and repeat import verified in disposable database',flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--serve',action='store_true');a=p.parse_args();prepare()
    if a.serve:
        from backend.app.main import create_app
        import uvicorn
        uvicorn.run(create_app(settings()),host='127.0.0.1',port=8029,access_log=False)
