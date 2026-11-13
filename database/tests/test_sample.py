"""Parser tests use opaque tokens, not invented PDR questions or answers."""
import copy
import importlib.util
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('official_sample', HERE/'scripts/official_sample.py')
sample = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sample)
spec2 = importlib.util.spec_from_file_location('import_official', HERE/'scripts/import_official.py')
helper = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(helper)


class BoundaryTests(unittest.TestCase):
    def pages(self):
        return [{'page': 1, 'lines': [{'text': t, 'top': y} for t,y in [
            ('1. TOPIC', 60), ('1.TOKEN_body',90), ('1) TOKEN_A',120)]]},
            {'page': 2, 'lines': [{'text': t, 'top': y} for t,y in [
                ('2',20), ('2) TOKEN_B',60), ('2. TOKEN_next',100)]]}]

    def test_page_break_and_missing_space(self):
        topic, questions, bounds = sample.parse_lines(self.pages(),1)
        self.assertEqual(questions[0]['source_pages'],[1,2])
        self.assertEqual(len(questions[0]['options']),2)
        self.assertEqual(questions[0]['body'],'TOKEN_body')
        self.assertEqual(bounds[-1]['number'],2)

    def test_incomplete_final_record(self):
        pages=self.pages()
        pages[-1]['lines'].pop()
        with self.assertRaisesRegex(ValueError,'next question boundary'):
            sample.parse_lines(pages,1)

    def test_missing_question(self):
        pages=self.pages()
        pages[0]['lines'][1]['text']='2. TOKEN_body'
        with self.assertRaisesRegex(ValueError,'Unexpected numbering'):
            sample.parse_lines(pages,1)

    def test_wrong_option_sequence(self):
        pages=self.pages()
        pages[1]['lines'][1]['text']='3) TOKEN_B'
        with self.assertRaisesRegex(ValueError,'option numbering'):
            sample.parse_lines(pages,1)


@unittest.skipUnless((HERE/'generated/sample-10/reviewed.json').is_file(), 'Optional local official sample absent')
class LocalSampleTests(unittest.TestCase):
    def setUp(self):
        self.base=HERE/'generated/sample-10'
        self.bundle=helper.json.loads((self.base/'reviewed.json').read_text(encoding='utf-8'))
        self.inventory=helper.json.loads((self.base/'inventory.json').read_text(encoding='utf-8'))

    def report(self):
        return helper.validate(self.bundle,self.inventory,self.base)

    def test_verified_local_sample(self):
        result=self.report()
        self.assertTrue(result['valid'])
        self.assertEqual(result['question_count'],10)
        self.assertEqual(result['answer_count'],10)
        self.assertEqual(result['image_count'],2)
        self.assertEqual(result['warnings'],[])

    def test_changed_answer_rejected(self):
        answer=self.bundle['answer_key'][0]
        answer['correct_ordinal'] = (answer['correct_ordinal'] % len(self.bundle['questions'][0]['options']))+1
        self.assertIn('visual_key_mismatch',[e['code'] for e in self.report()['errors']])

    def test_missing_scan_rejected(self):
        # Change both copied cell records; a missing backing file must still fail.
        for item in [self.bundle['answer_key'][0]['visual_evidence'],
                     self.inventory['documents']['answers']['pages'][0]['visual_cells'][0]]:
            item['page_image_path']='absent.png'
        self.assertIn('visual_evidence_missing',[e['code'] for e in self.report()['errors']])

    def test_tampered_scan_hash_rejected(self):
        for item in [self.bundle['answer_key'][0]['visual_evidence'],
                     self.inventory['documents']['answers']['pages'][0]['visual_cells'][0]]:
            item['page_image_sha256']='0'*64
        self.assertIn('visual_evidence_hash_mismatch',[e['code'] for e in self.report()['errors']])


if __name__ == '__main__':
    unittest.main()
