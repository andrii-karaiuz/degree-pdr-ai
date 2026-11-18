"""Only new anonymous test exams are written; no bank content is modified."""
import os,time,unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4
import psycopg
from psycopg.rows import dict_row
from fastapi.testclient import TestClient
from pydantic import ValidationError
from backend.app.main import create_app
from backend.app.config import Settings
from backend.app.models import ExamStartRequest
from backend.app.categories import VehicleCategory
from backend.app.exam_groups import group_for_topic,QUOTAS
from backend.tests.test_database_api import bank_snapshot


class ExamValidationTests(unittest.TestCase):
    def test_only_one_category_and_a_start_key_are_client_controlled(self):
        for extra in [dict(category=['A','B']),dict(category='invalid'),dict(size=20),dict(deadline_at='2099-01-01'),dict(status='passed'),dict(profile_id=str(uuid4()))]:
            body=dict(request_id=str(uuid4()),category='B');body.update(extra)
            with self.subTest(extra=extra),self.assertRaises(ValidationError):ExamStartRequest.model_validate(body)


@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires existing local test PostgreSQL')
class ExamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings=Settings();cls.db=psycopg.connect(**cls.settings.connection_kwargs(write=True),autocommit=True,row_factory=dict_row)
        assert (cls.db.info.host,cls.db.info.port,cls.db.info.dbname)==('127.0.0.1',55432,'degree_pdr_ai')
        cls.before=bank_snapshot(cls.db)
    @classmethod
    def tearDownClass(cls):
        try:assert cls.before==bank_snapshot(cls.db),'Bank tables changed'
        finally:cls.db.close()
    def setUp(self):
        self.client=TestClient(create_app(self.settings));self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.headers={'X-CSRF-Token':self.client.get('/api/session').json()['csrf_token']}
        self.addCleanup(self.close_active)
    def close_active(self):
        current=self.client.get('/api/exams/current').json()
        if current and current['exam']['status']=='active':self.client.post('/api/exams/'+current['id']+'/finish',headers=self.headers)
    def start(self,category='B',key=None):
        r=self.client.post('/api/exams',headers=self.headers,json={'request_id':key or str(uuid4()),'category':category})
        self.assertEqual(r.status_code,200,r.text);return r.json()
    def answer_body(self,exam,index,correct=True):
        q=exam['questions'][index]
        option=self.db.execute('SELECT ordinal FROM answer_option WHERE question_id=%s AND is_correct=%s ORDER BY ordinal LIMIT 1',(q['id'],correct)).fetchone()['ordinal']
        return {'run_id':exam['id'],'attempt_id':str(uuid4()),'question_id':q['id'],'selected_ordinal':option}
    def answer(self,exam,index,correct=True):
        body=self.answer_body(exam,index,correct);r=self.client.post('/api/answers?mode=exam&categories='+exam['exam']['category_code'],headers=self.headers,json=body)
        self.assertEqual(r.status_code,200,r.text);return r,body
    def get(self,exam):return self.client.get('/api/exams/'+exam['id']).json()
    def expire(self,exam):
        # Shift only this newly created test exam's server timestamps.
        self.db.execute("UPDATE learning_run SET started_at=clock_timestamp()-interval '20 minutes 1 second' WHERE id=%s",(exam['id'],))
        self.db.execute("UPDATE exam_attempt SET deadline_at=(SELECT started_at+interval '20 minutes' FROM learning_run WHERE id=%s) WHERE run_id=%s",(exam['id'],exam['id']))
    def test_all_fourteen_categories_have_exact_quota_unique_questions_and_no_external_keys(self):
        options=self.client.get('/api/exams/options').json();self.assertFalse(options['official_classifier_verified']);self.assertEqual(options['quotas'],QUOTAS)
        for category in VehicleCategory:
            with self.subTest(category=category):
                exam=self.start(category.value);self.assertEqual(len(exam['questions']),20);self.assertEqual(len({q['id'] for q in exam['questions']}),20)
                self.assertEqual(exam['category_codes'],[category.value]);self.assertEqual(exam['mode'],'exam');self.assertEqual(exam['answers'],[])
                self.assertFalse({'53:39','54:24'}&{q['source_key'] for q in exam['questions']})
                ids=[q['id'] for q in exam['questions']]
                rows=self.db.execute('SELECT t.code,t.title,q.id,question_matches_categories(q.id,%s::text[]) AS allowed FROM active_question q JOIN topic t ON t.id=q.topic_id WHERE q.id=ANY(%s)',([category.value],ids)).fetchall()
                self.assertTrue(all(r['allowed'] for r in rows));self.assertEqual(Counter(group_for_topic(r['code'],r['title']) for r in rows),Counter(QUOTAS))
                self.assertTrue(1190<=exam['exam']['remaining_seconds']<=1200)
                for field in ['correct_ordinal','is_correct','answer_evidence']:self.assertNotIn(field,str(exam))
                result=self.client.post('/api/exams/'+exam['id']+'/finish',headers=self.headers).json();self.assertEqual(result['exam']['status'],'failed');self.assertEqual(result['exam']['unanswered_count'],20)
    def test_idempotent_parallel_start_and_cookie_reopen_preserve_deadline_and_order(self):
        body={'request_id':str(uuid4()),'category':'B'}
        with ThreadPoolExecutor(max_workers=4) as workers:replies=list(workers.map(lambda _:self.client.post('/api/exams',headers=self.headers,json=body),range(4)))
        self.assertTrue(all(r.status_code==200 for r in replies));self.assertEqual(len({r.json()['id'] for r in replies}),1)
        exam=replies[0].json();self.assertTrue(all([q['id'] for q in r.json()['questions']]==[q['id'] for q in exam['questions']] for r in replies))
        self.assertEqual(self.client.post('/api/exams',headers=self.headers,json={'request_id':str(uuid4()),'category':'B'}).status_code,409)
        self.answer(exam,0);cookies=dict(self.client.cookies)
        with TestClient(create_app(self.settings),cookies=cookies) as reopened:
            current=reopened.get('/api/exams/current').json();self.assertEqual(current['id'],exam['id']);self.assertEqual(current['exam']['deadline_at'],exam['exam']['deadline_at']);self.assertEqual(len(current['answers']),1)
        self.assertEqual(self.client.post('/api/exams',headers=self.headers,json={**body,'category':'A'}).status_code,409)
    def test_third_error_is_atomic_and_late_or_forged_routes_cannot_add_answers(self):
        exam=self.start();saved=None
        for i in range(3):saved=self.answer(exam,i,False)
        end=self.get(exam);self.assertEqual(end['exam']['status'],'failed');self.assertEqual(end['exam']['finish_reason'],'third_error')
        self.assertEqual(end['exam']['incorrect_count'],3);self.assertEqual(end['exam']['unanswered_count'],17)
        r=self.client.post('/api/answers?mode=exam',headers=self.headers,json=self.answer_body(exam,3));self.assertEqual(r.status_code,409)
        self.assertEqual(self.client.post('/api/answers?mode=practice',headers=self.headers,json=self.answer_body(exam,3)).status_code,409)
        self.assertEqual(self.client.post('/api/answers?mode=exam',headers=self.headers,json=saved[1]).json(),saved[0].json())
        self.assertEqual(len(self.get(exam)['answers']),3);self.assertEqual(self.client.get('/api/me/history?categories=B').json()['total'],3)
        raw=self.client.get('/api/runs/'+exam['id']).json();self.assertIsNotNone(raw['finished_at']);self.assertEqual(len(raw['answers']),3)
    def test_concurrent_wrong_answers_stop_at_three_without_duplicate_attempts(self):
        exam=self.start();bodies=[self.answer_body(exam,i,False) for i in range(4)]
        with ThreadPoolExecutor(max_workers=4) as workers:responses=list(workers.map(lambda body:self.client.post('/api/answers?mode=exam',headers=self.headers,json=body),bodies))
        self.assertEqual(sorted(r.status_code for r in responses),[200,200,200,409]);self.assertEqual(self.get(exam)['exam']['incorrect_count'],3)
    def test_twenty_answers_with_two_errors_pass_and_retake_has_no_ten_day_limit(self):
        exam=self.start()
        for i in range(20):self.answer(exam,i,i>=2)
        result=self.get(exam);self.assertEqual(result['exam']['status'],'passed');self.assertEqual(result['exam']['correct_count'],18);self.assertEqual(result['exam']['unanswered_count'],0)
        ended=result['exam']['ended_at'];again=self.client.post('/api/exams/'+exam['id']+'/finish',headers=self.headers).json();self.assertEqual(again['exam']['ended_at'],ended)
        retry=self.start();self.assertNotEqual(retry['id'],exam['id'])
        self.assertEqual(len(self.client.get('/api/exams/history').json()),2)
        stats=self.client.get('/api/me/topics?categories=B').json();self.assertEqual(sum(t['answered_unique'] for t in stats),20);self.assertEqual(sum(t['incorrect_answers'] for t in stats),2)
    def test_timeout_answer_commits_failure_even_when_the_http_response_is_conflict(self):
        exam=self.start();self.expire(exam)
        response=self.client.post('/api/answers?mode=exam',headers=self.headers,json=self.answer_body(exam,0));self.assertEqual(response.status_code,409)
        stored=self.db.execute('SELECT * FROM exam_attempt WHERE run_id=%s',(exam['id'],)).fetchone();self.assertEqual(stored['status'],'failed');self.assertEqual(stored['finish_reason'],'timeout');self.assertEqual(stored['elapsed_seconds'],1200)
        result=self.get(exam);self.assertEqual(result['answers'],[]);self.assertEqual(result['exam']['ended_at'],result['exam']['deadline_at']);self.assertEqual(result['exam']['unanswered_count'],20)
    def test_expiry_worker_finishes_without_a_browser_request(self):
        exam=self.start();self.expire(exam);status='active'
        deadline=time.monotonic()+6
        while status=='active' and time.monotonic()<deadline:
            status=self.db.execute('SELECT status FROM exam_attempt WHERE run_id=%s',(exam['id'],)).fetchone()['status']
            time.sleep(.05)
        self.assertEqual(status,'failed')
    def test_voluntary_generic_finish_still_scores_exam_and_preserves_unanswered(self):
        exam=self.start();self.answer(exam,0)
        self.assertEqual(self.client.post('/api/runs/'+exam['id']+'/finish',headers=self.headers).status_code,200)
        result=self.get(exam);self.assertEqual(result['exam']['finish_reason'],'voluntary');self.assertEqual(result['exam']['status'],'failed');self.assertEqual(result['exam']['correct_count'],1);self.assertEqual(result['exam']['incorrect_count'],0);self.assertEqual(result['exam']['unanswered_count'],19)
    def test_cross_profile_and_unauthenticated_reads_or_writes_are_denied(self):
        exam=self.start()
        with TestClient(create_app(self.settings)) as other:
            self.assertEqual(other.get('/api/exams/'+exam['id']).status_code,401)
            csrf=other.get('/api/session').json()['csrf_token'];headers={'X-CSRF-Token':csrf}
            self.assertEqual(other.get('/api/exams/'+exam['id']).status_code,404);self.assertEqual(other.post('/api/exams/'+exam['id']+'/finish',headers=headers).status_code,404)
            self.assertEqual(other.get('/api/exams/history').json(),[])
        self.assertEqual(self.client.post('/api/exams',json={'request_id':str(uuid4()),'category':'B'}).status_code,403)
    def test_unmapped_or_insufficient_pools_never_fall_back_to_guessed_groups(self):
        with patch('backend.app.exams.group_for_topic',return_value=None):
            self.assertFalse(any(c['available'] for c in self.client.get('/api/exams/options').json()['categories']))
            self.assertEqual(self.client.post('/api/exams',headers=self.headers,json={'request_id':str(uuid4()),'category':'B'}).status_code,409)
