"""Scoped explanation images: real guards, rollback-only synthetic permissions."""
from contextlib import nullcontext
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from uuid import uuid4
from unittest.mock import patch

from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.explanations import ExplanationStore,explanation_router,question_snapshot,text_sha
from backend.app.explanation_illustrations import proof_sha
from backend.app.learning import RunNotFound


@unittest.skipUnless(os.getenv('PDR_RUN_DB_TESTS')=='1','Requires owned local PostgreSQL')
class ExplanationArtworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(Path.cwd()/'database/scripts'))
        from local_postgres import ProjectPostgres
        cls.db=ProjectPostgres().connect()

    @classmethod
    def tearDownClass(cls):cls.db.close()

    def setUp(self):
        self.client=TestClient(create_app(Settings(pool_size=2,analytics_origin='test')))
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.headers={'X-CSRF-Token':self.client.get('/api/session').json()['csrf_token']}
        self.profile=self.db.execute('SELECT id FROM anonymous_profile WHERE token_sha256=%s',
            (hashlib.sha256(self.client.cookies.get('pdr_anonymous').encode()).hexdigest(),)).fetchone()['id']
        self.q=self.db.execute('''SELECT DISTINCT q.question_id FROM regulation_question q
            JOIN question_rule_review r ON r.question_id=q.question_id AND r.revision_id=q.revision_id
            JOIN regulation_illustration i ON i.block_id=q.block_id AND i.status='approved'
            WHERE r.status='verified' AND q.review_status='verified' ORDER BY q.question_id LIMIT 1''').fetchone()['question_id']
        self.question=question_snapshot(self.db,self.q)
        response=self.client.post('/api/runs',headers=self.headers,json={'request_id':str(uuid4()),'size':1,
            'categories':['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T'],'question_ids':[self.q]})
        self.assertEqual(response.status_code,200,response.text);self.run=response.json()['id']
        class Pool:
            def connection(pool):return nullcontext(self.db)
        self.store=ExplanationStore(SimpleNamespace(pool=Pool()))
        app=FastAPI();app.include_router(explanation_router(lambda:self.profile,lambda:SimpleNamespace(pool=Pool())))
        self.scoped=TestClient(app);self.scoped.__enter__();self.addCleanup(self.scoped.__exit__,None,None,None)
        self.base=f'/api/runs/{self.run}/questions/{self.q}/explanation'

    def answer(self):
        ordinal=next(o['ordinal'] for o in self.question['options'] if o['is_correct'])
        response=self.client.post('/api/answers',headers=self.headers,json={'run_id':self.run,'attempt_id':str(uuid4()),'question_id':self.q,'selected_ordinal':ordinal})
        self.assertEqual(response.status_code,200,response.text)

    def fixture(self):
        """Only inside a forced rollback: never a real permission attestation."""
        review=self.db.execute("SELECT * FROM question_rule_review WHERE question_id=%s AND status='verified'",(self.q,)).fetchone()
        link=self.db.execute('''SELECT q.*,i.id AS artwork_id,i.sha256 AS artwork_sha FROM regulation_question q
            JOIN regulation_illustration i ON i.block_id=q.block_id AND i.status='approved'
            WHERE q.question_id=%s AND q.review_status='verified' ORDER BY q.priority,i.id LIMIT 1''',(self.q,)).fetchone()
        self.db.execute('''INSERT INTO explanation_artwork_permission(illustration_id,allowed,usage_scope,illustration_sha256,evidence)
            VALUES(%s,true,'test_explanations',%s,'SYNTHETIC TRANSPORT TEST ONLY: always rolled back, no actual grant')
            ON CONFLICT(illustration_id) DO UPDATE SET allowed=true,illustration_sha256=excluded.illustration_sha256''',(link['artwork_id'],link['artwork_sha']))
        # The fixture may coexist with a reviewed pilot selection: restore all
        # preexisting metadata by rolling this entire transaction back.
        self.db.execute('DELETE FROM explanation_illustration WHERE question_id=%s',(self.q,))
        selected=self.db.execute('''INSERT INTO explanation_illustration(question_id,revision_id,block_id,illustration_id,
            question_sha256,review_sha256,block_sha256,application_sha256,illustration_sha256,
            caption,rationale,review_status,stage,position,reviewed_by)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,'Synthetic fixture caption',
            'SYNTHETIC TRANSPORT TEST ONLY; no semantic approval and always rolled back','verified','pilot',1,'synthetic-test') RETURNING id''',
            (self.q,review['revision_id'],link['block_id'],link['artwork_id'],self.question['sha256'],proof_sha(review['evidence']),
             link['block_sha256'],text_sha(link['application_text']),link['artwork_sha'])).fetchone()['id']
        return selected,link

    def test_before_answer_and_wrong_owner_cannot_read_image_bytes(self):
        self.assertEqual(self.scoped.get(self.base+'/illustrations/9999999').status_code,403)
        with self.assertRaises(RunNotFound):self.store.read(uuid4(),self.run,self.q)

    def test_exact_selection_endpoint_cache_and_revocation(self):
        self.answer()
        with self.db.transaction(force_rollback=True):
            selected,link=self.fixture();payload=self.store.read(self.profile,self.run,self.q)
            self.assertEqual([i['id'] for i in payload['illustrations']],[selected])
            image=payload['illustrations'][0]
            self.assertNotIn('local_path',image);self.assertNotIn('rationale',image)
            response=self.scoped.get(image['url']);self.assertEqual(response.status_code,200)
            self.assertEqual(hashlib.sha256(response.content).hexdigest(),link['artwork_sha'])
            headers={'If-None-Match':response.headers['etag']}
            self.assertEqual(self.scoped.get(image['url'],headers=headers).status_code,304)
            self.db.execute('UPDATE explanation_artwork_permission SET illustration_sha256=%s WHERE illustration_id=%s',('0'*64,link['artwork_id']))
            self.assertEqual(self.store.read(self.profile,self.run,self.q)['illustrations'],[])
            self.assertEqual(self.scoped.get(image['url'],headers=headers).status_code,404)
            self.db.execute('UPDATE explanation_artwork_permission SET illustration_sha256=%s WHERE illustration_id=%s',(link['artwork_sha'],link['artwork_id']))
            self.db.execute('UPDATE explanation_artwork_permission SET allowed=false WHERE illustration_id=%s',(link['artwork_id'],))
            self.assertEqual(self.store.read(self.profile,self.run,self.q)['illustrations'],[])
            self.assertEqual(self.scoped.get(image['url'],headers=headers).status_code,404)

    def test_candidates_stale_review_and_duplicate_question_image_stay_hidden(self):
        self.answer()
        with self.db.transaction(force_rollback=True):
            selected,link=self.fixture()
            self.db.execute("UPDATE explanation_illustration SET review_status='candidate' WHERE id=%s",(selected,))
            self.assertEqual(self.store.read(self.profile,self.run,self.q)['illustrations'],[])
            self.db.execute("UPDATE explanation_illustration SET review_status='verified',review_sha256=%s WHERE id=%s",('0'*64,selected))
            self.assertEqual(self.store.read(self.profile,self.run,self.q)['illustrations'],[])
            review=self.db.execute('SELECT evidence FROM question_rule_review WHERE question_id=%s',(self.q,)).fetchone()
            self.db.execute('UPDATE explanation_illustration SET review_sha256=%s WHERE id=%s',(proof_sha(review['evidence']),selected))
            with patch('backend.app.explanations.question_snapshot',return_value={**self.question,'images':[{'sha256':link['artwork_sha']}]}):
                self.assertEqual(self.store.read(self.profile,self.run,self.q)['illustrations'],[])

    def test_active_exam_blocks_old_practice_image_even_with_cache_header(self):
        self.answer()
        response=self.client.post('/api/exams',headers=self.headers,json={'request_id':str(uuid4()),'category':'B'})
        self.assertEqual(response.status_code,200,response.text)
        try:
            self.assertEqual(self.scoped.get(self.base).status_code,403)
            self.assertEqual(self.scoped.get(self.base+'/illustrations/9999999',headers={'If-None-Match':'"known"'}).status_code,403)
            with self.db.transaction(force_rollback=True):
                selected,link=self.fixture()
                self.assertEqual(self.scoped.get(self.base+f'/illustrations/{selected}',headers={'If-None-Match':'"'+link['artwork_sha']+'"'}).status_code,403)
        finally:self.client.post('/api/exams/'+response.json()['id']+'/finish',headers=self.headers)
