import os,unittest
from fastapi.testclient import TestClient
from backend.app.main import create_app
from backend.app.config import Settings
from backend.tests.test_api import FakeRepository
from backend.tests import test_categories as category_tests


class ModeValidationTests(unittest.TestCase):
    def test_unknown_mode_is_rejected(self):
        with TestClient(create_app(Settings(_env_file=None),FakeRepository(None))) as client:
            for path in ['/api/topics','/api/categories','/api/questions?topic_id=11']:
                self.assertEqual(client.get(path,params={'mode':"practice; DROP TABLE question"}).status_code,422)
            self.assertEqual(client.post('/api/answers?mode=official',json={'question_id':7,'selected_ordinal':1}).status_code,422)


@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires local test DB')
class PracticeModeDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):category_tests.CategoryDatabaseTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):category_tests.CategoryDatabaseTests.tearDownClass.__func__(cls)
    params=category_tests.CategoryDatabaseTests.params
    def test_external_questions_are_practice_only_and_never_leak_before_post(self):
        for key,ordinal in [('53:39',4),('54:24',1)]:
            row=self.db.execute('SELECT id,topic_id FROM admitted_external_practice WHERE source_key=%s',(key,)).fetchone()
            self.assertIsNotNone(row)
            for codes in [['D'],['D1'],['A','D','DE']]:
                params=self.params(codes)+[('topic_id',row['topic_id']),('page_size',100)]
                response=self.client.get('/api/questions',params=params)
                self.assertEqual(response.status_code,200)
                question=next(q for q in response.json()['items'] if q['source_key']==key)
                for word in ['correct_ordinal','is_correct','answer_evidence']:self.assertNotIn(word,response.text)
                answer=self.client.post('/api/answers',params=self.params(codes),json={'question_id':question['id'],'selected_ordinal':ordinal})
                self.assertEqual(answer.status_code,200);self.assertTrue(answer.json()['is_correct']);self.assertEqual(answer.json()['correct_ordinal'],ordinal)
                wrong=self.client.post('/api/answers',params=self.params(codes),json={'question_id':question['id'],'selected_ordinal':2 if ordinal==1 else 1})
                self.assertFalse(wrong.json()['is_correct'])
                exam=self.client.get('/api/questions',params=params+[('mode','exam')]);self.assertNotIn(key,{q['source_key'] for q in exam.json()['items']})
                denied=self.client.post('/api/answers',params=self.params(codes)+[('mode','exam')],json={'question_id':row['id'],'selected_ordinal':ordinal})
                self.assertEqual(denied.status_code,404);self.assertNotIn('correct',denied.text)
            other=self.client.post('/api/answers?categories=B',json={'question_id':row['id'],'selected_ordinal':ordinal});self.assertEqual(other.status_code,404)
            evidence=self.db.execute('SELECT payload,verification,ready_for_use,question_id FROM bank_record_review WHERE source_key=%s',(key,)).fetchone()
            self.assertEqual(evidence['payload']['status'],'confirmed_external');self.assertEqual(evidence['verification']['answer']['review'],'verified_external')
            self.assertFalse(evidence['payload']['answer_evidence']['official_key_2025_verified']);self.assertFalse(evidence['ready_for_use']);self.assertIsNone(evidence['question_id'])
    def test_mode_counts_and_category_differences(self):
        for mode,total in [('practice',2332),('exam',2330)]:
            topics=self.client.get('/api/topics',params=self.params(self.codes)+[('mode',mode)]).json()
            self.assertEqual(len(topics),72);self.assertEqual(sum(t['question_count'] for t in topics),total)
        practice={c['code']:c for c in self.client.get('/api/categories').json()}
        exam={c['code']:c for c in self.client.get('/api/categories?mode=exam').json()}
        for code in self.codes:self.assertEqual(practice[code]['question_count']-exam[code]['question_count'],2 if code in ['D','D1'] else 0)


