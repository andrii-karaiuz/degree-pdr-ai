"""Study partitions preserve source identities and share existing learning data."""
import json,os,sys,unittest
from pathlib import Path
from uuid import uuid4
from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.main import create_app
from backend.tests.test_database_api import bank_snapshot

@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires the project local DB')
class StudySubtopicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(Path.cwd()/'database/scripts'))
        from local_postgres import ProjectPostgres
        cls.db=ProjectPostgres().connect();cls.before=bank_snapshot(cls.db)
        cls.children=cls.db.execute("SELECT t.* FROM topic t JOIN study_subtopic s ON s.topic_id=t.id ORDER BY t.code").fetchall()
        cls.parent=cls.db.execute("SELECT id FROM topic WHERE code='33'").fetchone()['id']
    @classmethod
    def tearDownClass(cls):
        try:assert cls.before==bank_snapshot(cls.db),'Partition tests changed bank/taxonomy'
        finally:cls.db.close()
    def setUp(self):
        self.client=TestClient(create_app(Settings(analytics_origin='test')));self.client.__enter__()
        self.addCleanup(self.client.__exit__,None,None,None)
        self.headers={'X-CSRF-Token':self.client.get('/api/session').json()['csrf_token']}
    def topics(self):return self.client.get('/api/me/topics?categories=B').json()
    def test_exact_partition_and_review_queue_without_lost_or_duplicate_questions(self):
        expected={'33.1':83,'33.2':28,'33.3':92,'33.4':30,'33.5':86,'33.6':6,'33.7':26,'33.8':6}
        topics=[t for t in self.topics() if t['code'].startswith('33.')]
        self.assertEqual({t['code']:t['question_count'] for t in topics},expected)
        seen=set()
        for t in topics:
            result=self.client.get('/api/questions',params={'topic_id':t['id'],'categories':'B','page_size':100}).json()
            self.assertEqual(result['total'],expected[t['code']])
            for q in result['items']:
                self.assertNotIn(q['id'],seen);seen.add(q['id']);self.assertEqual(q['topic_id'],t['id'])
                self.assertNotIn('correct_ordinal',q);self.assertTrue(q['source_key'].startswith('33:'))
        self.assertEqual(len(seen),357)
        queue={r['source_key'] for r in self.db.execute("SELECT q.source_key FROM question_study_topic st JOIN question q ON q.id=st.question_id WHERE st.status='needs_review'")}
        self.assertEqual(queue,{'33:111','33:126','33:314','33:315','33:327','33:329'})
    def test_source_parent_still_works_for_old_links_and_pinned_runs(self):
        result=self.client.get('/api/questions',params={'topic_id':self.parent,'categories':'B','page_size':100}).json()
        self.assertEqual(result['total'],357)
        self.assertEqual(self.db.execute('SELECT count(*) n FROM question WHERE topic_id=%s',(self.parent,)).fetchone()['n'],357)
        response=self.client.post('/api/runs',headers=self.headers,json={'request_id':str(uuid4()),'topic_id':self.parent,'categories':['B'],'size':2})
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(all(q['source_key'].startswith('33:') for q in response.json()['questions']))
        self.assertEqual(self.client.get('/api/runs/'+response.json()['id']).json()['questions'],response.json()['questions'])
    def test_progress_mistakes_bookmarks_and_filters_use_existing_question_id(self):
        child=self.children[0];t0=next(t for t in self.topics() if t['id']==child['id'])
        body={'request_id':str(uuid4()),'topic_id':child['id'],'categories':['B'],'size':1}
        run=self.client.post('/api/runs',headers=self.headers,json=body).json();q=run['questions'][0]
        saved=self.client.put('/api/bookmarks/'+str(q['id'])+'?categories=B',headers=self.headers)
        self.assertEqual(saved.status_code,200,saved.text)
        for correct in [False,True]:
            if correct:run=self.client.post('/api/runs',headers=self.headers,json={**body,'request_id':str(uuid4())}).json()
            ordinal=self.db.execute('SELECT ordinal FROM answer_option WHERE question_id=%s AND is_correct=%s ORDER BY ordinal LIMIT 1',(q['id'],correct)).fetchone()['ordinal']
            answer={'run_id':run['id'],'attempt_id':str(uuid4()),'question_id':q['id'],'selected_ordinal':ordinal}
            r=self.client.post('/api/answers',headers=self.headers,json=answer);self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(self.client.post('/api/answers',headers=self.headers,json=answer).json(),r.json())
        t=next(t for t in self.topics() if t['id']==child['id'])
        self.assertEqual(t['answered_unique'],t0['answered_unique']+1)
        self.assertEqual(t['filter_counts']['mistakes'],1);self.assertEqual(t['filter_counts']['correct'],1)
        self.assertEqual(t['filter_counts']['new'],t0['question_count']-1)
        self.assertEqual(t['correct_answers'],1);self.assertEqual(t['incorrect_answers'],1)
        for selection in ['mistakes','correct','saved']:
            result=self.client.get('/api/me/questions',params={'categories':'B','topic_id':child['id'],'selection_filter':selection}).json()
            self.assertEqual([r['id'] for r in result['items']],[q['id']])
        self.assertEqual(self.client.get('/api/me/history?categories=B').json()['total'],2)
        other=self.client.get('/api/me/topics?categories=A').json()
        self.assertEqual(next(t for t in other if t['id']==child['id'])['answered_unique'],1)
    def test_existing_eight_and_sixteen_source_names_and_membership_unchanged(self):
        expected={'8.1':84,'8.2':7,'16.1':34,'16.2':109}
        topics={t['code']:t for t in self.topics()}
        for code,n in expected.items():
            self.assertEqual(topics[code]['question_count'],n)
            source=self.db.execute('SELECT title FROM topic WHERE code=%s',(code,)).fetchone()
            self.assertEqual(topics[code]['title'],source['title'])
            self.assertFalse(self.db.execute('SELECT 1 FROM question_study_topic st JOIN question q ON q.id=st.question_id JOIN topic t ON t.id=q.topic_id WHERE t.code=%s',(code,)).fetchone())
    def test_classification_replay_is_idempotent_and_mismatch_rolls_back(self):
        from apply_study_subtopics import apply_partition
        manifest=json.loads(Path('database/generated/subtopics/classification.json').read_text(encoding='utf8'))
        self.db.execute('SET default_transaction_read_only=off')
        before=bank_snapshot(self.db)
        apply_partition(self.db,manifest);self.assertEqual(before,bank_snapshot(self.db))
        manifest['records'][0]['content_sha256']='0'*64
        with self.assertRaises(ValueError):apply_partition(self.db,manifest)
        self.assertEqual(before,bank_snapshot(self.db))

if __name__=='__main__':unittest.main()
