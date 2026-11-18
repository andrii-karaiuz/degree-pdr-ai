"""External editorial content uses the existing ownership and exam gates."""
import hashlib,json,os,sys,unittest
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from copy import deepcopy
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from backend.app.main import create_app
from backend.app.config import Settings
from backend.app.explanations import ExplanationStore,external_publication_sha
from backend.tests import test_explanations as explanation_tests

class SourceURLTests(unittest.TestCase):
    def test_only_public_https_links_without_credentials_are_accepted(self):
        sys.path.insert(0,str(Path.cwd()/'database/scripts'))
        from external_explanations import safe_source_url
        self.assertEqual(safe_source_url('https://example.org/manual.pdf#page=2'),'https://example.org/manual.pdf#page=2')
        for value in ['javascript:alert(1)','http://example.org/','https://user:password@example.org/','https://127.0.0.1/x','https://example.org/a\nb']:
            with self.subTest(value=value),self.assertRaises(ValueError):safe_source_url(value)

@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires explicit local DB opt-in')
class ExternalExplanationDatabaseTests(unittest.TestCase):
    setUpClass=classmethod(explanation_tests.ExplanationDatabaseTests.setUpClass.__func__)
    tearDownClass=classmethod(explanation_tests.ExplanationDatabaseTests.tearDownClass.__func__)
    setUp=explanation_tests.ExplanationDatabaseTests.setUp
    close_exam=explanation_tests.ExplanationDatabaseTests.close_exam
    start=explanation_tests.ExplanationDatabaseTests.start
    answer=explanation_tests.ExplanationDatabaseTests.answer
    path=explanation_tests.ExplanationDatabaseTests.path
    def sample(self,status='verified'):
        return self.db.execute('''SELECT q.source_key,e.* FROM question_explanation e JOIN practice_question q ON q.id=e.question_id
            WHERE e.review_status=%s ORDER BY e.question_id LIMIT 1''',(status,)).fetchone()
    def test_owned_answer_is_required_and_only_verified_public_fields_are_returned(self):
        row=self.sample();self.assertIsNotNone(row);run=self.start(row['source_key']);path=self.path(run)
        self.assertEqual(self.client.get(path).status_code,403)
        with TestClient(create_app(Settings(pool_size=1,analytics_origin='test'))) as other:
            other.get('/api/session');self.assertEqual(other.get(path).status_code,404)
        self.answer(run);response=self.client.get(path);self.assertEqual(response.status_code,200)
        result=response.json();self.assertEqual(result['status'],'ready');self.assertEqual(result['rules'],[])
        self.assertEqual(result['external']['explanation_text'],row['explanation_text'])
        self.assertEqual(set(result['external']),{'explanation_type','explanation_text','source_title','source_url','source_section','source_date'})
        for field in ('correct_ordinal','is_correct','evidence','local_path','review_notes'):self.assertNotIn(field,response.text)
    def test_drafts_conflicts_and_medical_candidates_are_not_published(self):
        for status in ('candidate','source_conflict','no_source'):
            row=self.sample(status);self.assertIsNotNone(row);run=self.start(row['source_key']);self.answer(run)
            result=self.client.get(self.path(run)).json();self.assertEqual(result,{'question_id':row['question_id'],'status':'no_direct_rule','rules':[]})
            self.client.post('/api/runs/'+run['id']+'/finish',headers=self.headers)
        self.assertEqual(self.db.execute("SELECT count(*) n FROM question_explanation WHERE explanation_type='medical' AND review_status='verified'").fetchone()['n'],0)
    def test_source_or_explanation_tampering_is_hidden_without_mutating_the_bank(self):
        row=self.sample();run=self.start(row['source_key']);self.answer(run)
        self.db.execute('SET default_transaction_read_only=off')
        class Pool:
            @contextmanager
            def connection(pool):yield self.db
        store=ExplanationStore(type('Store',(),{'pool':Pool()})())
        # Pass the SQL length check to exercise the separate API manifest guard.
        for field,value in [('explanation_text','Synthetic altered content with a valid length but an invalid publication manifest.'),
                            ('source_url','https://example.org/tampered'),
                            ('evidence',Jsonb({**row['evidence'],'question_and_all_options_read':False}))]:
            with self.db.transaction(force_rollback=True):
                self.db.execute('UPDATE question_explanation SET '+field+'=%s WHERE question_id=%s',(value,row['question_id']))
                self.assertEqual(store.read(self.profile,run['id'],row['question_id'])['status'],'no_direct_rule')
    def test_active_exam_also_blocks_external_explanation_on_an_old_learning_run(self):
        row=self.sample();run=self.start(row['source_key']);self.answer(run);self.client.post('/api/runs/'+run['id']+'/finish',headers=self.headers)
        exam=self.client.post('/api/exams',headers=self.headers,json={'request_id':str(uuid4()),'category':'B'});self.assertEqual(exam.status_code,200)
        self.assertEqual(self.client.get(self.path(run)).status_code,403)
        self.assertEqual(self.client.post('/api/exams/'+exam.json()['id']+'/finish',headers=self.headers).status_code,200)
        self.assertEqual(self.client.get(self.path(run)).json()['status'],'ready')
    def test_publisher_requires_explicit_review_is_idempotent_and_preserves_pdr_status(self):
        from external_explanations import publish
        row=self.sample();qkey=row.pop('source_key');row.pop('updated_at')
        row=json.loads(json.dumps(row,default=str));bundle={'format':'pdr-external-explanations/1','records':[row]}
        self.db.execute('SET default_transaction_read_only=off')
        with self.db.transaction(force_rollback=True),self.assertRaises(ValueError):publish(self.db,bundle)
        with self.db.transaction(force_rollback=True):self.assertEqual(publish(self.db,bundle,True),{'unchanged':1})
        altered=deepcopy(bundle);altered['records'][0]['evidence']['source_sha256']='0'*64
        with self.db.transaction(force_rollback=True),self.assertRaises(ValueError):publish(self.db,altered,True)
        for patch in ({'source_key':'999:999'},{'evidence':{**row['evidence'],'question_and_all_options_read':False}}):
            altered=deepcopy(bundle);altered['records'][0].update(patch)
            with self.db.transaction(force_rollback=True),self.assertRaises(ValueError):publish(self.db,altered,True)
        self.assertEqual(self.db.execute('SELECT status FROM question_rule_review WHERE question_id=%s AND revision_id=2',(row['question_id'],)).fetchone()['status'],'no_direct_rule')
    def test_database_rejects_null_medical_expert_and_missing_source_title(self):
        import psycopg
        row=self.sample('candidate');self.db.execute('SET default_transaction_read_only=off')
        medical=self.db.execute("SELECT * FROM question_explanation WHERE explanation_type='medical' ORDER BY question_id LIMIT 1").fetchone()
        for identity,patch in [(medical['question_id'],"review_status='verified',reviewed_at=now(),expert_reviewed_by=NULL"),
                               (self.sample()['question_id'],"source_title=NULL"),
                               (self.sample()['question_id'],"explanation_text='too short'")]:
            with self.subTest(identity=identity),self.db.transaction(force_rollback=True),self.assertRaises(psycopg.errors.CheckViolation):
                self.db.execute('UPDATE question_explanation SET '+patch+' WHERE question_id=%s',(identity,))

    def test_external_backup_roundtrip_checks_rows_and_constraints_without_live_restore(self):
        from question_rule_backup import backup,rehearse
        saved=json.loads(json.dumps(backup(self.db,include_external=True),default=str))
        self.assertIn('question_explanation',saved['tables'])
        expected=saved['tables']['question_explanation']['row_count']
        self.assertGreater(expected,0)
        self.db.execute('SET default_transaction_read_only=off')
        result=rehearse(self.db,saved)
        self.assertFalse(result['live_tables_replaced'])
        self.assertEqual(result['tables']['question_explanation']['restored_rows'],expected)
        self.assertTrue(result['tables']['question_explanation']['check_unique_and_foreign_keys_passed'])

if __name__=='__main__':unittest.main()
