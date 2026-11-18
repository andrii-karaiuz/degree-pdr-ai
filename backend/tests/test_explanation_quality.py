"""Content and access regression checks against a disposable reference DB only."""
import copy
import json
import os
import sys
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from backend.app.explanations import ExplanationStore, question_snapshot, text_sha
from backend.app.main import create_app


@unittest.skipUnless(os.environ.get('PDR_RUN_QUALITY_ISOLATED')=='1','Explicit isolated reference DB only')
class ExplanationQualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(Path.cwd()/'database/scripts'))
        from hardest_ranking_isolated import connect, settings, DATABASE
        from improve_two_explanations import apply_content, audit
        cls.c=connect();cls.c.execute('SET default_transaction_read_only=off')
        assert cls.c.info.dbname==DATABASE=='degree_pdr_hardest_ranking_test'
        with cls.c.transaction():apply_content(cls.c)
        cls.content=audit(cls.c);cls.settings=staticmethod(settings)

    @classmethod
    def tearDownClass(cls):cls.c.close()

    def test_concrete_content_and_exact_links(self):
        store=ExplanationStore.__new__(ExplanationStore)
        for qid,key,points,phrases in [(274,'8.1:50',['11.12','8.7.4'],['починає перестроювання','Тінь','не є дорожньою розміткою']),
            (37,'1:17',['1.10','1.10','4.1'],['йдуть пішки поруч із мопедом','Вони не їдуть на мопеді','№1'])]:
            q=question_snapshot(self.c,qid);self.assertEqual(q['source_key'],key)
            value=store._read_existing(self.c,q,'isolated-content-audit')
            self.assertEqual(value['status'],'ready');self.assertNotIn('author_note',value)
            self.assertEqual([r['point_code'] for r in value['rules']],points)
            text='\n\n'.join(r['application_text'] for r in value['rules'])
            for phrase in phrases:self.assertIn(phrase,text)
            self.assertNotIn('**',text)

    def test_reapplication_preserves_keys_and_is_idempotent(self):
        from improve_two_explanations import apply_content
        from review_publication import fingerprints
        before=fingerprints(self.c)
        questions=[question_snapshot(self.c,i) for i in (37,274)]
        with self.c.transaction():apply_content(self.c)
        self.assertEqual(before,fingerprints(self.c))
        self.assertEqual(questions,[question_snapshot(self.c,i) for i in (37,274)])

    def start(self,client,headers,qid):
        response=client.post('/api/runs',headers=headers,json={'request_id':str(uuid4()),
            'categories':['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T'],
            'size':1,'question_ids':[qid]})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def test_after_answer_and_active_exam_gates(self):
        with TestClient(create_app(self.settings())) as client:
            headers={'X-CSRF-Token':client.get('/api/session').json()['csrf_token']}
            run=self.start(client,headers,274)
            path=f"/api/runs/{run['id']}/questions/274/explanation"
            self.assertEqual(client.get(path).status_code,403)
            answer=client.post('/api/answers',headers=headers,json={'run_id':run['id'],
                'attempt_id':str(uuid4()),'question_id':274,'selected_ordinal':1})
            self.assertEqual(answer.status_code,200,answer.text)
            self.assertEqual(answer.json()['correct_ordinal'],1)
            self.assertEqual(client.get(path).json()['status'],'ready')
            exam=client.post('/api/exams',headers=headers,json={'request_id':str(uuid4()),'category':'B'})
            self.assertEqual(exam.status_code,200,exam.text)
            try:self.assertEqual(client.get(path).status_code,403)
            finally:client.post('/api/exams/'+exam.json()['id']+'/finish',headers=headers)
            self.assertEqual(client.get(path).json()['status'],'ready')

    def test_checked_note_is_optional_and_unverified_explanation_cannot_release_it(self):
        store=ExplanationStore.__new__(ExplanationStore);q=question_snapshot(self.c,37)
        row=self.c.execute('SELECT * FROM question_rule_review WHERE question_id=37 AND revision_id=(SELECT id FROM regulation_revision WHERE is_current)').fetchone()
        original=store._read_existing(self.c,q,'isolated-note')
        basis=text_sha('\n\n'.join(r['application_text'] for r in original['rules']))
        evidence=copy.deepcopy(row['evidence'])
        evidence['author_note']={'status':'verified','kind':'test_inaccuracy','text':'Synthetic confirmed defect for testing only.',
            'source_title':'Synthetic checked source','source_url':'https://example.org/source',
            'reviewed_by':'synthetic','reviewed_at':'2026-11-18T12:00:00+02:00',
            'question_sha256':q['sha256'],'explanation_sha256':basis,
            'text_sha256':text_sha('Synthetic confirmed defect for testing only.')}
        with self.c.transaction(force_rollback=True):
            self.c.execute('UPDATE question_rule_review SET evidence=%s WHERE question_id=37 AND revision_id=%s',(Jsonb(evidence),row['revision_id']))
            self.assertIn('author_note',store._read_existing(self.c,q,'isolated-note'))
            self.c.execute("UPDATE question_rule_review SET status='candidate' WHERE question_id=37 AND revision_id=%s",(row['revision_id'],))
            value=store._read_existing(self.c,q,'isolated-note')
            self.assertEqual(value['status'],'pending');self.assertNotIn('author_note',value)
