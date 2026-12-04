from datetime import datetime, timedelta, timezone
from unittest import TestCase

from backend.app.study_pilot_export import coverage, release_period


class PilotTelemetryCoverage(TestCase):
    def test_legacy_theory_only_lesson_is_classified_at_cutover(self):
        cutover=datetime(2026,12,1,12,tzinfo=timezone.utc)
        now=cutover+timedelta(minutes=1)
        release={'azure_completed_at':cutover}
        self.assertEqual(release_period(None,None,release,now,existed=True),'spans_deployment')
        self.assertEqual(release_period(None,None,release,now),'start_unrecorded')
        self.assertEqual(release_period(now,now,release,now),'after')
        self.assertEqual(release_period(None,cutover-timedelta(seconds=1),release,now,existed=True),'before')
    def test_run_window_and_event_generation_are_independent(self):
        cutover=datetime(2026,12,1,12,tzinfo=timezone.utc)
        before=cutover-timedelta(minutes=1)
        after=cutover+timedelta(minutes=1)
        common={'alias':'synthetic','topic_code':'1','phase':'baseline','protocol_version':'pilot-18-v3',
                'answered_at':before,'elapsed_ms':None,'pre_answer_active_ms':1201}
        answers=[{**common,'run_id':'old','started_at':before,'finished_at':before},
                 {**common,'run_id':'ongoing','started_at':before,'finished_at':None},
                 {**common,'run_id':'new','started_at':after,'finished_at':after,'answered_at':after}]
        events=[{'run_id':'old','learning_stage':'completed_review','telemetry_version':2,'kind':'image'},
                {'run_id':'old','learning_stage':'in_test','telemetry_version':1,'kind':'view'},
                {'run_id':'ongoing','learning_stage':'in_test','telemetry_version':1,'kind':'view'},
                {'run_id':'ongoing','learning_stage':'in_test','telemetry_version':2,'kind':'sample'}]
        old,mixed,new=coverage(answers,events,{'azure_completed_at':cutover},after)
        self.assertEqual([r['run_period'] for r in (old,mixed,new)],['before','spans_deployment','after'])
        self.assertFalse(old['mixed_in_test_capture_versions'])
        self.assertTrue(mixed['mixed_in_test_capture_versions'])
        self.assertEqual(new['behavior_coverage'],'no_retained_in_test_events')
        self.assertEqual(mixed['answers_with_elapsed_time'],0)
        self.assertEqual(mixed['answers_with_active_time'],1)
