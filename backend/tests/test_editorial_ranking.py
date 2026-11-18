"""SQL/API regression checks: separate editorial database, transaction rollbacks."""
import copy,json,os,sys,unittest
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from pathlib import Path
from uuid import uuid4
import hashlib
from fastapi.testclient import TestClient

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'));sys.path.insert(0,str(ROOT))
from editorial_ranking_isolated import connect,settings,DATABASE
from import_ranking_editorial import migrate,validate,apply
from backend.app.difficulty import DifficultyRanking
from backend.app.repository import PostgresRepository
from backend.app.learning import LearningStore
from backend.app.main import create_app
from backend.app.models import RunRequest,AnswerRequest
from backend.app.answers import NoopHistory
from review_publication import fingerprints,canonical
from backend.app.explanations import text_sha
from backend.tests.test_hardest_ranking import CATEGORIES


def snapshot(c):
    # Already enclosed in a rollback-only transaction; do not change its mode.
    from psycopg import sql
    return {r['tablename']:c.execute(sql.SQL("SELECT count(*) AS n,md5(coalesce(string_agg(to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text),'')) AS hash FROM {}").format(
        sql.SQL('{} t').format(sql.Identifier(r['tablename'])))).fetchone()
        for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall()}


class BorrowedPool:
    def __init__(self,c):self.c=c
    @contextmanager
    def connection(self):yield self.c


