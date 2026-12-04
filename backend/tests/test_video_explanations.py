"""Synthetic proof and authorization tests: no user records or DB writes."""
import copy
import hashlib
import os
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock,patch

from backend.app.video_explanations import hints_allowed, segment_sha
from backend.app.video_explanations import selected_videos


class VideoProofTests(unittest.TestCase):
    def test_all_13_course_lectures_can_be_selected_but_reviewed_walkthroughs_cannot(self):
        from backend.app.video_explanations import EDUCATIONAL_YOUTUBE_IDS
        self.assertEqual(len(EDUCATIONAL_YOUTUBE_IDS),13)
        for identity in EDUCATIONAL_YOUTUBE_IDS:
            self.row['youtube_id']=identity;self.row['segment_sha256']=segment_sha(self.row)
            self.assertEqual(len(self.read()),1,identity)
        for identity in ('-CiGBr0obCI','ALSfH0pr2dI','PgW2PEgoUnA','unknown1234'):
            self.row['youtube_id']=identity;self.row['segment_sha256']=segment_sha(self.row)
            self.assertEqual(self.read(),[],identity)

    def setUp(self):
        self.question = {'id': 7, 'sha256': 'a' * 64}
        self.rule = {'block_id': 21, 'body': 'SYNTHETIC normative fixture'}
        self.row = {'id': 31, 'video_id': 14, 'youtube_id': 'C2BBKodAOFw',
            'lecture_title': 'SYNTHETIC lecture', 'title': 'SYNTHETIC explanation',
            'summary': 'SYNTHETIC summary', 'start_seconds': 10, 'end_seconds': 20,
            'evidence': {'source_sha256': 'c' * 64},
            'question_sha256': self.question['sha256'],
            'question_evidence': {'method': 'manual', 'video_boundaries_checked': True,
                'question_and_all_options_read': True, 'question_images_checked': True,
                'rule_links': [{'block_id': 21, 'sha256': hashlib.sha256(self.rule['body'].encode()).hexdigest()}]}}
        self.row['segment_sha256'] = segment_sha(self.row)

    def read(self, rows=None):
        conn = Mock()
        conn.execute.return_value.fetchall.side_effect = [
            [self.row] if rows is None else rows, [{'block_id': 21}]]
        result = selected_videos(conn, self.question, [self.rule])
        sql = conn.execute.call_args_list[0].args[0]
        self.assertIn("q.review_status='verified'", sql)
        self.assertIn("s.review_status='verified'", sql)
        return result

    def test_exact_reviewed_link_exposes_only_public_fields(self):
        result = self.read()
        self.assertEqual(result[0]['start_seconds'], 10)
        self.assertNotIn('question_evidence', result[0])
        self.assertNotIn('question_sha256', result[0])

    def test_shared_rule_does_not_create_a_question_link(self):
        self.assertEqual(self.read([]), [])

    def test_changed_question_invalidates_link(self):
        self.question['sha256'] = 'b' * 64
        self.assertEqual(self.read(), [])

    def test_changed_boundary_invalidates_review(self):
        self.row['start_seconds'] = 11
        self.assertEqual(self.read(), [])

    def test_changed_normative_block_invalidates_link(self):
        self.rule['body'] += ' changed'
        self.assertEqual(self.read(), [])

    def test_unchecked_question_image_prevents_publication(self):
        self.row['question_evidence']['question_images_checked'] = False
        self.assertEqual(self.read(), [])

    def test_missing_source_hash_prevents_publication(self):
        self.row['evidence'] = {}
        self.row['segment_sha256'] = segment_sha(self.row)
        self.assertEqual(self.read(), [])

    def test_active_exam_hides_links_without_creating_profile(self):
        conn = Mock()
        pool = SimpleNamespace(connection=lambda: nullcontext(conn))
        conn.execute.return_value.fetchone.return_value = {'active': True}
        self.assertFalse(hints_allowed(pool, SimpleNamespace(cookies={'pdr_anonymous': 'synthetic'})))
        statement = conn.execute.call_args.args[0]
        self.assertIn("e.status='active'", statement)
        self.assertNotIn('INSERT', statement)

    def test_public_catalogue_does_not_create_a_profile(self):
        pool = Mock()
        self.assertTrue(hints_allowed(pool, SimpleNamespace(cookies={})))
        pool.connection.assert_not_called()

    def test_backend_rejects_direct_fragment_request_during_exam(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend.app.theory import theory_router,TheoryStore
        app=FastAPI()
        app.include_router(theory_router(lambda: None,lambda: None,
            lambda: SimpleNamespace(pool=Mock())))
        with patch('backend.app.video_explanations.hints_allowed',return_value=False), \
             patch.object(TheoryStore,'video') as video,TestClient(app) as client:
            response=client.get('/api/theory/videos/14?start=1112&end=1132')
            self.assertEqual(response.status_code,403)
            video.assert_not_called()


@unittest.skipUnless(os.getenv('PDR_RUN_DB_TESTS')=='1','Requires owned local PostgreSQL')
class VideoDatabaseGuardTests(unittest.TestCase):
    def test_real_authorization_and_exact_selection_all_roll_back(self):
        import sys
        from pathlib import Path
        from uuid import uuid4
        from fastapi import HTTPException
        from psycopg.types.json import Jsonb
        from backend.app.explanations import ExplanationStore,question_snapshot,text_sha
        sys.path.insert(0,str(Path.cwd()/'database/scripts'))
        from local_postgres import ProjectPostgres
        with ProjectPostgres().connect() as c:
            c.execute('SET default_transaction_read_only=off')
            with c.transaction(force_rollback=True):
                profile,run,request=uuid4(),uuid4(),uuid4()
                token='SYNTHETIC-ROLLBACK-VIDEO-'+str(profile)
                q=c.execute("SELECT id,release_id FROM practice_question WHERE source_key='13:7'").fetchone()
                c.execute("INSERT INTO anonymous_profile(id,token_sha256,expires_at) VALUES(%s,%s,now()+interval '1 day')",(profile,text_sha(token)))
                c.execute('''INSERT INTO learning_run(id,profile_id,request_id,request_sha256,release_id,
                    mode,category_codes,selection_filter,analytics_origin)
                    VALUES(%s,%s,%s,%s,%s,'practice',ARRAY['B'],'all','test')''',
                    (run,profile,request,'0'*64,q['release_id']))
                c.execute('INSERT INTO learning_run_question(run_id,position,question_id) VALUES(%s,1,%s)',(run,q['id']))
                pool=SimpleNamespace(connection=lambda:nullcontext(c))
                store=ExplanationStore(SimpleNamespace(pool=pool))
                with self.assertRaises(HTTPException) as caught:store._read(c,profile,run,q['id'])
                self.assertEqual(caught.exception.status_code,403)
                correct=c.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct',(q['id'],)).fetchone()['ordinal']
                c.execute('''INSERT INTO learning_attempt(profile_id,attempt_id,run_id,question_id,
                    selected_ordinal,correct_ordinal) VALUES(%s,%s,%s,%s,%s,%s)''',
                    (profile,uuid4(),run,q['id'],correct,correct))
                payload=store._read(c,profile,run,q['id'])
                self.assertEqual(payload['status'],'ready')
                video=c.execute('SELECT id,youtube_id FROM video_lecture WHERE youtube_id=%s',('C2BBKodAOFw',)).fetchone()
                segment=c.execute('''INSERT INTO video_segment(video_id,start_seconds,end_seconds,review_status,
                    evidence,title,summary) VALUES(%s,2,3,'verified',%s,'SYNTHETIC TEST','Rollback only') RETURNING *''',
                    (video['id'],Jsonb({'method':'manual','note':'SYNTHETIC NOT REAL REVIEW','source_sha256':'c'*64}))).fetchone()
                segment['youtube_id']=video['youtube_id']
                rules=payload['rules'];block=rules[0]
                c.execute('INSERT INTO regulation_video_segment(block_id,segment_id) VALUES(%s,%s)',(block['block_id'],segment['id']))
                # A shared rule alone must never add the synthetic clip.
                self.assertNotIn(segment['id'],[v['id'] for v in store._read(c,profile,run,q['id']).get('videos',[])])
                proof={'method':'manual','video_boundaries_checked':True,'question_and_all_options_read':True,
                    'question_images_checked':True,'rule_links':[{'block_id':block['block_id'],'sha256':text_sha(block['body'])}]}
                c.execute('''INSERT INTO question_video(question_id,segment_id,review_status,question_sha256,
                    segment_sha256,evidence,reviewed_at,reviewer_note) VALUES(%s,%s,'verified',%s,%s,%s,now(),'SYNTHETIC')''',
                    (q['id'],segment['id'],question_snapshot(c,q['id'])['sha256'],segment_sha(segment),Jsonb(proof)))
                self.assertIn(segment['id'],[v['id'] for v in store._read(c,profile,run,q['id'])['videos']])
                # Active exam in another run also blocks previous practice hints.
                c.execute('''INSERT INTO exam_attempt(run_id,profile_id,category_code,deadline_at,mapping_version)
                    VALUES(%s,%s,'B',now()+interval '20 minutes','SYNTHETIC')''',(run,profile))
                with self.assertRaises(HTTPException) as caught:store._read(c,profile,run,q['id'])
                self.assertEqual(caught.exception.status_code,403)
                self.assertFalse(hints_allowed(pool,SimpleNamespace(cookies={'pdr_anonymous':token})))
            self.assertIsNone(c.execute('SELECT id FROM anonymous_profile WHERE id=%s',(profile,)).fetchone())


if __name__ == '__main__':
    unittest.main()
