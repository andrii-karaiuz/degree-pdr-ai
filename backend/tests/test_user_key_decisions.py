"""Authorized correction in a disposable database; existing grades remain frozen."""
import json,os,sys,unittest
from pathlib import Path
from uuid import uuid4
from fastapi.testclient import TestClient
from backend.app.main import create_app
from backend.app.explanations import question_snapshot


@unittest.skipUnless(os.environ.get('PDR_RUN_SEARCH_REVIEW_TESTS')=='1','Dedicated disposable DB only')
class UserKeyDecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'database/scripts'))
        from question_search_isolated import prepare,settings,isolation,DATABASE
        from resolve_user_key_decisions import apply_in
        prepare();cls.settings=settings();cls.connect=staticmethod(isolation.connect)
        with TestClient(create_app(cls.settings)) as client:
            csrf={'X-CSRF-Token':client.get('/api/session').json()['csrf_token']}
            cls.cookies=dict(client.cookies)
            with cls.connect() as c:old=[o['ordinal'] for o in question_snapshot(c,2270)['options'] if o['is_correct']]
            run=client.post('/api/runs',headers=csrf,json={'request_id':str(uuid4()),'categories':['BE'],
                'run_type':'search','search_query':'56:17','size':1}).json();cls.old_run=run['id']
            answer=client.post('/api/answers?categories=BE',headers=csrf,json={'run_id':run['id'],
                'attempt_id':str(uuid4()),'question_id':2270,'selected_ordinal':old[0]})
            assert answer.status_code==200,answer.text
            cls.old_answer=answer.json()
            with cls.connect() as c:
                c.execute('SET default_transaction_read_only=off')
                cls.result=apply_in(c,expected_database=DATABASE)

    def test_01_only_authorized_key_changes_and_personal_rows_stay_unchanged(self):
        if not self.result.get('already_applied'):
            self.assertTrue(self.result['other_answer_rows_unchanged']);self.assertTrue(self.result['immutable_guard_reenabled'])
            self.assertEqual(self.result['personal_before'],self.result['personal_after'])
        with self.connect() as c:
            a=question_snapshot(c,2181);b=question_snapshot(c,2270)
            self.assertEqual([o['ordinal'] for o in a['options'] if o['is_correct']],[3])
            self.assertEqual([o['ordinal'] for o in b['options'] if o['is_correct']],[1])
            payload=c.execute("SELECT payload FROM bank_record_review WHERE source_key='53:37'").fetchone()['payload']
            self.assertFalse(payload['official_key_2025_verified'])
            self.assertEqual(payload['answer_evidence']['source_discrepancy']['status'],'open')
            self.assertEqual(payload['answer_evidence']['source_discrepancy']['official_ordinal'],2)

    def test_02_historical_api_result_does_not_recompute_using_new_key(self):
        with TestClient(create_app(self.settings),cookies=self.cookies) as client:
            old=client.get('/api/runs/'+self.old_run).json()['answers'][0]
        self.assertEqual(old,self.old_answer)

    def test_03_new_answer_uses_one_and_exact_rule_explanation_after_answer_only(self):
        with TestClient(create_app(self.settings)) as client:
            csrf={'X-CSRF-Token':client.get('/api/session').json()['csrf_token']}
            run=client.post('/api/runs',headers=csrf,json={'request_id':str(uuid4()),'categories':['BE'],
                'run_type':'search','search_query':'56:17','size':1}).json()
            self.assertNotIn('correct_ordinal',json.dumps(run))
            path=f'/api/runs/{run["id"]}/questions/2270/explanation'
            self.assertEqual(client.get(path).status_code,403)
            result=client.post('/api/answers?categories=BE',headers=csrf,json={'run_id':run['id'],
                'attempt_id':str(uuid4()),'question_id':2270,'selected_ordinal':1})
            self.assertEqual(result.status_code,200,result.text);self.assertTrue(result.json()['is_correct'])
            self.assertEqual(result.json()['correct_ordinal'],1)
            explanation=client.get(path).json();self.assertEqual(explanation['status'],'ready')
            self.assertEqual([r['locator'] for r in explanation['rules']],['n645','n646','n648','n649'])
            self.assertIn('№1',explanation['rules'][0]['application_text'])

    def test_04_53_37_remains_three_without_fabricating_a_verified_explanation(self):
        with TestClient(create_app(self.settings)) as client:
            csrf={'X-CSRF-Token':client.get('/api/session').json()['csrf_token']}
            run=client.post('/api/runs',headers=csrf,json={'request_id':str(uuid4()),'categories':['D'],
                'run_type':'search','search_query':'53:37','size':1}).json()
            result=client.post('/api/answers?categories=D',headers=csrf,json={'run_id':run['id'],
                'attempt_id':str(uuid4()),'question_id':2181,'selected_ordinal':3})
            self.assertTrue(result.json()['is_correct']);self.assertEqual(result.json()['correct_ordinal'],3)
            explanation=client.get(f'/api/runs/{run["id"]}/questions/2181/explanation').json()
            self.assertNotEqual(explanation['status'],'ready')
