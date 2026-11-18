"""New-batch boundaries protect completed lectures and production learner data."""
import sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import video_lectures_11_13 as batch
import video_lectures_2_3 as previous
import video_lectures_7_10_isolated as old_db
from video_lectures_11_13_isolated import DATABASE,PERSONAL,REFERENCE

class BatchBoundaryTests(unittest.TestCase):
    def test_completed_lectures_cannot_be_retranscribed_by_new_driver(self):
        for number in range(1,11):
            with self.assertRaises(ValueError):batch.identity(number)
        self.assertEqual(batch.identity(13),'S6PG8fLn7lM')

    def test_scope_restores_previous_driver_after_interruption(self):
        before=previous.ALLOWED,previous.BATCH,previous.update_progress
        with self.assertRaisesRegex(RuntimeError,'interrupted'):
            with batch.scope():
                self.assertEqual(previous.identity(11),'rNwoH7R0m2I')
                with previous.scoped_pipeline(11) as (asr,builder):
                    self.assertEqual(asr.PILOT,builder.PILOT)
                    self.assertTrue(str(asr.SOURCE).endswith('11-rNwoH7R0m2I.mp4'))
                raise RuntimeError('interrupted')
        self.assertEqual((previous.ALLOWED,previous.BATCH,previous.update_progress),before)

    def test_importing_new_isolation_does_not_redirect_old_test_databases(self):
        import importlib,video_lectures_11_13_isolated as new_db
        before=old_db.DATABASE,old_db.BATCH
        importlib.reload(new_db)
        self.assertEqual((old_db.DATABASE,old_db.BATCH),before)
        self.assertEqual(DATABASE,'degree_pdr_video_11_13_test')
        self.assertFalse(PERSONAL&REFERENCE)
        self.assertTrue({'regulation_progress','user_preference','learning_attempt'}<=PERSONAL)

    def test_download_failure_is_checkpointed_without_fabricated_transcript(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder,patch.object(batch,'BATCH',Path(folder)/'batch'),\
             patch.object(batch,'PRIVATE',Path(folder)),patch.object(batch.subprocess,'run',return_value=type('Failed',(),{'returncode':1})()):
            with self.assertRaises(RuntimeError):batch.acquire(13)
            import json
            state=json.loads((Path(folder)/'batch/progress.json').read_text())['lectures']['13']
            self.assertEqual(state['stage'],'source_unavailable')
            self.assertFalse(state['drm_bypassed'])

    def test_queued_worker_uses_application_env_for_pg_and_asr_env_for_recognition(self):
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        import continue_video_12_13_local as worker
        import report_video_lectures_11_13 as reporting
        with TemporaryDirectory() as folder,patch.object(worker,'BATCH',Path(folder)),\
             patch.object(worker,'state',side_effect=lambda n:{'percent':100} if n==12 else None),\
             patch.object(worker,'update_progress'),patch.object(reporting,'report'),\
             patch.object(worker.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as launch:
            worker.run()
            commands=[call.args[0] for call in launch.call_args_list]
            self.assertEqual([command[-1] for command in commands],['acquire','prepare','transcribe'])
            for command in commands[:2]:
                self.assertEqual(Path(command[0]),batch.ROOT/'.venv/Scripts/python.exe')
            self.assertEqual(Path(commands[2][0]),batch.PRIVATE/'asr-venv/Scripts/python.exe')
            import json
            result=json.loads((Path(folder)/'local-worker-result.json').read_text())
            self.assertEqual(result['publications_made'],0)
            self.assertTrue(result['semantic_review_pending'])
            self.assertFalse((Path(folder)/'local-worker.lock').exists())

if __name__=='__main__':unittest.main()
