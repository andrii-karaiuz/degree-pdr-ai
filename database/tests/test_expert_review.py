"""Synthetic transport tests and rollback-only imports in a named restore DB.

Never writes to degree_pdr_ai. Editorial approvals below are SYNTHETIC fixtures,
not actual expert confirmations and not published explanations.
"""
import copy
import csv
import io
import json
import os
import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'database/scripts')]
import expert_review as review
from local_postgres import ProjectPostgres
from verify_full_backup import restore_name


def csv_text(rows):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, review.FIELDS, delimiter=';')
    writer.writeheader(); writer.writerows(rows)
    return stream.getvalue()


def blank(row):
    return review.readonly_cells(row) | {k: '' for k in review.EDITABLE}


class RegistryFormatTests(unittest.TestCase):
    def setUp(self):
        self.row = {'question': {'id': 1, 'source_key': 'synthetic:1', 'body': '=SYNTHETIC TEST;\nnot a real question',
            'options': [{'ordinal': 1, 'body': 'Synthetic option only', 'is_correct': True}], 'sha256': 'a' * 64},
            'images': [], 'queue': 'external_no_source', 'risk': None, 'reason': 'Synthetic missing source',
            'proposed_explanation': '', 'sources': [], 'state_sha256': 'b' * 64}
        self.registry = {'records': [self.row]}

    def test_csv_round_trip_multiline_bom_and_formula_escaping(self):
        row = blank(self.row)
        self.assertTrue(row['question_text'].startswith("'="))
        self.assertEqual(review.parse_decisions('\ufeff' + csv_text([row]), self.registry), [])

    def test_rejects_modified_text_key_hash_and_duplicate_or_missing_rows(self):
        for key in ['question_text', 'saved_correct_option', 'question_sha256', 'state_sha256']:
            row = blank(self.row); row[key] += 'changed'
            with self.assertRaises(ValueError): review.parse_decisions(csv_text([row]), self.registry)
        for rows in [[], [blank(self.row), blank(self.row)]]:
            with self.assertRaises(ValueError): review.parse_decisions(csv_text(rows), self.registry)

    def test_rejects_unknown_decision_and_unselected_edits(self):
        row = blank(self.row); row['expert_decision'] = 'auto_publish'
        with self.assertRaises(ValueError): review.parse_decisions(csv_text([row]), self.registry)
        row['expert_decision'] = ''; row['expert_notes'] = 'Synthetic note'
        with self.assertRaises(ValueError): review.parse_decisions(csv_text([row]), self.registry)

    def test_private_paths_and_restore_names_cannot_target_live_data(self):
        for value in ['README.md', 'database/generated/../../backend/.env']:
            with self.assertRaises(ValueError): review.local_file(value)
        for value in ['degree_pdr_ai', 'postgres', 'degree_pdr_restore_existing', 'degree_pdr_restore_20261114_000000_deadbeef;DROP DATABASE x']:
            with self.assertRaises(ValueError): restore_name(value)

    def test_confirmation_is_explicit_and_bound_to_exact_files(self):
        for confirmation in [{}, {'format': 'pdr-expert-confirmation/1', 'confirmed': False},
            {'format': 'pdr-expert-confirmation/1', 'confirmed': True, 'registry_sha256': 'wrong'}]:
            with self.assertRaises(ValueError): review.check_confirmation(confirmation, 'a' * 64, 'b' * 64)

    def test_naive_or_future_review_time_is_rejected(self):
        for value in ['2026-11-14T12:00:00', '9999-01-01T00:00:00+00:00']:
            with self.assertRaises(ValueError): review.confirmed_time(value)


