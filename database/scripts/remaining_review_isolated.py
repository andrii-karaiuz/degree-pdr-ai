"""Disposable reference-only database for the final 94-card import tests."""
import argparse,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
import video_lectures_7_10_isolated as isolation
import psycopg
from psycopg.rows import dict_row
from local_postgres import ProjectPostgres,OWNER
from review_publication import write
from import_remaining_explanations import OUT,DATA,plan,apply,audit
DATABASE='degree_pdr_remaining_review_test'
def connect():
    args=settings().connection_kwargs()
    c=psycopg.connect(**args,autocommit=True,row_factory=dict_row)
    if c.info.dbname!=DATABASE:c.close();raise ValueError('Wrong disposable database')
    return c

def settings():
    from backend.app.config import Settings
    class IsolatedSettings(Settings):
        def connection_kwargs(self,write=False):
            args=ProjectPostgres().connection_args(admin=True)
            args.update(dbname=DATABASE,application_name='degree-pdr-remaining-isolated',
                options=f'-c role={OWNER} -c default_transaction_read_only={"off" if write else "on"} -c search_path=public,pg_catalog')
            return args
    return IsolatedSettings(analytics_origin='test',allowed_origins=['http://127.0.0.1:5188','http://127.0.0.1:8028'])

def prepare():
    isolation.DATABASE=DATABASE;isolation.BATCH=OUT
    isolation.prepare()
    with connect() as c:
        assert c.info.dbname==DATABASE
        c.execute('SET default_transaction_read_only=off')
        from psycopg import sql
        for row in c.execute("SELECT matviewname FROM pg_matviews WHERE schemaname='public' AND NOT ispopulated").fetchall():
            c.execute(sql.SQL('REFRESH MATERIALIZED VIEW {}').format(sql.Identifier(row['matviewname'])))
        # Synthetic approvals exist ONLY in this private test directory/context.
        path=OUT/'synthetic-all-approved.json'
        code="""const fs=require('fs'),M=require('./database/review-ui/model.js');
        const d=JSON.parse(fs.readFileSync(process.argv[1],'utf8')),s=M.blankState(d);
        for(const x of Object.values(s.decisions)){x.status='approved';x.updated_at='2026-11-17T16:00:00.000Z';}
        fs.writeFileSync(process.argv[2],JSON.stringify(M.exportEnvelope(d,s)));"""
        subprocess.run([str(ROOT/'database/generated/frontend-tools/node-v24.22.3-win-x64/node.exe'),'-e',code,str(DATA),str(path)],cwd=ROOT,check=True)
        bundle=plan(c,path);assert bundle['ready']==94 and not bundle['held']
        with c.transaction():result=apply(c,bundle,path)
        with c.transaction():repeat=apply(c,plan(c,path),path)
        assert repeat['counts']=={'unchanged':94},repeat
        report=audit(c)
        assert report['with_learner_prose']==688 and report['published']==2332
        write(OUT/'isolated-import.json',{'database':DATABASE,'first':result['counts'],'repeat':repeat['counts'],
            'all_94_approved_texts_visible':True,'content_with_learner_prose':report['with_learner_prose'],
            'api_ready':2332,'preserved_374':result['protected_374_unchanged'],'production_writes':0})
    print('Disposable import verified: all 94, repeat unchanged, 374 preserved',flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--serve',action='store_true');a=p.parse_args();prepare()
    if a.serve:
        import uvicorn
        from backend.app.main import create_app
        uvicorn.run(create_app(settings()),host='127.0.0.1',port=8028,access_log=False)
