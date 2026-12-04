"""School-note import/access tests against an explicitly named disposable DB."""
import copy
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT));sys.path.insert(0, str(ROOT / 'database/scripts'))
from author_note_publication import load_bundle, apply_notes, plan, published_view, table_fingerprints, OUT, write
from author_notes_isolated import connect, settings, DATABASE
from backend.app.main import create_app

CATEGORIES = ['A', 'A1', 'B', 'B1', 'BE', 'C', 'C1', 'CE', 'C1E', 'D', 'D1', 'DE', 'D1E', 'T']


@unittest.skipUnless(os.environ.get('PDR_RUN_AUTHOR_NOTE_ISOLATED') == '1', 'Explicit isolated school-note DB only')
class SchoolNotePublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = connect(write=True);assert cls.c.info.dbname == DATABASE != 'degree_pdr_ai'
        cls.bundle = load_bundle()
        cls.by_key = {row['source_key']: row for row in cls.bundle['decisions']}

    @classmethod
    def tearDownClass(cls):cls.c.close()

    def start(self, client, key):
        headers = {'X-CSRF-Token': client.get('/api/session').json()['csrf_token']}
        qid = self.by_key[key]['question_id']
        response = client.post('/api/runs', headers=headers, json={'request_id': str(uuid4()),
                              'categories': CATEGORIES, 'size': 1, 'question_ids': [qid]})
        self.assertEqual(response.status_code, 200, response.text)
        return headers, qid, response.json()

    def answer(self, client, headers, qid, run):
        value = client.post('/api/answers', headers=headers, json={'run_id': run['id'],
                            'attempt_id': str(uuid4()), 'question_id': qid, 'selected_ordinal': 1})
        self.assertEqual(value.status_code, 200, value.text)

    def test_exact_52_owner_texts_two_rejections_and_sources(self):
        for row in plan(self.c, self.bundle):
            note = row['payload'].get('author_note')
            if row['status'] == 'approved':
                self.assertEqual(note['text'], self.by_key[row['source_key']]['note_text'])
                self.assertTrue(note['source_url'].startswith('https://'))
            else:self.assertIsNone(note)

    def test_before_answer_hidden_after_answer_visible_for_both_storage_paths(self):
        with TestClient(create_app(settings())) as client:
            for key in ['4:14', '54:14', '55:4']:
                headers, qid, run = self.start(client, key)
                self.assertNotIn('author_note', run['questions'][0])
                self.assertFalse(any('is_correct' in option for option in run['questions'][0]['options']))
                path = f"/api/runs/{run['id']}/questions/{qid}/explanation"
                self.assertEqual(client.get(path).status_code, 403)
                self.answer(client, headers, qid, run)
                value = client.get(path)
                self.assertEqual(value.status_code, 200, value.text)
                self.assertEqual(value.json()['author_note']['text'], self.by_key[key]['note_text'])

    def test_rejected_notes_are_not_released_after_answer(self):
        with TestClient(create_app(settings())) as client:
            for key in ['16.2:101', '50:1']:
                headers, qid, run = self.start(client, key);self.answer(client, headers, qid, run)
                value = client.get(f"/api/runs/{run['id']}/questions/{qid}/explanation")
                self.assertEqual(value.status_code, 200, value.text)
                self.assertNotIn('author_note', value.json())

    def test_active_exam_blocks_notes_even_on_a_previously_answered_practice_question(self):
        with TestClient(create_app(settings())) as client:
            headers, qid, run = self.start(client, '54:14');self.answer(client, headers, qid, run)
            path = f"/api/runs/{run['id']}/questions/{qid}/explanation"
            self.assertIn('author_note', client.get(path).json())
            exam = client.post('/api/exams', headers=headers, json={'request_id': str(uuid4()), 'category': 'B'})
            self.assertEqual(exam.status_code, 200, exam.text)
            try:
                self.assertEqual(client.get(path).status_code, 403)
                exam_data = exam.json()
                first = exam_data['questions'][0]
                self.assertNotIn('author_note', first)
                self.assertFalse(any('is_correct' in option for option in first['options']))
                own_path = f"/api/runs/{exam_data['id']}/questions/{first['id']}/explanation"
                self.assertEqual(client.get(own_path).status_code, 403)
            finally:
                client.post('/api/exams/' + exam.json()['id'] + '/finish', headers=headers)
            self.assertIn('author_note', client.get(path).json())

    def test_other_profile_cannot_read_the_answered_note(self):
        with TestClient(create_app(settings())) as owner, TestClient(create_app(settings())) as other:
            headers, qid, run = self.start(owner, '54:14');self.answer(owner, headers, qid, run)
            other.get('/api/session')
            value = other.get(f"/api/runs/{run['id']}/questions/{qid}/explanation")
            self.assertEqual(value.status_code, 404)

    def test_repeat_import_makes_no_write_and_preserves_protected_data(self):
        with self.c.transaction():
            before = table_fingerprints(self.c)
            result = apply_notes(self.c, self.bundle)
            self.assertEqual(result, {'unchanged': 52, 'rejected_skipped': 2})
            self.assertEqual(before, table_fingerprints(self.c))

    def test_stale_question_fails_before_any_write(self):
        bundle = copy.deepcopy(self.bundle);bundle['decisions'][-1]['question_sha256'] = '0' * 64
        before = table_fingerprints(self.c)
        with self.assertRaises(ValueError), self.c.transaction():apply_notes(self.c, bundle)
        self.assertEqual(before, table_fingerprints(self.c))

    def test_post_write_validation_failure_rolls_back_every_imported_note(self):
        qid = self.by_key['54:14']['question_id']
        with self.c.transaction(force_rollback=True):
            row = self.c.execute('SELECT evidence FROM question_explanation WHERE question_id=%s', (qid,)).fetchone()
            evidence = copy.deepcopy(row['evidence']);evidence.pop('author_note')
            self.c.execute('UPDATE question_explanation SET evidence=%s WHERE question_id=%s', (Jsonb(evidence), qid))
            before = table_fingerprints(self.c);calls = 0
            def fail_during_postvalidation(c, identity):
                nonlocal calls
                calls += 1
                if calls > len(self.bundle['decisions']):raise ValueError('Synthetic post-write check failure')
                return published_view(c, identity)
            with patch('author_note_publication.published_view', side_effect=fail_during_postvalidation):
                with self.assertRaises(ValueError), self.c.transaction():apply_notes(self.c, self.bundle)
            self.assertEqual(before, table_fingerprints(self.c))

    def test_manual_final_note_text_is_used_verbatim_without_changing_main_text(self):
        bundle = copy.deepcopy(self.bundle);decision = next(r for r in bundle['decisions'] if r['source_key'] == '54:14')
        qid = decision['question_id'];decision['note_text'] = 'Редакторський текст.\n\nОкремий абзац.\n'
        with self.c.transaction(force_rollback=True):
            row = self.c.execute('SELECT evidence FROM question_explanation WHERE question_id=%s', (qid,)).fetchone()
            evidence = copy.deepcopy(row['evidence']);evidence.pop('author_note')
            self.c.execute('UPDATE question_explanation SET evidence=%s WHERE question_id=%s', (Jsonb(evidence), qid))
            before = table_fingerprints(self.c, omit_notes=True)
            apply_notes(self.c, bundle)
            self.assertEqual(published_view(self.c, qid)['author_note']['text'], decision['note_text'])
            self.assertEqual(before, table_fingerprints(self.c, omit_notes=True))

    def test_invalid_main_publication_proof_cannot_release_its_note(self):
        qid = self.by_key['54:14']['question_id']
        with self.c.transaction(force_rollback=True):
            row = self.c.execute('SELECT evidence FROM question_explanation WHERE question_id=%s', (qid,)).fetchone()
            evidence = copy.deepcopy(row['evidence']);evidence['explanation_sha256'] = '0' * 64
            self.c.execute('UPDATE question_explanation SET evidence=%s WHERE question_id=%s', (Jsonb(evidence), qid))
            self.assertNotIn('author_note', published_view(self.c, qid))


if __name__ == '__main__':
    run = unittest.main(exit=False)
    result = run.result
    passed = result.wasSuccessful() and result.testsRun == 10 and not result.skipped
    write(OUT / 'isolated-api-tests.json', {'passed': passed, 'tests': result.testsRun,
          'failures': len(result.failures), 'errors': len(result.errors), 'database': DATABASE,
          'decision_file_sha256': load_bundle()['decision_file_sha256']})
    raise SystemExit(0 if passed else 1)
