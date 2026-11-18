"""Publication and authorization checks in the explicitly named disposable DB."""
import json,os,sys,unittest
from pathlib import Path
from uuid import uuid4
from fastapi.testclient import TestClient
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from review_publication_isolated import isolation,settings,DATABASE
from review_publication import OUT,apply_records,sha,EXPORT
from backend.app.main import create_app

@unittest.skipUnless(os.environ.get('PDR_RUN_REVIEW_PUBLICATION_TESTS')=='1','Requires disposable publication database')
class OwnerPublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db=isolation.connect();assert cls.db.info.dbname==DATABASE
        cls.plan=json.loads((OUT/'publication-plan.json').read_text(encoding='utf8'))
        cls.raw=json.loads(EXPORT.read_text(encoding='utf8'))['payload']['decisions']
    @classmethod
    def tearDownClass(cls):cls.db.close()
    def setUp(self):
        self.client=TestClient(create_app(settings()));self.client.__enter__()
        self.addCleanup(self.client.__exit__,None,None,None)
        self.headers={'X-CSRF-Token':self.client.get('/api/session').json()['csrf_token']}
    def start(self,ids):
        r=self.client.post('/api/runs',headers=self.headers,json={'request_id':str(uuid4()),'categories':['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T'],'size':len(ids),'question_ids':ids})
        self.assertEqual(r.status_code,200,r.text);return r.json()
    def answer(self,run,qid):
        r=self.client.post('/api/answers'+('?mode=exam' if run['mode']=='exam' else ''),headers=self.headers,
            json={'run_id':run['id'],'question_id':qid,'attempt_id':str(uuid4()),'selected_ordinal':1})
        self.assertEqual(r.status_code,200,r.text);return r
    def path(self,run,qid):return f"/api/runs/{run['id']}/questions/{qid}/explanation"
    def test_all_219_exact_user_texts_and_155_authorized_automatic_publications(self):
        self.assertEqual(len(self.plan['records']),374)
        raw={d['question_id']:d for d in self.raw}
        for row in self.plan['records']:
            saved=self.db.execute('SELECT * FROM question_explanation WHERE question_id=%s',(row['question_id'],)).fetchone()
            self.assertEqual(saved['explanation_text'],raw[row['question_id']]['final_explanation'])
            self.assertEqual(saved['evidence']['decision_file_sha256'],sha(EXPORT))
            self.assertIs(saved['evidence']['independent_expert_review'],False)
            if saved['evidence']['approval_kind']=='authorized_automatic_no_image':
                self.assertEqual(raw[row['question_id']]['status'],'unreviewed')
                self.assertFalse(self.db.execute('SELECT 1 FROM question_media WHERE question_id=%s',(row['question_id'],)).fetchone())
            if saved['explanation_type']=='medical':
                self.assertTrue(saved['expert_required']);self.assertIsNone(saved['expert_reviewed_by'])
                self.assertEqual(saved['review_status'],'editor_approved')
        blocked={r['question_id'] for r in json.loads(EXPORT.read_text(encoding='utf8'))['payload']['publication_blocks']}
        self.assertFalse(blocked & {r['question_id'] for r in self.plan['records']})
    def test_every_published_payload_is_the_exported_final_after_an_actual_answer(self):
        ids=[r['question_id'] for r in self.plan['records']];run=self.start(ids)
        self.assertEqual({q['id'] for q in run['questions']},set(ids))
        for row in self.plan['records']:
            qid=row['question_id'];path=self.path(run,qid)
            self.assertEqual(self.client.get(path).status_code,403)
            self.answer(run,qid);r=self.client.get(path)
            self.assertEqual(r.status_code,200,r.text);payload=r.json()
            self.assertEqual(payload['status'],'ready',row['source_key'])
            self.assertEqual(payload['external']['explanation_text'],row['explanation_text'],row['source_key'])
            for private in ('evidence','decision_file_sha256','expert_reviewed_by','publication_blocked'):
                self.assertNotIn(private,payload['external'])
    def test_repeat_import_is_a_noop(self):
        self.db.execute('SET default_transaction_read_only=off')
        before=self.db.execute("SELECT question_id,updated_at FROM question_explanation WHERE review_status='editor_approved' ORDER BY question_id").fetchall()
        with self.db.transaction(force_rollback=True):
            self.assertEqual(apply_records(self.db,self.plan)['counts'],{'unchanged':374})
            after=self.db.execute("SELECT question_id,updated_at FROM question_explanation WHERE review_status='editor_approved' ORDER BY question_id").fetchall()
            self.assertEqual(before,after)
    def test_owner_and_active_exam_gates_still_apply(self):
        qid=self.plan['records'][0]['question_id'];run=self.start([qid]);path=self.path(run,qid)
        self.answer(run,qid);self.assertEqual(self.client.get(path).status_code,200)
        with TestClient(create_app(settings())) as other:
            other.get('/api/session');self.assertEqual(other.get(path).status_code,404)
        self.client.post('/api/runs/'+run['id']+'/finish',headers=self.headers)
        exam=self.client.post('/api/exams',headers=self.headers,json={'request_id':str(uuid4()),'category':'B'})
        self.assertEqual(exam.status_code,200,exam.text);exam=exam.json()
        self.assertEqual(self.client.get(path).status_code,403)
        first=exam['questions'][0]['id'];r=self.answer(exam,first)
        self.assertNotIn('correct_ordinal',r.json());self.assertNotIn('correct_answer',r.json())
        self.assertEqual(self.client.get(self.path(exam,first)).status_code,403)
        self.assertEqual(self.client.post('/api/exams/'+exam['id']+'/finish',headers=self.headers).status_code,200)
        self.assertEqual(self.client.get(path).status_code,200)
    def test_modified_editorial_text_does_not_pass_its_manifest(self):
        row=next(r for r in self.plan['records'] if r['evidence']['approval_kind']=='authorized_automatic_no_image')
        qid=row['question_id'];run=self.start([qid]);self.answer(run,qid)
        self.db.execute('SET default_transaction_read_only=off')
        # A separate API connection cannot see our uncommitted test edit; exercise
        # the store on this rollback-only connection with an isolated content gate.
        from contextlib import contextmanager
        from backend.app.explanations import ExplanationStore
        class Pool:
            @contextmanager
            def connection(_):yield self.db
        store=ExplanationStore(type('Store',(),{'pool':Pool()})())
        store.authorize=lambda *args:None
        with self.db.transaction(force_rollback=True):
            self.db.execute("UPDATE question_explanation SET explanation_text=explanation_text||' modified' WHERE question_id=%s",(qid,))
            self.assertNotIn('external',store.read('isolated-content-check',run['id'],qid))
