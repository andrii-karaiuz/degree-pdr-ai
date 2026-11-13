"""Regressions for full-bank boundaries and the non-OCR approval boundary."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from full_bank import section_heading
from full_report import approval_matches


class FullBankTests(unittest.TestCase):
    def test_composite_section(self):
        self.assertEqual(section_heading('16.2. TOPIC TITLE')[1],'16.2')

    def test_one_word_section(self):
        self.assertEqual(section_heading('14. TITLE')[1],'14')

    def test_no_space_section(self):
        self.assertEqual(section_heading('52.TITLE WORDS')[1],'52')

    def test_question_not_section(self):
        self.assertIsNone(section_heading('1. Token_body'))

    def test_numeric_sign_caption_is_not_section(self):
        self.assertIsNone(section_heading('5.34 5.53'))

    def record(self):
        return {'confirmed':True,'section_id':'8.2','printed_question_number':1,'correct_ordinal':2}

    def test_explicit_approval(self):
        self.assertTrue(approval_matches(self.record(),'8.2',1,[1,2],[]))

    def test_ocr_confidence_does_not_approve(self):
        r={'confidence':.99999,'correct_ordinal':2}
        self.assertFalse(approval_matches(r,'8.2',1,[1,2],[]))

    def test_wrong_subsection_does_not_approve(self):
        self.assertFalse(approval_matches(self.record(),'8.1',1,[1,2],[]))

    def test_wrong_number_does_not_approve(self):
        self.assertFalse(approval_matches(self.record(),'8.2',2,[1,2],[]))

    def test_structure_issue_not_cleared(self):
        self.assertFalse(approval_matches(self.record(),'8.2',1,[1,2],['missing_option_labels']))

    def test_true_string_not_confirmation(self):
        r=self.record();r['confirmed']='true'
        self.assertFalse(approval_matches(r,'8.2',1,[1,2],[]))


if __name__=='__main__':unittest.main()
