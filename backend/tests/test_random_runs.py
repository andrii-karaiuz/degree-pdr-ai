"""Random selection on the real local bank; only fresh anonymous histories are written."""
import hashlib,json,os,unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import psycopg
from psycopg.rows import dict_row
from fastapi.testclient import TestClient
from pydantic import ValidationError
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.models import RunRequest
from backend.app.categories import VehicleCategory
from backend.tests.test_database_api import bank_snapshot


def request(**extra):
    return dict(request_id=str(uuid4()),categories=['B'],size=20,run_type='random',**extra)


class RandomRequestTests(unittest.TestCase):
    def test_random_rejects_client_chosen_questions_topics_exam_and_other_filters(self):
        for extra in [dict(topic_id=1),dict(question_ids=[1]),dict(mode='exam'),dict(selection_filter='saved'),dict(size=0),dict(size=2333),dict(categories=[]),dict(run_type='forged')]:
            body=request();body.update(extra)
            with self.subTest(extra=extra),self.assertRaises(ValidationError):RunRequest.model_validate(body)


@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires the existing local PostgreSQL')
class RandomRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings=Settings();cls.db=psycopg.connect(**cls.settings.connection_kwargs(),autocommit=True,row_factory=dict_row)
        assert (cls.db.info.host,cls.db.info.port,cls.db.info.dbname)==('127.0.0.1',55432,'degree_pdr_ai')
        cls.before=bank_snapshot(cls.db)
    @classmethod
    def tearDownClass(cls):
        try:assert cls.before==bank_snapshot(cls.db),'Bank was modified'
        finally:cls.db.close()
    def setUp(self):
        self.client=TestClient(create_app(self.settings));self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.headers={'X-CSRF-Token':self.client.get('/api/session').json()['csrf_token']}
    def start(self,**extra):
        body=request();body.update(extra)
        response=self.client.post('/api/runs',headers=self.headers,json=body)
        self.assertEqual(response.status_code,200,response.text);return response.json()
    def answer(self,run,qid,correct):
        ordinal=self.db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct=%s ORDER BY ordinal LIMIT 1',(qid,correct)).fetchone()['ordinal']
        body=dict(run_id=run['id'],attempt_id=str(uuid4()),question_id=qid,selected_ordinal=ordinal)
        response=self.client.post('/api/answers',headers=self.headers,json=body)
        self.assertEqual(response.status_code,200,response.text);return response,body
    def ids(self,run):return [q['id'] for q in run['questions']]
    def topics(self,categories='B'):return self.client.get('/api/me/topics?categories='+categories).json()
    def test_all_fourteen_categories_and_multi_category_union(self):
        for category in VehicleCategory:
            with self.subTest(category=category):
                run=self.start(categories=[category.value]);ids=self.ids(run)
                allowed={q['id'] for q in self.db.execute('SELECT id FROM practice_question WHERE question_matches_categories(id,%s::text[])',([category.value],))}
                self.assertEqual(len(ids),20);self.assertEqual(len(set(ids)),20);self.assertLessEqual(set(ids),allowed)
                self.assertEqual(run['run_type'],'random');self.assertEqual(run['mode'],'practice')
                for field in ['correct_ordinal','is_correct','answer_evidence']:self.assertNotIn(field,json.dumps(run))
        for categories in [['A','B'],['B','B','A'],['C','D','BE']]:
            run=self.start(categories=categories,size=2332);ids=self.ids(run)
            allowed={q['id'] for q in self.db.execute('SELECT id FROM practice_question WHERE question_matches_categories(id,%s::text[])',(categories,))}
            self.assertEqual(set(ids),allowed);self.assertEqual(len(ids),len(allowed))
    def test_whole_practice_bank_includes_two_external_admissions_but_exam_does_not(self):
        categories=[c.value for c in VehicleCategory];run=self.start(categories=categories,size=2332)
        self.assertEqual(len(self.ids(run)),2332);self.assertEqual(len(set(self.ids(run))),2332)
        self.assertLessEqual({'53:39','54:24'},{q['source_key'] for q in run['questions']})
        exam=self.start(categories=categories,size=2332,run_type='standard',mode='exam')
        self.assertEqual(len(exam['questions']),2330);self.assertFalse({'53:39','54:24'}&{q['source_key'] for q in exam['questions']})
    def test_independent_samples_vary_but_retries_and_gets_preserve_the_exact_order(self):
        samples=[tuple(self.ids(self.start())) for _ in range(4)]
        self.assertGreater(len(set(samples)),1);self.assertGreater(len({frozenset(s) for s in samples}),1)
        body=request()
        with ThreadPoolExecutor(max_workers=4) as workers:
            replies=list(workers.map(lambda _:self.client.post('/api/runs',headers=self.headers,json=body),range(4)))
        self.assertTrue(all(r.status_code==200 for r in replies));runs=[r.json() for r in replies]
        self.assertEqual(len({r['id'] for r in runs}),1);self.assertEqual(len({tuple(self.ids(r)) for r in runs}),1)
        run=runs[0];fetched=self.client.get('/api/runs/'+run['id']).json();self.assertEqual(self.ids(fetched),self.ids(run))
        for _ in range(2):self.assertEqual(self.client.post('/api/runs/'+run['id']+'/finish',headers=self.headers).status_code,200)
        self.assertEqual(self.ids(self.client.post('/api/runs',headers=self.headers,json=body).json()),self.ids(run))
        self.assertEqual(self.client.post('/api/runs',headers=self.headers,json={**body,'run_type':'standard'}).status_code,409)
    def test_filters_use_all_prior_attempts_and_latest_correct_without_duplicate_questions(self):
        ids=[q['id'] for q in self.db.execute("SELECT id FROM practice_question WHERE source_key IN ('1:1','1:2','29:1') ORDER BY id")]
        seed=self.start(run_type='standard',question_ids=ids,size=3)
        for qid,correct in zip(ids,[False,True,False]):self.answer(seed,qid,correct)
        repeat=self.start(run_type='standard',question_ids=[ids[0]],size=1);self.answer(repeat,ids[0],True)
        mistakes=self.start(selection_filter='mistakes',size=20);self.assertEqual(set(self.ids(mistakes)),{ids[0],ids[2]})
        correct=self.start(selection_filter='correct',size=20);self.assertEqual(set(self.ids(correct)),{ids[0],ids[1]})
        new=self.start(selection_filter='new',size=2332);self.assertFalse(set(ids)&set(self.ids(new)))
        total=sum(t['question_count'] for t in self.topics());self.assertEqual(len(new['questions']),total-3)
        response,body=self.answer(mistakes,ids[2],True)
        for _ in range(3):self.assertEqual(self.client.post('/api/answers',headers=self.headers,json=body).json(),response.json())
        history=self.client.get('/api/me/history?categories=B').json();self.assertEqual(history['total'],5)
        self.assertEqual(history['items'][0]['run_type'],'random')
        topics=self.topics();self.assertEqual(sum(t['answered_unique'] for t in topics),3)
        self.assertEqual(sum(t['correct_answers'] for t in topics),3);self.assertEqual(sum(t['incorrect_answers'] for t in topics),2)
        self.assertEqual(sum(t['filter_counts']['mistakes'] for t in topics),2);self.assertEqual(sum(t['filter_counts']['correct'] for t in topics),3)
        other=self.client.get('/api/me/questions?categories=A&selection_filter=mistakes').json();self.assertEqual(other['total'],2)
        self.assertEqual(len(self.start(selection_filter='mistakes')['questions']),2)
    def test_empty_filters_and_post_finish_responses_never_create_attempts(self):
        for selection in ['mistakes','correct']:
            self.assertEqual(self.client.post('/api/runs',headers=self.headers,json={**request(),'selection_filter':selection}).status_code,409)
        run=self.start();self.client.post('/api/runs/'+run['id']+'/finish',headers=self.headers)
        q=run['questions'][0];ordinal=q['options'][0]['ordinal']
        response=self.client.post('/api/answers',headers=self.headers,json=dict(run_id=run['id'],attempt_id=str(uuid4()),question_id=q['id'],selected_ordinal=ordinal))
        self.assertEqual(response.status_code,409);self.assertEqual(self.client.get('/api/me/history?categories=B').json()['total'],0)
    def test_standard_run_fingerprint_still_accepts_pre_migration_request_retries(self):
        body={k:v for k,v in request().items() if k!='run_type'}
        run=self.client.post('/api/runs',headers=self.headers,json=body).json()
        old=RunRequest.model_validate(body).model_dump(mode='json',exclude={'run_type','search_query','search_match','search_sort','focus_question_id'})
        digest=hashlib.sha256(json.dumps(old,sort_keys=True).encode()).hexdigest()
        stored=self.db.execute('SELECT request_sha256,run_type FROM learning_run WHERE id=%s',(run['id'],)).fetchone()
        self.assertEqual(stored['request_sha256'],digest);self.assertEqual(stored['run_type'],'standard')
        self.assertEqual(self.client.post('/api/runs',headers=self.headers,json={**body,'run_type':'standard'}).json()['id'],run['id'])