@unittest.skipUnless(os.environ.get('PDR_RUN_EDITORIAL_TESTS')=='1','Only isolated editorial DB')
class EditorialRankingTests(unittest.TestCase):
    def setUp(self):
        self.c=connect();assert self.c.info.dbname==DATABASE=='degree_pdr_editorial_ranking_test'
        with self.c.transaction():migrate(self.c)
        self.tx=self.c.transaction(force_rollback=True);self.tx.__enter__()
        self.addCleanup(self.c.close);self.addCleanup(self.tx.__exit__,None,None,None)
        if self.c.execute('SELECT 1 FROM hardest_editorial_import LIMIT 1').fetchone():
            # The UI runner can leave its labelled synthetic fixture in this
            # disposable DB. Hide it transactionally, restoring it on rollback.
            imports=self.c.execute('SELECT approved_payload FROM hardest_editorial_import').fetchall()
            assert all(r['approved_payload'].get('candidate_file',{}).get('name')=='synthetic-candidates.json' for r in imports)
            self.c.execute('TRUNCATE hardest_editorial_member,hardest_editorial_import,hardest_collection_state,hardest_collection_event')
            self.c.execute("SELECT sync_hardest_collections('isolated_test_baseline')")
        self.pool=BorrowedPool(self.c);self.repo=PostgresRepository(self.pool,settings().edition)
        self.ranking=DifficultyRanking(self.pool,self.repo,settings().edition)
        self.store=LearningStore(self.pool,self.repo,settings().edition,'learner')
        self.bundle=validate(self.c,ROOT/'database/generated/ranking-editor-tests/synthetic-approved.json')
        self.author=next(r['question_id'] for r in self.bundle['records'] if r['collection']=='author')
        self.seed=self.c.execute('SELECT * FROM hardest_question_seed ORDER BY initial_rank').fetchall()

    def import_choices(self):return apply(self.c,self.bundle)
    def ids(self,collection='main',categories=CATEGORIES):return [q['id'] for q in self.ranking.questions(categories,collection=collection)['items']]
    def rate(self,qid,score,attempts=20,wrong=20):
        # Synthetic state mutation stays in this rollback-only test transaction.
        self.c.execute('UPDATE hardest_question_rating SET real_attempts=%s,wrong_answers=%s,error_rate=%s,current_score=%s WHERE question_id=%s',
            (attempts,wrong,wrong/attempts if attempts else None,score,qid))
        self.c.execute("SELECT sync_hardest_collections('synthetic-statistics-test')")

    def answer(self,qid,profile=None,correct=False):
        if profile is None:
            profile=uuid4();self.store.create_profile(profile,hashlib.sha256(str(profile).encode()).hexdigest(),datetime.now(timezone.utc)+timedelta(days=1))
        run=self.store.create_run(profile,RunRequest(request_id=uuid4(),categories=CATEGORIES,size=1,question_ids=[qid]))
        option=self.c.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct=%s LIMIT 1',(qid,correct)).fetchone()['ordinal']
        self.store.answer(profile,AnswerRequest(run_id=run['id'],attempt_id=uuid4(),question_id=qid,selected_ordinal=option),CATEGORIES,'practice')
        return profile

    def test_import_idempotent_preserves_all_statistics_keys_explanations_history(self):
        before=snapshot(self.c);self.assertFalse(migrate(self.c))
        result=self.import_choices();self.assertEqual((result['main'],result['author']),(20,1))
        after=snapshot(self.c)
        changed={t for t in before if before[t]!=after[t]}
        self.assertLessEqual(changed,{'hardest_editorial_import','hardest_editorial_member','hardest_collection_state','hardest_collection_event'})
        self.assertEqual(self.import_choices(),{'unchanged':21,'inserted':0});self.assertEqual(after,snapshot(self.c))
        self.assertEqual(len(self.ids()),100);self.assertEqual(self.ids('author'),[self.author])
        self.assertEqual(self.seed,self.c.execute('SELECT * FROM hardest_question_seed ORDER BY initial_rank').fetchall())
        self.assertEqual(self.c.execute('SELECT count(*) AS n FROM hardest_question_source').fetchone()['n'],96)

    def test_author_enters_main_only_on_sufficient_statistics_then_returns(self):
        self.import_choices();self.rate(self.author,119,attempts=19,wrong=19)
        self.assertNotIn(self.author,self.ids());self.assertIn(self.author,self.ids('author'))
        self.rate(self.author,119)
        self.assertIn(self.author,self.ids());self.assertNotIn(self.author,self.ids('author'))
        self.assertFalse(set(self.ids())&set(self.ids('author')))
        self.rate(self.author,20,attempts=19,wrong=19)
        self.assertNotIn(self.author,self.ids());self.assertIn(self.author,self.ids('author'))
        events=self.c.execute('SELECT from_collection,to_collection FROM hardest_collection_event WHERE question_id=%s ORDER BY id',(self.author,)).fetchall()
        self.assertEqual([(e['from_collection'],e['to_collection']) for e in events],[(None,'author'),('author','main'),('main','author')])
        member=self.c.execute('SELECT * FROM hardest_editorial_member WHERE question_id=%s',(self.author,)).fetchone()
        self.assertEqual(member['collection'],'author');self.assertEqual(member['source_kind'],'editorial_addition')

    def test_displaced_video_main_becomes_editorial_visible_without_losing_source(self):
        self.import_choices();qid=self.seed[0]['question_id']
        sources=self.c.execute('SELECT * FROM hardest_question_source WHERE question_id=%s',(qid,)).fetchall()
        self.c.execute('''UPDATE hardest_question_rating r SET current_score=100 WHERE question_id<>%s AND
            (EXISTS(SELECT 1 FROM hardest_question_seed WHERE question_id=r.question_id)
             OR EXISTS(SELECT 1 FROM hardest_editorial_member WHERE question_id=r.question_id AND collection='main'))''',(qid,))
        self.rate(qid,20,attempts=50,wrong=1);self.rate(self.author,119)
        self.assertNotIn(qid,self.ids());self.assertIn(qid,self.ids('author'))
        self.assertIn(qid,[q['id'] for q in self.ranking.questions(CATEGORIES,view='historical')['items']])
        self.assertEqual(sources,self.c.execute('SELECT * FROM hardest_question_source WHERE question_id=%s',(qid,)).fetchall())
        self.rate(qid,120,attempts=50,wrong=50)
        self.assertIn(qid,self.ids());self.assertNotIn(qid,self.ids('author'))

    def test_school_capacity_keeps_legacy_overflow_in_reserve_without_losing_approval(self):
        self.import_choices()
        # Emulate >100 preexisting approvals. None may be deleted by a capacity
        # migration, although only 100 may be visible. All writes roll back.
        payload={'synthetic':True};export=text_sha(canonical(payload))
        from psycopg.types.json import Jsonb
        self.c.execute('INSERT INTO hardest_editorial_import(export_sha256,bank_manifest_id,approved_payload) VALUES(%s,%s,%s)',(export,'a'*64,Jsonb(payload)))
        rows=self.c.execute('''SELECT q.id FROM practice_question q WHERE NOT EXISTS(SELECT 1 FROM hardest_question_seed WHERE question_id=q.id)
            AND NOT EXISTS(SELECT 1 FROM hardest_editorial_member WHERE question_id=q.id) ORDER BY q.id LIMIT 110''').fetchall()
        from backend.app.explanations import question_snapshot
        for r in rows:self.c.execute('''INSERT INTO hardest_editorial_member(question_id,collection,question_sha256,approval_export_sha256,evidence,approved_at)
            VALUES(%s,'author',%s,%s,'{"synthetic":true}',clock_timestamp())''',(r['id'],question_snapshot(self.c,r['id'])['sha256'],export))
        approvals=self.c.execute('SELECT * FROM hardest_editorial_member ORDER BY question_id').fetchall()
        scores=self.c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
        self.c.execute("SELECT sync_hardest_collections('synthetic-author-import')")
        self.assertEqual(len(self.ids('author')),100);self.assertEqual(len(self.ids()),100)
        self.assertFalse(set(self.ids())&set(self.ids('author')))
        reserve=self.c.execute('''SELECT s.question_id FROM hardest_collection_state s
            JOIN hardest_editorial_member e USING(question_id) WHERE s.collection IS NULL''').fetchall()
        self.assertEqual(len(reserve),11)
        self.assertEqual(approvals,self.c.execute('SELECT * FROM hardest_editorial_member ORDER BY question_id').fetchall())
        self.assertEqual(scores,self.c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall())
        # An approved visible school question returns after entering/leaving main,
        # even when the remaining queue must retain overflow in reserve.
        self.rate(self.author,119);self.assertIn(self.author,self.ids());self.assertNotIn(self.author,self.ids('author'))
        self.rate(self.author,20,attempts=19,wrong=19)
        self.assertIn(self.author,self.ids('author'));self.assertLessEqual(len(self.ids('author')),100)
        self.assertEqual(approvals,self.c.execute('SELECT * FROM hardest_editorial_member ORDER BY question_id').fetchall())

    def test_global_top_categories_cannot_refill_with_random_category_matches(self):
        self.import_choices()
        global_ids=set(self.ids())
        for categories in (['B'],['A'],['C1']):
            ids=self.ids(categories=categories)
            self.assertEqual(set(ids),global_ids)
            self.assertFalse(set(ids)&set(self.ids('author',categories)))

    def test_first_independent_answers_update_scores_and_placement_trigger(self):
        self.import_choices();qid=self.author
        for _ in range(20):profile=self.answer(qid)
        row=self.c.execute('SELECT * FROM hardest_question_rating WHERE question_id=%s',(qid,)).fetchone()
        self.assertEqual((row['real_attempts'],row['wrong_answers']),(20,20));self.assertIn(qid,self.ids())
        for _ in range(4):self.answer(qid,profile,True)
        self.assertEqual(row,self.c.execute('SELECT * FROM hardest_question_rating WHERE question_id=%s',(qid,)).fetchone())
        events=self.c.execute("SELECT count(*) AS n FROM hardest_collection_event WHERE question_id=%s AND to_collection='main'",(qid,)).fetchone()['n']
        self.assertEqual(events,1)

    def test_import_rejects_draft_stale_unknown_and_duplicate_ids(self):
        original=json.loads((ROOT/'database/generated/ranking-editor-tests/synthetic-approved.json').read_text(encoding='utf8'))
        path=ROOT/'database/generated/ranking-editor-tests/synthetic-invalid.json'
        for case in ('draft','duplicate','unknown','keychange','overcap'):
            v=copy.deepcopy(original);p=v['payload']
            if case=='draft':p['mode']='draft'
            elif case=='duplicate':p['candidates'][1]=p['candidates'][0]
            elif case=='unknown':p['candidates'][0]['question_id']=999999
            elif case=='keychange':p['candidates'][0]['question_sha256']='b'*64
            else:p['decisions'][-1]['decision']='main'
            v['sha256']=text_sha(canonical(p));path.write_text(json.dumps(v),encoding='utf8')
            with self.subTest(case=case),self.assertRaises(ValueError):validate(self.c,path)
        self.assertEqual(len(self.ids()),80)

    def test_api_author_list_no_key_or_video_leaks_and_exam_blocked(self):
        self.import_choices()
        app=create_app(settings(),repository=self.repo,history=NoopHistory())
        with TestClient(app) as client:
            app.state.learning=self.store
            headers={'X-CSRF-Token':client.get('/api/session').json()['csrf_token']}
            response=client.get('/api/editorial-questions?categories=B');self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()['max_questions'],100)
            for forbidden in ('is_correct','correct_ordinal','youtube','approval_export','local_path','question_sha256'):
                self.assertNotIn(forbidden,response.text)
            run=client.post('/api/runs',headers=headers,json={'request_id':str(uuid4()),'categories':CATEGORIES,'size':1,'question_ids':[self.author]}).json()
            path=f"/api/runs/{run['id']}/questions/{self.author}/explanation"
            self.assertEqual(client.get(path).status_code,403)
            self.assertEqual(client.post('/api/answers',headers=headers,json={'run_id':run['id'],'question_id':self.author,'selected_ordinal':1,'attempt_id':str(uuid4())}).status_code,200)
            self.assertEqual(client.get(path).status_code,200)
            exam=client.post('/api/exams',headers=headers,json={'request_id':str(uuid4()),'category':'B'})
            self.assertEqual(exam.status_code,200,exam.text)
            try:
                self.assertEqual(client.get('/api/editorial-questions?categories=B').status_code,403)
                self.assertEqual(client.get('/api/difficult-questions?categories=B').status_code,403)
                self.assertEqual(client.get(path).status_code,403)
            finally:client.post('/api/exams/'+exam.json()['id']+'/finish',headers=headers)

    def test_import_keeps_101_school_approvals_with_overflow_in_reserve(self):
        value=json.loads((ROOT/'database/generated/ranking-editor-tests/synthetic-approved.json').read_text(encoding='utf8'))
        p=value['payload'];seen={r['question_id'] for r in p['candidates']}
        template=next(r for r in p['candidates'] if any(d['candidate_id']==r['id'] and d['decision']=='author' for d in p['decisions']))
        bank=json.loads((ROOT/'database/review-ui/ranking-selection/bank.json').read_text(encoding='utf8'))
        extras=[q for q in bank['questions'] if not q['existing_main'] and q['id'] not in seen][:100]
        for q in extras:
            row=copy.deepcopy(template);row.update(id=str(q['id']),question_id=q['id'],source_key=q['source_key'],question_sha256=q['question_sha256'])
            p['candidates'].append(row);p['decisions'].append({'candidate_id':row['id'],'decision':'author','updated_at':'2026-11-18T00:00:00.000Z'})
        value['sha256']=text_sha(canonical(p))
        path=ROOT/'database/generated/ranking-editor-tests/synthetic-over-school-cap.json'
        path.write_text(json.dumps(value),encoding='utf8');before=snapshot(self.c)
        bundle=validate(self.c,path);self.assertEqual(before,snapshot(self.c))
        result=apply(self.c,bundle);self.assertEqual(result['author'],101)
        self.assertEqual(len(self.ids('author')),100);self.assertEqual(len(self.ids()),100)
        self.assertEqual(self.c.execute("SELECT count(*) n FROM hardest_collection_state WHERE collection IS NULL").fetchone()['n'],1)


if __name__=='__main__':unittest.main()
