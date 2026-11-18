"""Scope, prior-result preservation and test-data boundaries for lectures 7–10."""
import sys
import copy
import unittest
from unittest.mock import Mock
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import video_lectures_7_10 as batch
import video_lectures_2_3 as previous
import video_lectures_4_6 as older
from video_lectures_7_10_isolated import DATABASE, PERSONAL, REFERENCE


class ScopeTests(unittest.TestCase):
    def test_scope_rejects_previous_and_unrequested_lectures(self):
        self.assertEqual(set(batch.ALLOWED),{7,8,9,10})
        for n in (1,2,3,4,5,6,11,12,13):
            with self.assertRaises(ValueError): batch.identity(n)

    def test_previous_driver_restored_after_exception(self):
        before=(previous.ALLOWED,previous.BATCH,previous.baseline,previous.update_progress)
        with self.assertRaisesRegex(RuntimeError,'synthetic'):
            with batch.scope():
                self.assertEqual(previous.identity(10),'i4uReojV6OM')
                self.assertEqual(previous.BATCH,batch.BATCH)
                raise RuntimeError('synthetic')
        self.assertEqual((previous.ALLOWED,previous.BATCH,previous.baseline,previous.update_progress),before)
        self.assertEqual(set(older.ALLOWED),{4,5,6})

    def test_separate_database_excludes_all_personal_records(self):
        self.assertEqual(DATABASE,'degree_pdr_video_7_10_test')
        self.assertFalse(PERSONAL & REFERENCE)
        for table in ('regulation_progress','anonymous_profile','answer_event','exam_attempt'):
            self.assertIn(table,PERSONAL)
            self.assertNotIn(table,REFERENCE)

    def test_all_six_previous_results_are_outside_batch(self):
        self.assertEqual(len(batch.PREVIOUS),6)
        self.assertNotEqual(batch.BATCH,older.BATCH)
        for video in batch.PREVIOUS:
            self.assertNotIn(video,batch.ALLOWED.values())
            self.assertFalse((batch.OUTPUT/video).is_relative_to(batch.BATCH))


class ConcurrentActivityAuditTests(unittest.TestCase):
    def setUp(self):
        from audit_video_lectures_7_10 import confirmed_additions
        self.check=confirmed_additions
        self.original={'tables':{'learning_run':{'count':4,'digest':'old-runs'},
            'learning_run_question':{'count':20,'digest':'old-questions'}}}
        self.current={'learning_run':{'count':6,'digest':'new-runs'},
            'learning_run_question':{'count':41,'digest':'new-questions'}}
        self.evidence={'user_confirmed_concurrent_search_activity':True,
            'protected_baseline_sha256':'baseline-hash','preexisting_run_rows_unchanged':True,
            'preexisting_run_question_rows_unchanged':True,
            'preexisting_run_rows_fingerprint':self.original['tables']['learning_run'],
            'preexisting_run_question_rows_fingerprint':self.original['tables']['learning_run_question'],
            'confirmed_current_fingerprints':copy.deepcopy(self.current)}

    def test_exact_confirmed_append_does_not_require_restoring_user_history(self):
        self.assertEqual(self.check(self.original,self.current,self.evidence,'baseline-hash'),set(self.current))

    def test_new_change_after_confirmation_is_not_silently_accepted(self):
        self.current['learning_run']['digest']='later-edit'
        self.assertFalse(self.check(self.original,self.current,self.evidence,'baseline-hash'))

    def test_modified_original_rows_or_baseline_cannot_be_exempted(self):
        self.evidence['preexisting_run_rows_unchanged']=False
        self.assertFalse(self.check(self.original,self.current,self.evidence,'baseline-hash'))
        self.evidence['preexisting_run_rows_unchanged']=True
        self.assertFalse(self.check(self.original,self.current,self.evidence,'different-baseline'))

    def test_unconfirmed_activity_stays_an_audit_difference(self):
        self.evidence['user_confirmed_concurrent_search_activity']=False
        self.assertFalse(self.check(self.original,self.current,self.evidence,'baseline-hash'))


class ReadOnlyAppendInspectionTests(unittest.TestCase):
    def inspect(self, old_digest='original', delta=1):
        from audit_video_lectures_7_10 import inspect_concurrent_appends
        original={'captured_at':'2026-11-16T06:37:19Z','tables':{
            t:{'count':4,'digest':'original'} for t in
            ('learning_run','learning_run_question','learning_attempt')}}
        current=copy.deepcopy(original['tables'])
        current['learning_attempt']={'count':4+delta,'digest':'current'}
        connection=Mock()
        connection.execute.return_value.fetchone.return_value={'count':4,'digest':old_digest}
        return inspect_concurrent_appends(connection,original,current),connection

    def test_append_is_recorded_without_claiming_user_confirmation(self):
        result,connection=self.inspect()
        self.assertEqual(result['learning_attempt']['added_rows'],1)
        self.assertFalse(result['learning_attempt']['individually_user_confirmed'])
        self.assertIn('answered_at <= %s',connection.execute.call_args.args[0])
        self.assertEqual(connection.execute.call_args.args[1],('2026-11-16T06:37:19Z',))

    def test_edit_of_existing_answer_is_never_exempted(self):
        result,_=self.inspect(old_digest='changed-original-answer')
        self.assertFalse(result)

    def test_deletion_is_never_exempted(self):
        result,_=self.inspect(delta=-1)
        self.assertFalse(result)


if __name__=='__main__':unittest.main()
