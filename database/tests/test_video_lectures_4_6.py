"""Scope and isolation boundaries for the next lecture batch."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import video_lectures_4_6 as batch
import video_lectures_2_3 as previous
from video_lectures_isolated import DATABASE, PERSONAL, REFERENCE


class ScopeTests(unittest.TestCase):
    def test_only_explicit_next_three_are_allowed(self):
        self.assertEqual(set(batch.ALLOWED),{4,5,6})
        for n in (1,2,3,7,13):
            with self.assertRaises(ValueError):batch.identity(n)

    def test_previous_adapter_is_restored_even_on_failure(self):
        old=(previous.ALLOWED,previous.BATCH,previous.baseline,previous.update_progress)
        with self.assertRaisesRegex(RuntimeError,'synthetic'):
            with batch.scope():
                self.assertEqual(previous.identity(4),'aa6Pmj6Lnss')
                self.assertEqual(previous.BATCH,batch.BATCH)
                raise RuntimeError('synthetic')
        self.assertEqual((previous.ALLOWED,previous.BATCH,previous.baseline,previous.update_progress),old)

    def test_personal_records_are_not_reference_fixtures(self):
        self.assertFalse(PERSONAL & REFERENCE)
        self.assertIn('regulation_progress',PERSONAL)
        self.assertIn('anonymous_profile',PERSONAL)
        self.assertNotEqual(DATABASE,'degree_pdr_ai')
        self.assertIn('learning_question_ref',REFERENCE)

    def test_previous_lecture_directories_are_outside_batch_output(self):
        for y in batch.PREVIOUS:
            self.assertFalse((batch.OUTPUT/y).is_relative_to(batch.BATCH))

    def test_fractional_last_second_respects_existing_catalogue(self):
        from import_video_pilot_analysis import chapter_seconds
        self.assertEqual(chapter_seconds({'start_ms':7566550,'end_ms':7617440},7617440,7617),(7566,7617))
        self.assertEqual(chapter_seconds({'start_ms':7400000,'end_ms':7423628},7423628,7424),(7400,7424))
        with self.assertRaisesRegex(ValueError,'beyond integer rounding'):
            chapter_seconds({'start_ms':7500000,'end_ms':7617440},7617440,7600)


if __name__=='__main__':unittest.main()
