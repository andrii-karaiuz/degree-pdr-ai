"""Run video checks against the separate reference-only database and fake API."""
import argparse
import json
import os
import sys
import unittest
from unittest.mock import patch

from video_lectures_7_10 import ALLOWED, BATCH, OUTPUT, ROOT, identity
from video_lectures_7_10_isolated import IsolatedPostgres, PERSONAL, prepare
from prepare_video_pilot import digest
from transcribe_video_pilot import atomic_json


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lecture',type=int,choices=tuple(ALLOWED),required=True)
    p.add_argument('--action',choices=('unit','api','browser','youtube','gate'),required=True)
    p.add_argument('--start',type=int)
    a=p.parse_args();youtube=identity(a.lecture)
    folder=BATCH/'validation'/youtube;folder.mkdir(parents=True,exist_ok=True)
    if a.action=='unit':
        import local_postgres
        prepare()
        os.environ['PDR_RUN_DB_TESTS']='1'
        names=['backend.tests.test_video_explanations','database.tests.test_prepare_video_pilot',
            'database.tests.test_transcribe_video_pilot','database.tests.test_video_pilot_analysis',
            'database.tests.test_video_lectures_2_3','database.tests.test_video_lectures_7_10']
        with patch.object(local_postgres,'ProjectPostgres',IsolatedPostgres):
            result=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromNames(names))
        atomic_json(folder/'unit-tests.json',{'passed':result.wasSuccessful(),'tests':result.testsRun,
            'failures':len(result.failures),'errors':len(result.errors),'production_connections':0})
        if not result.wasSuccessful():raise SystemExit(1)
    elif a.action=='api':
        import check_video_lecture_api as api
        with patch.object(api,'BATCH',BATCH),patch.object(api,'ALLOWED',{a.lecture:youtube}),patch.object(api,'ProjectPostgres',IsolatedPostgres):
            api.check()
        for name in ('api-fixtures.json','api-checks.json'):
            (folder/name).write_bytes((BATCH/'validation'/name).read_bytes())
    elif a.action=='browser':
        import check_video_lecture_browser as browser
        with patch.object(browser,'BATCH',BATCH),patch.object(browser,'ProjectPostgres',IsolatedPostgres):
            browser.check(output_folder=folder/'browser')
        atomic_json(folder/'browser.json',json.loads((folder/'browser/report.json').read_text(encoding='utf8')))
    elif a.action=='youtube':
        import check_video_youtube_isolated as player
        with patch.object(player,'OUTPUT',BATCH/'validation/youtube-isolated'),patch.object(player,'IDS',set(ALLOWED.values())), \
             patch.object(sys,'argv',[player.__file__,'--video',youtube,'--start',str(a.start)]):
            player.main()
    else:
        api=json.loads((folder/'api-checks.json').read_text(encoding='utf8'))
        browser=json.loads((folder/'browser.json').read_text(encoding='utf8'))
        unit=json.loads((folder/'unit-tests.json').read_text(encoding='utf8'))
        playback=json.loads((BATCH/f'validation/youtube-isolated/{youtube}-report.json').read_text(encoding='utf8'))
        expected={x['question_id'] for x in api['after_answer_verified']}
        assert expected=={x['question_id'] for x in browser['questions']} and expected
        assert unit['passed'] and playback['passed'] and not playback['forbidden_app_requests']
        assert not browser['page_errors'] and not browser['live_backend_requests'] and not browser['unexpected_api']
        assert api['synthetic_profile_run_answers_exam_fully_rolled_back']
        assert set(api['before_answer_denied'])==set(api['during_exam_denied'])==expected
        with IsolatedPostgres().connect() as c,c.transaction():
            c.execute('SET TRANSACTION READ ONLY')
            from psycopg import sql
            for table in PERSONAL:
                assert c.execute(sql.SQL('SELECT count(*) AS n FROM {}').format(sql.Identifier(table))).fetchone()['n']==0,table
        gate={'passed':True,'youtube_id':youtube,'annotations_sha256':digest(OUTPUT/youtube/'review-annotations.json'),
            'questions':len(expected),'theory_blocks':browser['theory_blocks'],'widths':browser['widths'],
            'production_test_writes':0,'isolated_personal_tables_empty':True,'independent_expert_confirmation':False}
        atomic_json(BATCH/f'validation/{youtube}-publication-gate.json',gate)
        print(json.dumps(gate))


if __name__=='__main__':main()
