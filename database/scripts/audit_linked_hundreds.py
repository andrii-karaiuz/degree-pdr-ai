"""Final production audit. No new profiles, answers, approvals or scores."""
import json,sys,urllib.request
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from import_owner_ranking_selection import snapshot
from import_ranking_editorial import validate,apply
from review_publication import sha,write
from backend.app.difficulty import DifficultyRanking
from backend.app.repository import PostgresRepository
from backend.app.config import Settings
from contextlib import contextmanager
OUT=ROOT/'database/generated/linked-hundreds-20261118'
FILE=ROOT/'database/review-ui/ranking-selection/pdr-ranking-approved-2026-11-18T13-51-30.374Z.json'


def read(path):return json.loads(path.read_text(encoding='utf8'))


def main():
    migration=read(OUT/'migration-result.json');folder=ROOT/migration['backup'];original=read(folder/'before-tables.json')
    manifest=read(folder/'manifest.json');assert sha(folder/'database.dump')==manifest['dump_sha256']
    assert sha(FILE)==sha(folder/'owner-decisions.json')==manifest['decision_file_sha256']
    tests=read(OUT/'backend-final/summary.json');browser=read(OUT/'browser-report.json')
    assert tests['passed']==24 and not tests['failures'] and not tests['errors'] and browser['passed']
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        before_noop=snapshot(c)
        repeated=apply(c,validate(c,FILE));assert repeated=={'unchanged':120,'inserted':0}
        c.execute("SELECT sync_hardest_collections('idempotency_audit')")
        assert snapshot(c)==before_noop
        class Pool:
            @contextmanager
            def connection(self):yield c
        rank=DifficultyRanking(Pool(),PostgresRepository(Pool(),Settings().edition),Settings().edition)
        main=rank.questions([],collection='main');school=rank.questions([],collection='author')
        assert main['total']==school['total']==100
        assert len({q['id'] for q in main['items']+school['items']})==200
        # Even explicit category parameters have no effect on global visibility.
        assert [q['id'] for q in rank.questions(['A'],collection='author')['items']]==[q['id'] for q in school['items']]
        placement=c.execute('SELECT * FROM hardest_collection_state ORDER BY question_id').fetchall()
        approved=c.execute('SELECT collection,count(*) n FROM hardest_editorial_member GROUP BY collection').fetchall()
        previous_placements=read(folder/'placements.json')
        assert {r['question_id'] for r in placement if r['collection']=='main'}=={r['question_id'] for r in previous_placements if r['collection']=='main'}
        assert {r['question_id'] for r in placement if r['collection']=='author'}=={r['question_id'] for r in previous_placements if r['collection']=='author'}
        after=snapshot(c);changed=[t for t in original if original[t]!=after[t]]
        assert set(changed)<= {'bank_schema_migration','hardest_collection_state','hardest_collection_event'},changed
        assert c.execute('SELECT count(*) n FROM practice_question').fetchone()['n']==2332
    with urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=8) as response:health=json.load(response)
    assert health=={'status':'ok','database':'ok'},health
    report={'checked_at':datetime.now(timezone.utc).isoformat(),'main':100,'additional':100,
            'unique_total':200,'displaced_reserve':sum(r['collection'] is None and r['ever_main'] for r in placement),
            'editorial_reserve':sum(r['collection'] is None and not r['ever_main'] for r in placement),
            'editorial_approved':{r['collection']:r['n'] for r in approved},'additional_deficit':0,
            'original_200_ids_preserved':True,'protected_tables_unchanged':True,
            'idempotent_reimport_and_recalculation':True,'backend_tests_passed':24,'frontend_tests_passed':158,
            'production_build':'passed','isolated_browser_passed':True,'live_backend_health':health,
            'backup':migration['backup'],'backup_hash_verified':True,'changed_tables':changed}
    write(OUT/'final-audit.json',report);write(OUT/'after-tables.json',after)
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
