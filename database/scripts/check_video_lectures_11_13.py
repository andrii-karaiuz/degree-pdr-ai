"""Reuse the established API/browser/playback gates in a dedicated test database."""
import os,sys,unittest
from unittest.mock import patch
import check_video_lectures_7_10 as checks
from video_lectures_11_13 import ALLOWED,BATCH,identity
from video_lectures_11_13_isolated import IsolatedPostgres,prepare
from transcribe_video_pilot import atomic_json

def main():
    if '--action' in sys.argv and sys.argv[sys.argv.index('--action')+1]=='unit':
        number=int(sys.argv[sys.argv.index('--lecture')+1]);youtube=identity(number)
        import local_postgres
        prepare();os.environ['PDR_RUN_DB_TESTS']='1'
        names=['backend.tests.test_video_explanations','database.tests.test_prepare_video_pilot',
            'database.tests.test_transcribe_video_pilot','database.tests.test_video_pilot_analysis',
            'database.tests.test_video_lectures_2_3','database.tests.test_video_lectures_7_10',
            'database.tests.test_video_lectures_11_13']
        with patch.object(local_postgres,'ProjectPostgres',IsolatedPostgres):
            result=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromNames(names))
        atomic_json(BATCH/f'validation/{youtube}/unit-tests.json',{'passed':result.wasSuccessful(),
            'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),
            'skipped':len(result.skipped),'production_connections':0})
        if not result.wasSuccessful():raise SystemExit(1)
    else:
        with patch.object(checks,'ALLOWED',ALLOWED),patch.object(checks,'BATCH',BATCH),\
             patch.object(checks,'identity',identity),patch.object(checks,'IsolatedPostgres',IsolatedPostgres),\
             patch.object(checks,'prepare',prepare):
            checks.main()

if __name__=='__main__':main()
