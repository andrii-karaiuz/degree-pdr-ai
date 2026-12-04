"""Analysis walkthroughs stay absent while verified course links survive."""
import unittest
from unittest.mock import Mock,patch
from backend.app.explanations import ExplanationStore


class QuestionExplanationWithoutWalkthroughTests(unittest.TestCase):
    def test_legacy_walkthrough_sources_are_removed_but_lecture_links_survive(self):
        store=ExplanationStore.__new__(ExplanationStore);c=Mock()
        c.execute.return_value.fetchone.return_value=None
        note={'text':'Retained school note.'}
        old={'status':'ready','rules':[{'body':'Exact original rule.'}],
             'illustrations':[{'id':7}],'author_note':note,
             'videos':[{'youtube_id':'C2BBKodAOFw'}],
             'video_sources':[{'youtube_id':'-CiGBr0obCI'}]}
        with patch.object(store,'authorize'),patch.object(store,'_read_existing',return_value=old),patch(
                'backend.app.explanations.question_snapshot',return_value={'id':1004,'sha256':'a'*64}):
            value=store._read(c,'synthetic-profile','synthetic-run',1004)
        self.assertEqual(value['videos'],[{'youtube_id':'C2BBKodAOFw'}]);self.assertNotIn('video_sources',value)
        self.assertEqual(value['author_note'],note)
        self.assertEqual(value['rules'],[{'body':'Exact original rule.'}])
        self.assertEqual(value['illustrations'],[{'id':7}])
        self.assertFalse(any('hardest_question_source' in str(call) or 'question_video' in str(call) for call in c.execute.call_args_list))

    def test_theory_still_has_lecture_and_block_segment_readers(self):
        from backend.app.video_explanations import block_videos,hints_allowed
        from backend.app.theory import TheoryStore
        self.assertTrue(callable(block_videos));self.assertTrue(callable(hints_allowed))
        self.assertTrue(callable(TheoryStore.video))
