"""Artificial opaque tokens test integrity only; these are NOT PDR questions."""
import copy
import importlib.util
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/import_official.py'
spec = importlib.util.spec_from_file_location('import_official', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        docs = {}
        for kind, text in [('questions', 'TOKEN_BODY TOKEN_A TOKEN_B'), ('answers', 'K001 2')]:
            path = self.base / f'{kind}.pdf'
            # Not a PDF: validation uses an inventory, not PDF parsing.
            path.write_text(text)
            docs[kind] = {'sha256': module.sha(path), 'path': str(path),
                          'pages': [{'text': text}], 'page_count': 1}
        self.inventory = {'edition': 'fixture', 'documents': docs}
        self.bundle = {
            'edition': 'fixture', 'scope': 'sample', 'expected_question_count': 1,
            'reviewer': 'fixture-only', 'reviewed_at': '2026-11-12T12:00:00+02:00',
            'document_hashes': {k: d['sha256'] for k, d in docs.items()},
            'topics': [{'code': 'T', 'title': 'TOKEN_TOPIC'}],
            'questions': [{'source_key': 'K001', 'body': 'TOKEN_BODY', 'topic_code': 'T',
                           'source_pages': [1], 'source_quote': 'TOKEN_BODY', 'reviewed': True,
                           'options': [{'ordinal': 1, 'body': 'TOKEN_A'}, {'ordinal': 2, 'body': 'TOKEN_B'}],
                           'categories_status': 'reviewed', 'categories': [],
                           'images_status': 'reviewed', 'expected_image_count': 0, 'images': []}],
            'answer_key': [{'source_key': 'K001', 'correct_ordinal': 2, 'source_pages': [1],
                            'source_quote': 'K001 2', 'reviewed': True}],
        }

    def report(self):
        return module.validate(self.bundle, self.inventory, self.base)

    def assertError(self, code):
        report = self.report()
        self.assertFalse(report['valid'])
        self.assertIn(code, [e['code'] for e in report['errors']])

    def test_valid_inventory(self):
        self.assertTrue(self.report()['valid'])

    def test_missing_answer(self):
        self.bundle['answer_key'] = []
        self.assertError('missing_answer')

    def test_extra_answer(self):
        self.bundle['answer_key'].append({**self.bundle['answer_key'][0], 'source_key': 'ORPHAN'})
        self.assertError('answer_without_question')

    def test_duplicate_key(self):
        self.bundle['questions'] *= 2
        self.assertError('duplicate_or_empty_question_key')

    def test_duplicate_answer(self):
        self.bundle['answer_key'] *= 2
        self.assertError('duplicate_answer_key')

    def test_invalid_correct_answer(self):
        self.bundle['answer_key'][0]['correct_ordinal'] = 5
        self.assertError('invalid_correct_option')

    def test_option_count(self):
        self.bundle['questions'][0]['options'].pop()
        self.assertError('option_count_out_of_range')

    def test_option_sequence(self):
        self.bundle['questions'][0]['options'][1]['ordinal'] = 3
        self.assertError('non_contiguous_options')

    def test_duplicate_options(self):
        self.bundle['questions'][0]['options'][1]['body'] = 'TOKEN_A'
        self.assertError('duplicate_options')

    def test_missing_image_mapping(self):
        self.bundle['questions'][0]['expected_image_count'] = 1
        self.assertError('missing_image_mapping')

    def test_missing_image_file(self):
        q = self.bundle['questions'][0]
        q['expected_image_count'] = 1
        q['images'] = [{'path': 'absent.png', 'sha256': '0'*64, 'source_page': 1}]
        self.assertError('missing_or_unsafe_image')

    def test_image_hash(self):
        (self.base / 'asset.png').write_bytes(b'fixture')
        q = self.bundle['questions'][0]
        q['expected_image_count'] = 1
        q['images'] = [{'path': 'asset.png', 'sha256': '0'*64, 'source_page': 1}]
        self.assertError('image_hash_mismatch')

    def test_missing_image_review(self):
        self.bundle['questions'][0]['images_status'] = 'unknown'
        self.assertError('image_review_required')

    def test_source_file_changed(self):
        Path(self.inventory['documents']['questions']['path']).write_bytes(b'changed')
        self.assertError('source_file_missing_or_changed')

    def test_bad_source_page(self):
        self.bundle['questions'][0]['source_pages'] = [2]
        self.assertError('invalid_source_pages')

    def test_text_not_in_source(self):
        self.bundle['questions'][0]['body'] = 'UNSOURCED_TOKEN'
        self.assertError('question_text_not_in_pdf')

    def test_category_review(self):
        self.bundle['questions'][0]['categories_status'] = 'unknown'
        self.assertError('category_review_required')

    def test_duplicate_content_warning(self):
        q = copy.deepcopy(self.bundle['questions'][0])
        q['source_key'] = 'K002'
        self.bundle['questions'].append(q)
        self.assertTrue(any(w['code'] == 'duplicate_content' for w in self.report()['warnings']))

    def test_empty_bank(self):
        self.bundle['questions'] = []
        self.assertError('empty_bank')

    def test_unknown_full_coverage(self):
        self.bundle['scope'] = 'full'
        self.assertError('full_coverage_review_required')

    def test_output_never_overwrites(self):
        path = self.base / 'reviewed.json'
        module.write_json(path, {'keep': True})
        with self.assertRaises(FileExistsError):
            module.write_json(path, {})


if __name__ == '__main__':
    unittest.main()
