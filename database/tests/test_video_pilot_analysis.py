"""Review admission tests; ASR alone must never be sufficient for publication."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from build_video_pilot_analysis import validate_interval,youtube_clock,validate_block_links


class ReviewAdmissionTests(unittest.TestCase):
    def item(self,**changes):
        return {'id':'synthetic','start_ms':1000,'end_ms':2000,'title':'Synthetic',
                'basis':'Synthetic evidence','status':'candidate',**changes}

    def test_candidate_can_be_stored_but_not_self_promoted(self):
        validate_interval(self.item(),3000)
        with self.assertRaisesRegex(ValueError,'ASR does not verify'):
            validate_interval(self.item(status='verified'),3000)

    def test_verified_flag_without_actual_review_material_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'actual reviewed video'):
            validate_interval(self.item(status='verified',review={'method':'manual',
                'video_boundaries_checked':True,'note':'Synthetic','frames':[]}),3000)

    def test_outside_video_and_zero_length_intervals_are_rejected(self):
        for changes in [{'end_ms':3001},{'start_ms':2000},{'start_ms':-1}]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                validate_interval(self.item(**changes),3000)

    def test_unknown_status_is_not_accepted_as_a_review(self):
        with self.assertRaises(ValueError):validate_interval(self.item(status='approved_by_asr'),3000)

    def test_chapter_clock_is_valid_before_and_after_one_hour(self):
        self.assertEqual(youtube_clock(0),'00:00')
        self.assertEqual(youtube_clock(1_986_000),'33:06')
        self.assertEqual(youtube_clock(4_036_000),'01:07:16')

    def test_non_normative_draft_cannot_be_promoted_without_an_exact_rule(self):
        draft=self.item(theory_block_ids=[],non_normative_context={'kind':'first_aid',
            'reason':'A first-aid protocol needs a specific medical source, not a general PDR obligation.'})
        self.assertEqual(validate_block_links(draft,{}),[])
        with self.assertRaises(ValueError):validate_block_links({**draft,'status':'verified'}, {})
        with self.assertRaises(ValueError):validate_block_links(self.item(theory_block_ids=[]),{})
        with self.assertRaises(ValueError):validate_block_links({**draft,'theory_block_ids':[999]}, {})


if __name__=='__main__':unittest.main()