@unittest.skipUnless(os.environ.get('PDR_EXPERT_RESTORE_DB'), 'Requires a uniquely named isolated restore database')
class IsolatedExpertImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg.rows import dict_row
        project = ProjectPostgres(); project.identity()
        name = restore_name(os.environ['PDR_EXPERT_RESTORE_DB'])
        cls.c = psycopg.connect(**{**project.connection_args(admin=True), 'dbname': name},
                               autocommit=True, row_factory=dict_row)
        assert cls.c.execute('SELECT current_database() AS db').fetchone()['db'] == name
        cls.c.execute('SET default_transaction_read_only=off')
        cls.c.execute("SET statement_timeout='15000ms'")
        cls.c.execute("SET lock_timeout='5000ms'")
        registry_path = review.local_file(os.environ.get('PDR_EXPERT_REGISTRY',
            'database/generated/expert-review/20261114/teacher/registry.json'))
        cls.registry = json.loads(registry_path.read_text(encoding='utf8'))
        cls.before = cls.protected()
        cls.folder = ROOT / 'database/generated/expert-review-tests' / uuid.uuid4().hex
        cls.folder.mkdir(parents=True)
        cls.evidence = cls.folder / 'synthetic-confirmation.txt'
        cls.evidence.write_text('SYNTHETIC TEST ONLY; NOT A REAL EXPERT APPROVAL; rollback-only isolated DB.', encoding='utf8')

    @classmethod
    def protected(cls):
        return {t: review.digest(cls.c.execute('SELECT * FROM ' + t).fetchall()) for t in
            ['question_rule_review', 'regulation_question', 'question_explanation', 'question', 'answer_option',
             'anonymous_profile', 'learning_attempt', 'learning_bookmark', 'exam_attempt', 'regulation_progress']}

    @classmethod
    def tearDownClass(cls):
        try:
            assert cls.protected() == cls.before, 'Isolated rollback test changed persistent rows'
        finally: cls.c.close()

    def fixture(self, queue='pdr_candidate', medical=False):
        original = next(r for r in self.registry['records'] if r['queue'] == queue and
            (queue == 'pdr_candidate' and r['sources'] or queue != 'pdr_candidate' and
             (r['state']['external']['explanation_type'] == 'medical') == medical and
             r['state']['external']['evidence'].get('source_local_path')))
        row = blank(original)
        row.update(expert_decision='approve_pdr' if queue == 'pdr_candidate' else 'approve_external',
            expert_name='SYNTHETIC EXPERT TEST ONLY', expert_notes='SYNTHETIC transport fixture, not an actual expert decision; rolled back.',
            all_options_reviewed='yes', images_reviewed='yes', key_matches='yes', conflict_resolved='yes')
        if queue == 'pdr_candidate':
            row['approved_rules_json'] = json.dumps([{'locator': s['locator'], 'block_sha256': s['block_sha256'],
                'application_text': 'SYNTHETIC APPLICATION TEST ONLY; never published to live database.'} for s in original['sources']])
        else:
            old = original['state']['external']
            row.update(approved_explanation='SYNTHETIC EXPLANATION TEST ONLY; validates transport, not the real answer.',
                approved_source_local_path=old['evidence']['source_local_path'],
                approved_source_sha256=old['evidence']['source_sha256'],
                support_rationale='SYNTHETIC source rationale, only in a rolled-back isolated test.')
        confirmation = {'format': 'pdr-expert-confirmation/1', 'confirmed': True,
            'registry_sha256': 'a' * 64, 'decisions_sha256': 'b' * 64, 'expert_name': row['expert_name'],
            'qualification': 'SYNTHETIC TEST QUALIFICATION', 'scopes': ['driving_instruction'],
            'confirmed_at': datetime.now(timezone.utc).isoformat(),
            'confirmation_note': 'SYNTHETIC TEST ONLY; no real expert approved or published this content.',
            'evidence_local_path': str(self.evidence), 'evidence_sha256': review.file_sha(self.evidence)}
        return original, row, confirmation

    def run_import(self, pairs, confirmation):
        return review.import_decisions(self.c, self.registry, pairs, confirmation, 'a' * 64, 'b' * 64)

    def test_untouched_registry_has_no_decisions_or_writes(self):
        with self.c.transaction(force_rollback=True):
            self.assertEqual(self.run_import([], None)['published'], 0)
        self.assertEqual(self.protected(), self.before)

    def test_pdr_import_is_reviewed_and_replay_does_not_duplicate_links(self):
        original, row, confirmation = self.fixture()
        with self.c.transaction(force_rollback=True):
            self.assertEqual(self.run_import([(original, row)], confirmation)['published'], 1)
            before = review.current_state(self.c, original['question']['id'], self.registry['revision']['id'])
            self.assertEqual(before['pdr']['status'], 'verified')
            self.assertEqual(self.run_import([(original, row)], confirmation)['unchanged'], 1)
            self.assertEqual(before, review.current_state(self.c, original['question']['id'], self.registry['revision']['id']))

    def test_external_import_preserves_no_direct_rule_and_records_expert_proof(self):
        original, row, confirmation = self.fixture('external_candidate')
        with self.c.transaction(force_rollback=True):
            self.assertEqual(self.run_import([(original, row)], confirmation)['published'], 1)
            after = review.current_state(self.c, original['question']['id'], self.registry['revision']['id'])
            self.assertEqual(after['pdr'], original['state']['pdr'])
            self.assertEqual(after['external']['review_status'], 'verified')
            self.assertEqual(after['external']['expert_reviewed_by'], confirmation['expert_name'])

    def test_medical_approval_requires_medical_qualification(self):
        original, row, confirmation = self.fixture('external_candidate', medical=True)
        with self.assertRaisesRegex(ValueError, 'Medical expert'), self.c.transaction(force_rollback=True):
            self.run_import([(original, row)], confirmation)

    def test_medical_approval_with_documented_specialist_remains_no_direct_rule(self):
        original, row, confirmation = self.fixture('external_candidate', medical=True)
        confirmation['scopes'].append('medical')
        with self.c.transaction(force_rollback=True):
            self.assertEqual(self.run_import([(original, row)], confirmation)['published'], 1)
            after = review.current_state(self.c, original['question']['id'], self.registry['revision']['id'])
            self.assertEqual(after['pdr']['status'], 'no_direct_rule')
            self.assertEqual(after['external']['review_status'], 'verified')

    def test_existing_verified_cannot_be_replaced_using_fabricated_registry(self):
        _, row, confirmation = self.fixture()
        identity = self.c.execute("SELECT question_id FROM question_rule_review WHERE status='verified' AND revision_id=%s LIMIT 1",
                                 (self.registry['revision']['id'],)).fetchone()['question_id']
        state = review.current_state(self.c, identity, self.registry['revision']['id'])
        original = {'question':review.serial(review.question_snapshot(self.c,identity)), 'state':state,
                    'state_sha256':review.text_sha(review.canonical(state)), 'images':[], 'risk':None, 'queue':'pdr_candidate'}
        with self.assertRaisesRegex(ValueError, 'verified explanation'), self.c.transaction(force_rollback=True):
            self.run_import([(original,row)],confirmation)

    def test_conflict_cannot_be_published_without_documented_resolution(self):
        original, row, confirmation = self.fixture('external_source_conflict')
        row['conflict_resolved'] = ''
        with self.assertRaisesRegex(ValueError, 'conflict'), self.c.transaction(force_rollback=True):
            self.run_import([(original, row)], confirmation)

    def test_wrong_source_after_first_decision_rolls_back_entire_batch(self):
        first, one, confirmation = self.fixture()
        second, two, _ = self.fixture('external_candidate')
        two['approved_source_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'source snapshot'), self.c.transaction(force_rollback=True):
            self.run_import([(first, one), (second, two)], confirmation)
        self.assertEqual(self.protected(), self.before)

    def test_stale_state_and_edition_rejected(self):
        original, row, confirmation = self.fixture()
        stale = copy.deepcopy(original); stale['state_sha256'] = '0' * 64
        with self.assertRaises(ValueError), self.c.transaction(force_rollback=True):
            self.run_import([(stale, row)], confirmation)
        edition = copy.deepcopy(self.registry); edition['revision']['source_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'edition'), self.c.transaction(force_rollback=True):
            review.import_decisions(self.c, edition, [(original, row)], confirmation, 'a' * 64, 'b' * 64)

    def test_source_conflict_decision_stays_unpublished(self):
        original, row, confirmation = self.fixture('external_candidate')
        row['expert_decision'] = 'source_conflict'
        with self.c.transaction(force_rollback=True):
            self.assertEqual(self.run_import([(original, row)], confirmation)['published'], 0)
            after = review.current_state(self.c, original['question']['id'], self.registry['revision']['id'])
            self.assertEqual(after['external']['review_status'], 'source_conflict')
            self.assertEqual(after['pdr']['status'], 'no_direct_rule')


if __name__ == '__main__': unittest.main()
