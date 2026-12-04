"""Export validation is pure; it never connects to the working database."""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'database/scripts'))
from author_note_publication import UI, EXPORT, validate_export, canonical, text_sha


class AuthorNoteImportValidationTests(unittest.TestCase):
    def setUp(self):
        self.dataset = json.loads((UI / 'data.json').read_text(encoding='utf8'))
        self.envelope = json.loads(EXPORT.read_text(encoding='utf8'))

    def resign(self):self.envelope['sha256'] = text_sha(canonical(self.envelope['payload']))

    def test_real_owner_export_has_exact_52_approved_and_2_rejected(self):
        result = validate_export(self.dataset, self.envelope)
        self.assertEqual(result['counts'], {'approved': 52, 'rejected': 2})
        self.assertEqual({r['source_key'] for r in result['decisions'] if r['status'] == 'rejected'}, {'16.2:101', '50:1'})

    def test_manual_final_text_is_retained_including_newlines(self):
        row = self.envelope['payload']['decisions'][0]
        row['note_text'] = 'Моя погоджена примітка.\n\nДругий абзац.\n'
        self.resign()
        result = validate_export(self.dataset, self.envelope)
        self.assertEqual(result['decisions'][0]['note_text'], row['note_text'])

    def test_checksum_change_and_duplicate_or_missing_questions_fail(self):
        row = self.envelope['payload']['decisions'][0];row['note_text'] += ' Підміна.'
        with self.assertRaises(ValueError):validate_export(self.dataset, self.envelope)
        self.resign();validate_export(self.dataset, self.envelope)
        self.envelope['payload']['decisions'][0] = copy.deepcopy(self.envelope['payload']['decisions'][1]);self.resign()
        with self.assertRaises(ValueError):validate_export(self.dataset, self.envelope)
        self.envelope['payload']['decisions'].pop();self.resign()
        with self.assertRaises(ValueError):validate_export(self.dataset, self.envelope)

    def test_question_key_hash_or_basis_change_fails_even_with_valid_envelope_checksum(self):
        original = copy.deepcopy(self.envelope)
        for field in ('source_key', 'question_sha256', 'explanation_sha256', 'basis_sha256', 'proposed_note_sha256'):
            with self.subTest(field=field):
                self.envelope = copy.deepcopy(original)
                self.envelope['payload']['decisions'][0][field] = 'changed';self.resign()
                with self.assertRaises(ValueError):validate_export(self.dataset, self.envelope)

    def test_source_changes_are_rejected(self):
        source = next(iter(self.dataset['sources'].values()));source['url'] = 'https://example.org/replaced'
        with self.assertRaises(ValueError):validate_export(self.dataset, self.envelope)

    def test_empty_approved_note_and_timezone_free_approval_fail(self):
        row = self.envelope['payload']['decisions'][0];row['note_text'] = ' ';self.resign()
        with self.assertRaises(ValueError):validate_export(self.dataset, self.envelope)
        row['note_text'] = 'Власний текст';row['updated_at'] = '2026-11-21T10:00:00';self.resign()
        with self.assertRaises(ValueError):validate_export(self.dataset, self.envelope)

    def test_wrong_bank_edition_or_publication_claim_is_rejected(self):
        self.envelope['payload']['edition'] = 'wrong';self.resign()
        with self.assertRaises(ValueError):validate_export(self.dataset, self.envelope)
        self.envelope['payload']['edition'] = self.dataset['edition']
        self.envelope['payload']['published'] = True;self.resign()
        with self.assertRaises(ValueError):validate_export(self.dataset, self.envelope)


if __name__ == '__main__':unittest.main()
