"""Backup restoration and conservative quotation repair, always rolled back."""
import copy
import json
import os
import sys
import unittest
from pathlib import Path

from backend.app.explanations import reference_code
from backend.tests.test_database_api import bank_snapshot

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'database/scripts'))
from question_rule_backup import backup, canonical, digest, rehearse
from question_rule_context import plan, apply, enclosing_headings


class ReferenceLabelTests(unittest.TestCase):
    def test_shared_sign_paragraph_does_not_inherit_a_neighbouring_sign_number(self):
        self.assertEqual(reference_code(33, None, 'Synthetic scope paragraph.', '3.45'), '')
        self.assertEqual(reference_code(33, '3.1', '3.1, 3.2 - synthetic exception;', '3.1'), '')
        self.assertEqual(reference_code(33, '4.7', '4.7 “Synthetic sign”.', '4.7'), '4.7')
        self.assertEqual(reference_code(34, None, 'Synthetic shared marking paragraph.', '1.1'), '')
        self.assertEqual(reference_code(34, '1.1', '1.1 Synthetic marking.', '1.1'), '1.1')
        self.assertEqual(reference_code(15, None, 'Synthetic subclause.', '15.9'), '15.9')
        self.assertEqual(reference_code(28, None, 'Synthetic scope footnote.', None), '')

    def test_mountain_scope_is_kept_for_complete_and_subordinate_clauses(self):
        blocks = [
            {'id': 1, 'locator': 'n787', 'section_number': 28, 'section_id': 28,
             'position': 1, 'kind': 'paragraph', 'number': None, 'body': 'Synthetic scope.'},
            {'id': 2, 'locator': 'n792', 'section_number': 28, 'section_id': 28,
             'position': 2, 'kind': 'clause', 'number': '28.3', 'body': 'Synthetic prohibition:'},
            {'id': 3, 'locator': 'n794', 'section_number': 28, 'section_id': 28,
             'position': 3, 'kind': 'paragraph', 'number': None, 'body': 'б) synthetic condition;'},
        ]
        self.assertEqual([b['locator'] for b in enclosing_headings(blocks[1], blocks)], ['n787'])
        self.assertEqual([b['locator'] for b in enclosing_headings(blocks[2], blocks)], ['n787', 'n792'])
        self.assertEqual(enclosing_headings(blocks[0], blocks), [])

    def test_overtaking_exception_keeps_its_exact_single_vehicle_definition(self):
        definition = {'locator': 'n2070', 'section_number': 33,
                      'body': 'Synthetic definition including a vehicle train.'}
        signs = [{'locator': locator, 'section_number': 33,
                  'body': 'Synthetic overtaking exception.'}
                 for locator in ('n2069', 'n2072')]
        for sign in signs:
            self.assertEqual(enclosing_headings(sign, signs + [definition]), [definition])


@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS') == '1', 'Requires owned local PostgreSQL')
class RuleAuditDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from local_postgres import ProjectPostgres
        cls.db = ProjectPostgres().connect()
        cls.before = bank_snapshot(cls.db)
        cls.db.execute('SET default_transaction_read_only=off')

    @classmethod
    def tearDownClass(cls):
        try:
            assert cls.before == bank_snapshot(cls.db), 'Audit test changed permanent data'
        finally:
            cls.db.close()

    def test_backup_json_roundtrip_restores_checksums_and_constraints_in_temporary_tables(self):
        bundle = json.loads(canonical(backup(self.db)))
        result = rehearse(self.db, bundle)
        self.assertTrue(result['passed'])
        self.assertFalse(result['live_tables_replaced'])
        self.assertEqual(result['tables']['question_rule_review']['restored_rows'],
                         bundle['tables']['question_rule_review']['row_count'])
        self.assertEqual(self.before, bank_snapshot(self.db))

    def test_restore_refuses_tampering_and_invalid_foreign_key_without_touching_live_data(self):
        bundle = json.loads(canonical(backup(self.db)))
        table = bundle['tables']['question_rule_review']
        table['rows'][0]['question_id'] = 9223372036854775806
        with self.assertRaisesRegex(ValueError, 'integrity'):
            rehearse(self.db, bundle)
        table['sha256'] = digest(table['rows'])
        import psycopg
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            rehearse(self.db, bundle)
        self.assertEqual(self.before, bank_snapshot(self.db))

    def missing_heading_plan(self):
        # Simulate only an incomplete correspondence in a rollback-only test.
        # Question/option/normative source tables are never modified.
        qid = self.db.execute("SELECT id FROM practice_question WHERE source_key='15:47'").fetchone()['id']
        self.db.execute('''DELETE FROM regulation_question WHERE question_id=%s
            AND block_id=(SELECT id FROM regulation_block WHERE locator='n576' AND revision_id=2)''', (qid,))
        bundle = plan(self.db)
        bundle['edits'] = [e for e in bundle['edits'] if e['question_id'] == qid]
        self.assertEqual(len(bundle['edits']), 1)
        return bundle

    def test_context_repair_preserves_original_targets_and_is_idempotent(self):
        with self.db.transaction(force_rollback=True):
            bundle = self.missing_heading_plan()
            original = bundle['edits'][0]['before_links']
            result = apply(self.db, bundle)
            self.assertEqual(result['corrected'], 1)
            self.assertEqual(result['added_context_links'], 1)
            self.assertEqual(apply(self.db, bundle)['unchanged'], 1)
            for link in original:
                actual = self.db.execute('''SELECT application_text,question_sha256,block_sha256,review_status
                    FROM regulation_question WHERE question_id=%s AND block_id=%s''',
                    (link['question_id'], link['block_id'])).fetchone()
                self.assertEqual(actual, {k: link[k] for k in actual})
        self.assertEqual(self.before, bank_snapshot(self.db))

    def test_context_repair_rejects_stale_plan_and_unrelated_target(self):
        with self.db.transaction(force_rollback=True):
            bundle = self.missing_heading_plan()
            stale = copy.deepcopy(bundle)
            stale['edits'][0]['before_review']['rationale'] += ' SYNTHETIC STALE'
            with self.assertRaisesRegex(ValueError, 'changed since'):
                apply(self.db, stale)
            unrelated = self.db.execute("SELECT id FROM regulation_block WHERE locator='n1360' AND revision_id=2").fetchone()['id']
            bundle['edits'][0]['ordered_block_ids'].append(unrelated)
            with self.assertRaisesRegex(ValueError, 'unrelated'):
                apply(self.db, bundle)
        self.assertEqual(self.before, bank_snapshot(self.db))


if __name__ == '__main__':
    unittest.main()
