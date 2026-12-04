"""Real learning writes use fresh anonymous test profiles, never another user."""
import os,unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import psycopg
from psycopg.rows import dict_row
from fastapi.testclient import TestClient
from backend.app.main import create_app
from backend.app.config import Settings
from backend.app.identity import COOKIE
from backend.tests.test_database_api import snapshot

MUTABLE={'anonymous_profile','learning_run','learning_run_question','learning_attempt','learning_bookmark','exam_attempt','regulation_bookmark','regulation_progress','regulation_preference'}


@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires existing local test DB')
class LearningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings=Settings();cls.db=psycopg.connect(**cls.settings.connection_kwargs(),row_factory=dict_row,autocommit=True)
        assert (cls.db.info.host,cls.db.info.port,cls.db.info.dbname)==('127.0.0.1',55432,'degree_pdr_ai')
        cls.bank={k:v for k,v in snapshot(cls.db).items() if k not in MUTABLE}
        cls.question=cls.db.execute("SELECT id,topic_id FROM practice_question WHERE source_key='1:1'").fetchone()
        options=cls.db.execute('SELECT ordinal,is_correct FROM practice_answer_option WHERE question_id=%s',(cls.question['id'],)).fetchall()
        cls.correct=next(o['ordinal'] for o in options if o['is_correct']);cls.wrong=next(o['ordinal'] for o in options if not o['is_correct'])
    @classmethod
    def tearDownClass(cls):
        try:assert cls.bank=={k:v for k,v in snapshot(cls.db).items() if k not in MUTABLE},'Bank data changed'
        finally:cls.db.close()
    def setUp(self):
        self.client=TestClient(create_app(self.settings));self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.bootstrap=self.client.get('/api/session');self.assertEqual(self.bootstrap.status_code,200)
        self.headers={'X-CSRF-Token':self.bootstrap.json()['csrf_token']}
    def run_request(self,ids=None,**extra):
        return {'request_id':str(uuid4()),'topic_id':None,'question_ids':ids or [self.question['id']],'categories':['B'],'selection_filter':'all','size':len(ids) if ids else 1,**extra}
    def start(self,**kwargs):
        response=self.client.post('/api/runs',headers=self.headers,json=self.run_request(**kwargs));self.assertEqual(response.status_code,200,response.text);return response.json()
    def answer(self,run,ordinal=None,qid=None,attempt=None):
        body={'run_id':run['id'],'attempt_id':attempt or str(uuid4()),'question_id':qid or self.question['id'],'selected_ordinal':ordinal or self.correct,'elapsed_ms':125}
        return self.client.post('/api/answers',headers=self.headers,json=body),body
    def collection(self,filter,categories='B',**extra):
        r=self.client.get('/api/me/questions',params={'categories':categories,'selection_filter':filter,'page_size':100,**extra});self.assertEqual(r.status_code,200);return r.json()
    def test_cookie_is_server_generated_http_only_persistent_and_csrf_protected(self):
        cookie=self.bootstrap.headers['set-cookie'];self.assertIn('HttpOnly',cookie);self.assertIn('SameSite=strict',cookie);self.assertIn('Max-Age=31536000',cookie);self.assertIn('Path=/api',cookie)
        self.assertNotIn('profile_id',self.bootstrap.json());self.assertNotIn(self.client.cookies[COOKIE],self.bootstrap.text)
        for headers in [{},{'X-CSRF-Token':'forged'},{**self.headers,'Origin':'https://evil.example'}]:
            self.assertEqual(self.client.post('/api/runs',headers=headers,json=self.run_request()).status_code,403)
        self.assertEqual(self.client.get('/api/session',headers={'Origin':'https://evil.example'}).status_code,403)
        with TestClient(create_app(self.settings),base_url='https://testserver') as secure:
            self.assertIn('Secure',secure.get('/api/session').headers['set-cookie'])
    def test_atomic_answer_retries_and_repeated_runs(self):
        request=self.run_request();first=self.client.post('/api/runs',headers=self.headers,json=request).json();again=self.client.post('/api/runs',headers=self.headers,json=request).json();self.assertEqual(first['id'],again['id'])
        answer,body=self.answer(first);self.assertEqual(answer.status_code,200);self.assertTrue(answer.json()['history_saved']);self.assertTrue(answer.json()['is_correct'])
        self.assertEqual(self.client.post('/api/answers',headers=self.headers,json=body).json(),answer.json())
        fresh=dict(body,attempt_id=str(uuid4()));self.assertEqual(self.client.post('/api/answers',headers=self.headers,json=fresh).json(),answer.json())
        changed=dict(body,selected_ordinal=self.wrong);self.assertEqual(self.client.post('/api/answers',headers=self.headers,json=changed).status_code,409)
        second=self.start();r,_=self.answer(second,ordinal=self.wrong);self.assertEqual(r.status_code,200)
        self.assertEqual(self.client.get('/api/me/history?categories=B').json()['total'],2)
        conflict=dict(body,run_id=second['id']);self.assertEqual(self.client.post('/api/answers',headers=self.headers,json=conflict).status_code,409)
        finished=self.client.post('/api/runs/'+second['id']+'/finish',headers=self.headers);self.assertEqual(finished.status_code,200)
        self.assertEqual(self.client.post('/api/runs/'+second['id']+'/finish',headers=self.headers).status_code,200)
    def test_concurrent_duplicate_answers_commit_one_attempt(self):
        run=self.start();body={'run_id':run['id'],'attempt_id':str(uuid4()),'question_id':self.question['id'],'selected_ordinal':self.wrong}
        with ThreadPoolExecutor(max_workers=6) as workers:responses=list(workers.map(lambda _:self.client.post('/api/answers',headers=self.headers,json=body),range(6)))
        self.assertTrue(all(r.status_code==200 for r in responses));self.assertEqual(len({r.json()['answered_at'] for r in responses}),1)
        self.assertEqual(self.client.get('/api/me/history?categories=B').json()['total'],1)
    def test_invalid_answer_and_untrusted_identity_do_not_create_attempts(self):
        run=self.start();r,body=self.answer(run,ordinal=5);self.assertEqual(r.status_code,422)
        bad=dict(body,selected_ordinal=self.correct,profile_id=str(uuid4()));self.assertEqual(self.client.post('/api/answers',headers=self.headers,json=bad).status_code,422)
        bad=dict(body,question_id=9223372036854775807);self.assertEqual(self.client.post('/api/answers',headers=self.headers,json=bad).status_code,404)
        self.assertEqual(self.client.get('/api/me/history?categories=B').json()['total'],0)
        bare={'question_id':self.question['id'],'selected_ordinal':self.correct};self.assertEqual(self.client.post('/api/answers',headers=self.headers,json=bare).status_code,409)
    def test_filters_count_unique_questions_and_retain_earlier_mistakes(self):
        qid=self.question['id'];self.assertIn(qid,{q['id'] for q in self.collection('new')['items']})
        run=self.start();self.answer(run,self.wrong)
        self.assertEqual(self.collection('mistakes')['items'][0]['mistake_count'],1);self.assertNotIn(qid,{q['id'] for q in self.collection('correct')['items']})
        self.answer(self.start(),self.correct)
        self.assertIn(qid,{q['id'] for q in self.collection('correct')['items']});self.assertEqual(self.collection('mistakes')['items'][0]['mistake_count'],1)
        self.assertNotIn(qid,{q['id'] for q in self.collection('new')['items']})
        self.answer(self.start(),self.wrong);self.assertEqual(self.collection('mistakes')['items'][0]['mistake_count'],2)
        self.assertNotIn(qid,{q['id'] for q in self.collection('correct')['items']})
        topics=self.client.get('/api/me/topics?categories=B').json();topic=next(t for t in topics if t['id']==self.question['topic_id'])
        self.assertEqual(topic['answered_unique'],1);self.assertEqual(topic['correct_answers'],1);self.assertEqual(topic['incorrect_answers'],2)
        self.assertEqual(topic['correct_unique'],1)
        self.assertAlmostEqual(float(topic['progress_percent']),round(100/topic['question_count']))
        same=next(t for t in self.client.get('/api/me/topics?categories=A').json() if t['id']==topic['id']);self.assertEqual(same['answered_unique'],1);self.assertEqual(same['incorrect_answers'],2)
    def test_bookmarks_are_idempotent_and_scoped_to_identity(self):
        url=f'/api/bookmarks/{self.question["id"]}?categories=B'
        for _ in range(2):self.assertEqual(self.client.put(url,headers=self.headers).status_code,200)
        self.assertEqual(self.collection('saved')['total'],1);self.assertEqual(self.collection('saved',categories='A')['total'],1)
        with TestClient(create_app(self.settings)) as other:
            other.get('/api/session');self.assertEqual(other.get('/api/me/questions?selection_filter=saved&categories=B').json()['total'],0)
        for _ in range(2):self.assertEqual(self.client.delete(url,headers=self.headers).status_code,200)
        self.assertEqual(self.collection('saved')['total'],0)
    def test_cookie_reopen_and_cross_user_run_access(self):
        run=self.start();self.answer(run,self.wrong);cookies=dict(self.client.cookies)
        with TestClient(create_app(self.settings),cookies=cookies) as reopened:
            reopened.get('/api/session');self.assertEqual(reopened.get('/api/me/history?categories=B').json()['total'],1)
            self.assertEqual(reopened.get('/api/runs/'+run['id']).status_code,200)
        with TestClient(create_app(self.settings)) as other:
            csrf=other.get('/api/session').json()['csrf_token']
            self.assertEqual(other.get('/api/runs/'+run['id']).status_code,404)
            self.assertEqual(other.post('/api/answers',headers={'X-CSRF-Token':csrf},json={'run_id':run['id'],'attempt_id':str(uuid4()),'question_id':self.question['id'],'selected_ordinal':self.correct}).status_code,404)
        with TestClient(create_app(self.settings),cookies={COOKIE:str(uuid4())}) as forged:
            self.assertEqual(forged.get('/api/me/topics').status_code,401)
    def test_private_gets_reveal_no_correct_options_before_answer(self):
        run=self.start()
        for payload in [run,self.collection('all')]:
            encoded=str(payload);self.assertNotIn('correct_ordinal',encoded);self.assertNotIn('is_correct',encoded);self.assertNotIn('answer_evidence',encoded)
        self.assertEqual(run['answers'],[])
    def test_category_specific_history_is_hidden_then_restored(self):
        q=self.db.execute("SELECT id FROM practice_question WHERE source_key='44:1'").fetchone()['id']
        self.client.put(f'/api/bookmarks/{q}?categories=B',headers=self.headers)
        self.assertIn(q,{r['id'] for r in self.collection('saved')['items']})
        self.assertNotIn(q,{r['id'] for r in self.collection('saved',categories='A')['items']})
        self.assertIn(q,{r['id'] for r in self.collection('saved',categories='B')['items']})
    def test_mistake_pagination_counts_and_filtered_run_size(self):
        ids=[r['id'] for r in self.db.execute('SELECT id FROM practice_question WHERE topic_id=%s ORDER BY id LIMIT 23',(self.question['topic_id'],))]
        run=self.start(ids=ids)
        for qid in ids:
            wrong=self.db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND NOT is_correct ORDER BY ordinal LIMIT 1',(qid,)).fetchone()['ordinal']
            self.assertEqual(self.answer(run,wrong,qid)[0].status_code,200)
        seen=[]
        for page in range(1,5):
            response=self.collection('mistakes',page_size=7,page=page,topic_id=self.question['topic_id']);self.assertEqual(response['total'],23);self.assertEqual(response['total_pages'],4);seen.extend(q['id'] for q in response['items'])
        self.assertEqual(len(seen),len(set(seen)));self.assertEqual(set(ids),set(seen))
        retry=self.start(ids=ids[:2],selection_filter='mistakes');self.assertEqual(len(retry['questions']),2)
    def test_external_practice_records_are_supported_without_changing_their_evidence(self):
        q=self.db.execute("SELECT id FROM practice_question WHERE source_key='53:39'").fetchone()['id']
        run=self.start(ids=[q],categories=['D']);response,_=self.answer(run,4,q);self.assertEqual(response.status_code,200);self.assertTrue(response.json()['is_correct'])
        request=self.run_request(ids=[q],categories=['D'],mode='exam');self.assertEqual(self.client.post('/api/runs',headers=self.headers,json=request).status_code,409)
