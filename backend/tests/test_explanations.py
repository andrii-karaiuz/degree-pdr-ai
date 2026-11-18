"""Owned-run explanation gates and reviewed data; no existing user is modified."""
import hashlib,json,os,sys,unittest
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.explanations import ExplanationStore,question_snapshot,text_sha
from backend.tests.test_database_api import bank_snapshot


@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires owned local PostgreSQL and reviewed pilot')
class ExplanationDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(Path.cwd()/'database/scripts'))
        from local_postgres import ProjectPostgres
        cls.db=ProjectPostgres().connect();cls.before=bank_snapshot(cls.db)
    @classmethod
    def tearDownClass(cls):
        try:assert cls.before==bank_snapshot(cls.db),'Bank or published evidence changed'
        finally:cls.db.close()
    def setUp(self):
        self.client=TestClient(create_app(Settings(pool_size=2,analytics_origin='test')))
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.headers={'X-CSRF-Token':self.client.get('/api/session').json()['csrf_token']}
        self.profile=self.db.execute('SELECT id FROM anonymous_profile WHERE token_sha256=%s',(hashlib.sha256(self.client.cookies.get('pdr_anonymous').encode()).hexdigest(),)).fetchone()['id']
        self.addCleanup(self.close_exam)
    def close_exam(self):
        current=self.client.get('/api/exams/current').json()
        if current:self.client.post('/api/exams/'+current['id']+'/finish',headers=self.headers)
    def start(self,key='1:2'):
        q=self.db.execute('SELECT id FROM practice_question WHERE source_key=%s',(key,)).fetchone()['id']
        # Explanation authorization is category-independent. Later editorial
        # batches may leave only C/D/T questions unclassified, so the dynamic
        # fixture must be eligible for every supported category.
        categories=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']
        r=self.client.post('/api/runs',headers=self.headers,json={'request_id':str(uuid4()),'categories':categories,'size':1,'question_ids':[q]})
        self.assertEqual(r.status_code,200,r.text);return r.json()
    def answer(self,run,index=0,correct=False):
        q=run['questions'][index]['id']
        ordinal=self.db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct=%s ORDER BY ordinal LIMIT 1',(q,correct)).fetchone()['ordinal']
        body={'run_id':run['id'],'attempt_id':str(uuid4()),'question_id':q,'selected_ordinal':ordinal}
        response=self.client.post('/api/answers'+('?mode=exam' if run['mode']=='exam' else ''),headers=self.headers,json=body)
        self.assertEqual(response.status_code,200,response.text);return response,body
    def path(self,run):return f"/api/runs/{run['id']}/questions/{run['questions'][0]['id']}/explanation"
    def test_preanswer_ownership_and_legacy_route_cannot_reveal_links(self):
        run=self.start();path=self.path(run);qid=run['questions'][0]['id']
        self.assertEqual(self.client.get(path).status_code,403)
        self.assertEqual(self.client.get(f"/api/theory/question-links/{qid}?run_id={run['id']}").status_code,403)
        with TestClient(create_app(Settings(pool_size=1))) as other:
            self.assertEqual(other.get(path).status_code,401)
            other.get('/api/session');self.assertEqual(other.get(path).status_code,404)
        self.answer(run)
        payload=self.client.get(path).json();self.assertEqual(payload['status'],'ready')
        self.assertEqual(payload['rules'][0]['point_code'],'1.10');self.assertEqual(payload['rules'][0]['locator'],'n1360')
        original=self.db.execute('SELECT body FROM regulation_block WHERE locator=%s AND revision_id=(SELECT id FROM regulation_revision WHERE is_current)',('n1360',)).fetchone()['body']
        self.assertEqual(payload['rules'][0]['body'],original)
        for key in ('correct_ordinal','correct_answer','is_correct'):self.assertNotIn(key,json.dumps(payload))
        self.assertEqual(self.client.get(f"/api/theory/question-links/{qid}?run_id={run['id']}").json(),payload['rules'])
    def test_candidate_no_direct_rule_and_unprocessed_questions_never_show_a_random_rule(self):
        cases=[('37:2','no_direct_rule')]
        # An explicitly reviewed candidate can legitimately become verified.
        # Keep this gate test tied to editorial state, not one historic source ID.
        pending=self.db.execute('''SELECT q.source_key FROM practice_question q
            JOIN question_rule_review v ON v.question_id=q.id JOIN regulation_revision r ON r.id=v.revision_id
            WHERE r.is_current AND v.status='candidate' ORDER BY q.id LIMIT 1''').fetchone()
        if pending:cases.append((pending['source_key'],'pending'))
        # Editorial batches legitimately classify formerly unprocessed questions.
        # Select that case by its actual state instead of freezing a source ID.
        unprocessed=self.db.execute('''SELECT q.source_key FROM practice_question q WHERE NOT EXISTS (
            SELECT 1 FROM question_rule_review r JOIN regulation_revision v ON v.id=r.revision_id
            WHERE r.question_id=q.id AND v.is_current) ORDER BY q.id LIMIT 1''').fetchone()
        if unprocessed:cases.append((unprocessed['source_key'],'pending'))
        for key,expected in cases:
            with self.subTest(question=key):
                run=self.start(key);self.answer(run);payload=self.client.get(self.path(run)).json()
                self.assertEqual(payload['status'],expected);self.assertEqual(payload['rules'],[])
    def test_all_verified_links_match_question_options_key_images_revision_and_block_hashes(self):
        reviews=self.db.execute("SELECT * FROM question_rule_review WHERE status='verified'").fetchall();self.assertGreaterEqual(len(reviews),47)
        for review in reviews:
            q=question_snapshot(self.db,review['question_id']);self.assertEqual(q['sha256'],review['question_sha256'])
            links=self.db.execute('SELECT m.*,b.body FROM regulation_question m JOIN regulation_block b ON b.id=m.block_id AND b.revision_id=m.revision_id WHERE m.question_id=%s AND m.revision_id=%s ORDER BY m.priority',(q['id'],review['revision_id'])).fetchall()
            self.assertTrue(links);self.assertEqual([x['priority'] for x in links],list(range(1,len(links)+1)))
            for link in links:
                self.assertEqual(link['review_status'],'verified');self.assertEqual(text_sha(link['body']),link['block_sha256']);self.assertEqual(link['question_sha256'],q['sha256']);self.assertIsNotNone(link['reviewed_at'])
            self.assertGreater(len(review['rationale']),25)
    def test_exam_post_get_retry_and_parallel_learning_never_reveal_the_key_before_finish(self):
        practice=self.start();self.answer(practice);self.client.post('/api/runs/'+practice['id']+'/finish',headers=self.headers)
        response=self.client.post('/api/exams',headers=self.headers,json={'request_id':str(uuid4()),'category':'B'});self.assertEqual(response.status_code,200)
        exam=response.json();saved,body=self.answer(exam)
        for endpoint in ('/api/exams/'+exam['id'],'/api/runs/'+exam['id'],'/api/runs/'+practice['id']):
            response=self.client.get(endpoint);self.assertEqual(response.status_code,200)
            self.assertNotIn('correct_ordinal',response.text);self.assertNotIn('correct_answer',response.text)
        self.assertNotIn('correct_ordinal',saved.text);self.assertNotIn('correct_answer',saved.text)
        replay=self.client.post('/api/answers?mode=exam',headers=self.headers,json=body);self.assertEqual(replay.json(),saved.json())
        self.assertEqual(self.client.get(self.path(exam)).status_code,403);self.assertEqual(self.client.get(self.path(practice)).status_code,403)
        self.assertEqual(self.client.post('/api/runs',headers=self.headers,json={'request_id':str(uuid4()),'categories':['B'],'size':1}).status_code,409)
        result=self.client.post('/api/exams/'+exam['id']+'/finish',headers=self.headers);self.assertEqual(result.status_code,200)
        self.assertIn('correct_ordinal',result.text);self.assertIn('correct_answer',result.text)
        self.assertEqual(self.client.get(self.path(exam)).status_code,200)
        self.assertEqual(self.client.get(self.path(practice)).json()['status'],'ready')
    def test_stale_proof_is_hidden_and_publisher_requires_review_and_validates_every_block(self):
        from question_rule_batches import propose,publish
        run=self.start();self.answer(run);qid=run['questions'][0]['id']
        self.db.execute('SET default_transaction_read_only=off')
        class Pool:
            @contextmanager
            def connection(pool):yield self.db
        store=ExplanationStore(type('Store',(),{'pool':Pool()})())
        with self.db.transaction(force_rollback=True):
            self.db.execute("UPDATE regulation_question SET block_sha256=%s WHERE question_id=%s",('0'*64,qid))
            self.assertEqual(store.read(self.profile,run['id'],qid)['status'],'pending')
        with self.db.transaction(force_rollback=True):
            self.db.execute("UPDATE regulation_question SET application_text=application_text||' SYNTHETIC TAMPER' WHERE question_id=%s",(qid,))
            self.assertEqual(store.read(self.profile,run['id'],qid)['status'],'pending')
        # New candidate row only in a rolled back transaction, no source bank edit.
        other=self.db.execute('''SELECT q.id FROM practice_question q WHERE NOT EXISTS (
            SELECT 1 FROM question_rule_review r JOIN regulation_revision v ON v.id=r.revision_id
            WHERE r.question_id=q.id AND v.is_current AND r.status!='candidate') ORDER BY q.id LIMIT 1''').fetchone()['id']
        proposal=propose(self.db,[other]);self.assertEqual(proposal['records'][0]['status'],'candidate')
        with self.db.transaction(force_rollback=True):self.assertEqual(publish(self.db,proposal),{'candidate':1})
        candidate=proposal['records'][0];candidate.update(status='verified',rationale='SYNTHETIC publication guard test only; never real evidence',reviewer='synthetic-test',images_reviewed=True)
        for link in candidate['links']:link['status']='verified'
        with self.db.transaction(force_rollback=True),self.assertRaises(ValueError):publish(self.db,proposal)
        candidate['links'][0]['block_sha256']='0'*64
        with self.db.transaction(force_rollback=True),self.assertRaises(ValueError):publish(self.db,proposal,True)

    def test_verified_explanations_cover_multiblock_image_and_later_topic_reviews(self):
        # Real editorial evidence, unlike a synthetic keyword-match fixture.
        # Check conditional and composite rules as well as simple definitions.
        expected={'1:4':['n1950','n1352'],'2:5':['n2079','n168','n2344'],
            '2:7':['n204','n206'],'3:7':['n233','n231'],'4:3':['n241'],'5:4':['n283','n280']}
        for key,locators in expected.items():
            with self.subTest(question=key):
                run=self.start(key);self.assertEqual(self.client.get(self.path(run)).status_code,403)
                self.answer(run);response=self.client.get(self.path(run))
                self.assertEqual(response.status_code,200);payload=response.json()
                self.assertEqual(payload['status'],'ready')
                self.assertEqual([r['locator'] for r in payload['rules']],locators)
                for rule in payload['rules']:
                    original=self.db.execute('SELECT body FROM regulation_block WHERE id=%s',(rule['block_id'],)).fetchone()['body']
                    self.assertEqual(rule['body'],original)
                    self.assertTrue(rule['source_url']);self.assertTrue(rule['edition_date'])
                self.client.post('/api/runs/'+run['id']+'/finish',headers=self.headers)

    def test_content_review_candidates_with_missing_conditions_remain_unpublished(self):
        for key in ('1:18','2:9','2:23','2:28','3:2','4:25'):
            with self.subTest(question=key):
                run=self.start(key);self.answer(run)
                self.assertEqual(self.client.get(self.path(run)).json(),
                    {'question_id':run['questions'][0]['id'],'status':'pending','rules':[]})
                self.client.post('/api/runs/'+run['id']+'/finish',headers=self.headers)

    def test_batch_003_context_repairs_and_audit_withholding_through_owned_api(self):
        for key,expected in {'8.1:39':'ready','15:47':'ready','21:9':'no_direct_rule',
                             '31:3':'ready','33:44':'ready','33:149':'pending','2:22':'pending'}.items():
            with self.subTest(question=key):
                run=self.start(key)
                self.assertEqual(self.client.get(self.path(run)).status_code,403)
                self.answer(run)
                value=self.client.get(self.path(run)).json()
                self.assertEqual(value['status'],expected)
                if expected=='ready':
                    self.assertTrue(value['rules'])
                    for rule in value['rules']:
                        original=self.db.execute('SELECT body FROM regulation_block WHERE id=%s',(rule['block_id'],)).fetchone()['body']
                        self.assertEqual(rule['body'],original)
                        if rule['locator'] in ('n2093','n2095','n2098'):
                            self.assertEqual(rule['point_code'],'')
                    if key=='15:47':self.assertEqual([r['locator'] for r in value['rules']],['n576','n577'])
                else:self.assertEqual(value['rules'],[])
                self.client.post('/api/runs/'+run['id']+'/finish',headers=self.headers)

if __name__=='__main__':unittest.main()
