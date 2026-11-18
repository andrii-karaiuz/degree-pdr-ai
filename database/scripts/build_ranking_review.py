"""Read-only bank export and standalone offline ranking editor.

An optional --candidates FILE preloads an actual supplied list. Without it the
editor explicitly waits for a file, and never substitutes arbitrary questions.
"""
import argparse,json,os,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from review_publication import canonical,write
from backend.app.explanations import ExplanationStore,question_snapshot,text_sha
UI=ROOT/'database/review-ui'
OUT=UI/'ranking-selection'


def build(candidate_file=None):
    OUT.mkdir(parents=True,exist_ok=True)
    if candidate_file is None:
        for name in ('ranking-candidates.json','screenshot-candidates.json'):
            if (OUT/name).is_file():candidate_file=OUT/name;break
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        baseline=c.execute('SELECT question_id,initial_rank,initial_score,question_sha256 FROM hardest_question_seed ORDER BY initial_rank').fetchall()
        if c.execute("SELECT to_regclass('hardest_editorial_member') AS name").fetchone()['name']:
            extra=c.execute("SELECT question_id,initial_rank,initial_score,question_sha256 FROM hardest_editorial_member WHERE collection='main' ORDER BY initial_rank").fetchall()
            baseline+=extra
        main={r['question_id'] for r in baseline};visible_main=set(main);questions=[]
        if c.execute("SELECT to_regclass('hardest_collection_state') AS name").fetchone()['name']:
            visible_main.update(r['question_id'] for r in c.execute("SELECT question_id FROM hardest_collection_state WHERE collection='main'").fetchall())
        store=ExplanationStore.__new__(ExplanationStore);store.authorize=lambda *args:None
        for row in c.execute('SELECT id FROM practice_question ORDER BY id').fetchall():
            q=question_snapshot(c,row['id'])
            payload=store._read(c,None,'offline-editor-export',q['id'])
            q['question_sha256']=q.pop('sha256');q['existing_main']=q['id'] in visible_main
            for image in q['images']:
                info=c.execute('SELECT local_path FROM media_asset WHERE id=%s',(image['id'],)).fetchone()
                path=(ROOT/info['local_path']).resolve()
                assert path.is_relative_to(ROOT) and path.is_file()
                image['path']=os.path.relpath(path,OUT).replace('\\','/')
            external=payload.get('external')
            q['explanation']=external['explanation_text'] if external else '\n\n'.join(
                ([r['application_text'] for r in payload['rules'] if r['application_text']]) or [r['body'] for r in payload['rules']])
            q['explanation_sources']=([{'title':external['source_title'],'url':external['source_url']}] if external else
                [{'title':'ПДР '+r['point_code'],'url':'https://zakon.rada.gov.ua/laws/show/1306-2001-%D0%BF#'+r['locator']} for r in payload['rules']])
            if payload.get('author_note'):q['author_note']=payload['author_note']
            questions.append(q)
    bank={'format':'pdr-ranking-editor-bank/1','questions':questions,'baseline_main':baseline,
        'baseline_main_sha256':text_sha(canonical(baseline)),'required_main':max(0,100-len(main))}
    bank['manifest_id']=text_sha(canonical(bank))
    write(OUT/'bank.json',bank)
    state=None
    if candidate_file:
        node=ROOT/'database/generated/frontend-tools/node-v24.22.3-win-x64/node.exe'
        code="""const fs=require('fs'),M=require('./database/review-ui/ranking-model.js'),H=require('./database/review-ui/model.js');
        const bank=JSON.parse(fs.readFileSync(process.argv[1],'utf8')),text=fs.readFileSync(process.argv[2],'utf8'),name=process.argv[3];
        const state=M.resolve(bank,M.parse(text,name),{name,sha256:H.sha256(text)});process.stdout.write(JSON.stringify(state));"""
        result=subprocess.run([str(node),'-e',code,str(OUT/'bank.json'),str(candidate_file),candidate_file.name],cwd=ROOT,
            capture_output=True,text=True,encoding='utf8',check=True)
        state=json.loads(result.stdout)
    template=(ROOT/'database/scripts/ranking_editor.html').read_text(encoding='utf8')
    html=template.replace('/*MODEL*/',(UI/'model.js').read_text(encoding='utf8')+'\n'+(UI/'ranking-model.js').read_text(encoding='utf8'))
    html=html.replace('/*BANK*/',json.dumps(bank,ensure_ascii=False).replace('<','\\u003c'))
    html=html.replace('/*INITIAL*/',json.dumps(state,ensure_ascii=False).replace('<','\\u003c'))
    coverage=json.loads((OUT/'source-coverage.json').read_text(encoding='utf8')) if (OUT/'source-coverage.json').is_file() else None
    html=html.replace('/*COVERAGE*/',json.dumps(coverage,ensure_ascii=False).replace('<','\\u003c'))
    (OUT/'index.html').write_text(html,encoding='utf8')
    report={'built_at':datetime.now(timezone.utc).isoformat(),'existing_main':len(main),'free_main_slots':bank['required_main'],
        'candidate_file':str(candidate_file) if candidate_file else None,'candidates':len(state['candidates']) if state else 0,
        'issues':state['issues'] if state else [],'excluded_existing':len(state['excluded']) if state else 0,
        'status':'ready' if candidate_file else 'awaiting_candidate_file','html':str(OUT/'index.html')}
    write(OUT/'build-report.json',report);print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--candidates',type=Path);a=p.parse_args();build(a.candidates)
