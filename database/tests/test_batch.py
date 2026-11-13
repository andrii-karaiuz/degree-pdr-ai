"""Generic parser/ambiguity regressions; no official data is embedded."""
import importlib.util
from pathlib import Path
import sys
import unittest
import tempfile

SCRIPTS=Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(SCRIPTS))
import batch_official as batch


def line(text,top):
    return {'text':text,'top':top,'bottom':top+10,'x0':20,'x1':200}


class BatchTests(unittest.TestCase):
    def test_key_subsection_is_not_reassigned_to_integer_section(self):
        self.assertEqual(batch.key_label_id('Token8.1'),'8.1')

    def test_terminal_label_identifier_ignores_digits_in_word(self):
        self.assertEqual(batch.key_label_id('Po3ain 6'),'6')

    def test_fragments_preserve_cell_page(self):
        found,diagnostics={},[]
        for page,n in [(1,1),(2,2)]:
            batch.add_key_fragment(found,{'section_number':4,'page':page,'issues':[],
                                          'rows':[[{'key_page':page,'question':{'value':n}}]]},diagnostics)
        self.assertEqual([r[0]['key_page'] for r in found[4]['rows']],[1,2])
        self.assertEqual(len(found[4]['fragments']),2)

    def test_matched_cell_page_overrides_first_fragment_page(self):
        q={'question_number':1,'options':[{'ordinal':1},{'ordinal':2}],'review_reasons':[]}
        block={'page':1,'rows':[[{'question':{'value':1},'answer':{'value':2},
                                'key_page':2,'page_image':'page2.png','page_sha256':'hash'}]]}
        batch.match_answers([q],block)
        self.assertEqual(q['answer_evidence']['key_page'],2)

    def test_visual_cell_page_can_resolve_clipped_label(self):
        q={'question_number':1,'options':[{'ordinal':1},{'ordinal':2}],'review_reasons':[]}
        batch.match_answers([q],{}, {'1':{'confirmed':True,'correct_ordinal':2,'source_page':2,
                                         'scan_image_path':'page2.png','scan_sha256':'hash'}})
        self.assertEqual(q['correct_ordinal'],2)
        self.assertEqual(q['answer_evidence']['key_page'],2)

    def check_duplicate_images(self,same):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);questions=[]
            for n in [1,2]:
                image=root/f'{n}.png';image.write_bytes(b'fixture' if same else bytes([n]))
                questions.append({'question_number':n,'body':'Token_body',
                                  'options':[{'ordinal':1,'body':'Token_A'},{'ordinal':2,'body':'Token_B'}],
                                  'review_reasons':[],'source_pages':[1],
                                  'source_blocks':[{'text':'Token_body Token_A Token_B'}],
                                  'images':[{'path':image.name,'sha256':batch.sha(image),'source_page':1}]})
            section={'questions':questions,'issues':[]}
            batch.verify_section(section,root)
            return questions

    def test_different_diagrams_are_not_duplicate_records(self):
        self.assertTrue(all('duplicate_full_record' not in q['review_reasons'] for q in self.check_duplicate_images(False)))

    def test_same_text_options_and_diagrams_are_duplicates(self):
        self.assertTrue(all('duplicate_full_record' in q['review_reasons'] for q in self.check_duplicate_images(True)))

    def test_consensus(self):
        self.assertEqual(batch.consensus([{'text':'12','score':.99},{'text':'12','score':.95}]),12)

    def test_disagreement(self):
        self.assertIsNone(batch.consensus([{'text':'1','score':.99},{'text':'7','score':.99}]))

    def test_low_confidence(self):
        self.assertIsNone(batch.consensus([{'text':'1','score':.89},{'text':'1','score':.99}]))

    def test_letter_is_not_digit(self):
        self.assertIsNone(batch.consensus([{'text':'I','score':.99},{'text':'1','score':.99}]))

    def test_missing_second_read(self):
        self.assertIsNone(batch.consensus([{'text':'1','score':.99}]))

    def test_section_boundaries_and_wrapped_title(self):
        pages=[(1,[line('1. FIRST TOPIC TITLE',60),line('1. Token_old',90),line('1) X',110)]),
               (2,[line('2. SECOND TOPIC TITLE',70),line('TITLE CONTINUED',90),
                   line('1.Token_body',120),line('1) Token_A',150)]),
               (3,[line('3',20),line('2) Token_B',60),line('3. THIRD TOPIC TITLE',100)])]
        sections=batch.split_sections(pages,{2})
        self.assertEqual(set(sections),{2})
        self.assertEqual(sections[2]['title'],'SECOND TOPIC TITLE TITLE CONTINUED')
        self.assertEqual(sections[2]['end_exclusive'],{'page':3,'top':100})
        q=sections[2]['questions'][0]
        self.assertEqual(q['source_pages'],[2,3])
        self.assertEqual(len(q['options']),2)

    def test_unknown_end_is_flagged(self):
        sections=batch.split_sections([(1,[line('2. SECOND TOPIC TITLE',60),line('1. Token_body',90)])],{2})
        self.assertIn({'code':'section_end_not_proven'},sections[2]['issues'])

    def test_unreadable_key_never_filled_by_position(self):
        q={'question_number':1,'options':[{'ordinal':1},{'ordinal':2}],'review_reasons':[]}
        block={'rows':[[{'question':{'value':None},'answer':{'value':2}}]]}
        batch.match_answers([q],block)
        self.assertIsNone(q['correct_ordinal'])
        self.assertEqual(q['answer_status'],'needs_manual_review')

    def test_duplicate_key_is_ambiguous(self):
        q={'question_number':1,'options':[{'ordinal':1},{'ordinal':2}],'review_reasons':[]}
        block={'rows':[[{'question':{'value':1},'answer':{'value':2}},
                         {'question':{'value':1},'answer':{'value':2}}]]}
        batch.match_answers([q],block)
        self.assertIsNone(q['correct_ordinal'])
        self.assertIn('duplicate_key_number',q['review_reasons'])

    def test_out_of_range_key_not_guessed(self):
        q={'question_number':1,'options':[{'ordinal':1},{'ordinal':2}],'review_reasons':[]}
        block={'rows':[[{'question':{'value':1},'answer':{'value':5}}]]}
        batch.match_answers([q],block)
        self.assertIsNone(q['correct_ordinal'])

    def test_structure_error_survives_visual_answer(self):
        q={'question_number':1,'options':[{'ordinal':1},{'ordinal':2}],'review_reasons':['invalid_options']}
        block={'rows':[[{'question':{'value':1},'answer':{'value':2}}]]}
        batch.match_answers([q],block,{'1':{'confirmed':True,'correct_ordinal':2}})
        self.assertIn('invalid_options',q['review_reasons'])


if __name__=='__main__':
    unittest.main()
