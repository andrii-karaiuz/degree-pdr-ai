"""No database access: prevent incomplete/stale audits from being called complete."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from report_full_semantic_audit import record_hash, validate_coverage


class SemanticAuditCoverageTests(unittest.TestCase):
    def fixture(self):
        q = {'source_key': '99:1', 'correct_ordinal': 1,
             'options': [{'ordinal': 1}, {'ordinal': 2}], 'images': []}
        d = {'source_key': q['source_key'], 'saved_key': 1, 'proposed_key': None,
             'status': 'matches_current_rule', 'all_options_read': True,
             'images_reviewed': False, 'independent_expert_confirmation': False,
             'basis': 'Individually authored evidence for a synthetic test question.',
             'question_record_sha256': record_hash(q)}
        return [q], {q['source_key']: d}

    def test_complete_matching_evidence_is_accepted(self):
        records, decisions = self.fixture()
        self.assertEqual(validate_coverage(records, decisions, 1), {'matches_current_rule': 1})

    def test_missing_decision_and_duplicate_question_fail_closed(self):
        records, decisions = self.fixture()
        with self.assertRaisesRegex(ValueError, 'Missing'):
            validate_coverage(records, {}, 1)
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            validate_coverage(records + copy.deepcopy(records), decisions, 2)

    def test_changed_question_or_unviewed_image_invalidates_review(self):
        records, decisions = self.fixture()
        records[0]['body'] = 'Content changed after review'
        with self.assertRaisesRegex(ValueError, 'Stale'):
            validate_coverage(records, decisions, 1)
        records, decisions = self.fixture()
        records[0]['images'] = [{'role': 'illustration'}]
        decisions['99:1']['question_record_sha256'] = record_hash(records[0])
        with self.assertRaisesRegex(ValueError, 'image review'):
            validate_coverage(records, decisions, 1)

    def test_unresolved_case_cannot_claim_confirmed_alternative(self):
        records, decisions = self.fixture()
        decisions['99:1'].update(status='requires_expert', proposed_key=2)
        with self.assertRaisesRegex(ValueError, 'Unconfirmed'):
            validate_coverage(records, decisions, 1)

    def test_noop_correction_and_fake_expert_approval_are_rejected(self):
        records, decisions = self.fixture()
        decisions['99:1'].update(status='confirmed_key_error', proposed_key=1)
        with self.assertRaisesRegex(ValueError, 'Invalid proposed'):
            validate_coverage(records, decisions, 1)
        records, decisions = self.fixture()
        decisions['99:1']['independent_expert_confirmation'] = True
        with self.assertRaisesRegex(ValueError, 'independent expert'):
            validate_coverage(records, decisions, 1)


if __name__ == '__main__':
    unittest.main()
