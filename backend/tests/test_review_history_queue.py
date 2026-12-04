"""History-derived review with real bank IDs in isolated PostgreSQL."""
from datetime import date, datetime, timedelta, timezone
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend.app.personal_review import study_day
from backend.tests import test_accounts as accounts
from backend.tests import test_personal_review as shared


WRONG_IDS={25,31,36,38,39,44,48,61,95}
UNLINKED={38,39}
FIRST_DAY=date(2026,11,23)
NEXT_DAY=date(2026,11,24)
ANSWERED=datetime(2026,11,23,21,30,tzinfo=timezone.utc)


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class ReviewHistoryQueue(unittest.TestCase):
    setUpClass=classmethod(accounts.AccountTests.setUpClass.__func__)
    setUp=accounts.AccountTests.setUp
    register=accounts.AccountTests.register_research
    for _name in ('deliver','client','csrf','call','good','start_otp','verify','login','info','admin'):
        locals()[_name]=getattr(accounts.AccountTests,_name)
    for _name in ('start','answer','finish','position'):
        locals()[_name]=getattr(shared.PersonalReview,_name)

    def day(self,instant):
        return patch('backend.app.personal_review.study_day',side_effect=lambda conn,at=None:study_day(conn,instant))

    def seed_topic(self,client):
        with accounts.connect() as conn:
            topic=conn.execute("SELECT id FROM topic WHERE code='1' AND release_id=(SELECT max(id) FROM bank_release)").fetchone()['id']
        run=self.good(client.post('/api/runs',headers=self.csrf(client),json={
            'request_id':str(uuid4()),'categories':['B'],'size':79,'topic_id':topic}))
        owner=self.info(client)['id']
        with accounts.connect(write=True) as conn,conn.transaction():
            conn.execute('''INSERT INTO learning_attempt(profile_id,attempt_id,run_id,question_id,selected_ordinal,correct_ordinal,answered_at)
                SELECT %s,gen_random_uuid(),q.run_id,q.question_id,CASE WHEN q.question_id=ANY(%s)
                    THEN min(o.ordinal) FILTER(WHERE NOT o.is_correct) ELSE min(o.ordinal) FILTER(WHERE o.is_correct) END,
                    min(o.ordinal) FILTER(WHERE o.is_correct),%s
                FROM learning_run_question q JOIN practice_answer_option o ON o.question_id=q.question_id
                WHERE q.run_id=%s GROUP BY q.run_id,q.question_id''',(owner,list(WRONG_IDS),ANSWERED,run['id']))
            conn.execute('UPDATE learning_run SET started_at=%s,finished_at=%s WHERE id=%s',
                         (ANSWERED-timedelta(hours=1),ANSWERED,run['id']))
        return run

    def sections(self,client):
        return self.good(client.get('/api/account/review/lessons?categories=B'))['sections']

    def begin(self,client,section,algorithm='adaptive'):
        return self.call(client,f'/review/lessons/{section}/start?categories=B&algorithm={algorithm}')

    def at_midnight(self,minute):
        return (datetime(2026,11,23,23,59,tzinfo=timezone.utc) if minute==59
                else datetime(2026,11,24,tzinfo=timezone.utc))

    def test_nine_errors_appear_at_kyiv_rollover_in_both_modes(self):
        for mode in ('analytical','adaptive'):
            with self.subTest(mode=mode):
                learner=self.owner if mode=='adaptive' else self.client()
                email=self.register(learner)
                owner=self.info(learner)['id']
                original=self.seed_topic(learner)
                with accounts.connect() as conn:
                    counts=conn.execute('''SELECT count(*) AS total,count(*) FILTER (WHERE NOT is_correct) AS mistakes
                        FROM learning_attempt WHERE run_id=%s''',(original['id'],)).fetchone()
                    self.assertEqual(counts,{'total':79,'mistakes':9})
                with self.day(self.at_midnight(59)):
                    self.assertEqual(self.sections(learner),[])
                    self.assertEqual(self.begin(learner,1,mode).status_code,409)
                with self.day(self.at_midnight(0)):
                    self.assertEqual([(row['section_number'],row['status']) for row in self.sections(learner)],[(1,'new')])
                    active=self.good(self.begin(learner,1,mode))
                    self.assertEqual(self.good(self.begin(learner,1,'analytical' if mode=='adaptive' else 'adaptive')),active)
                    endpoint='/api/account/review/lessons/'+active['id']
                    read=self.good(learner.get(endpoint))
                    self.assertEqual(read['algorithm_version'],'adaptive-v1')
                    with accounts.connect() as conn:
                        plans=conn.execute('SELECT block_id,question_ids,mistake_ids FROM review_plan WHERE lesson_id=%s',
                                           (active['id'],)).fetchall()
                        self.assertEqual({key for p in plans for key in p['mistake_ids']},WRONG_IDS)
                        self.assertEqual({key for p in plans if p['block_id'] is None for key in p['question_ids']},UNLINKED)
                        self.assertFalse(conn.execute('SELECT 1 FROM analytics_consent WHERE account_id=%s',(owner,)).fetchone())
                    self.assertEqual(self.client().get(endpoint).status_code,401)
                    seen=set();kinds=set();resumed=False
                    while current:=self.good(learner.get(endpoint)).get('current'):
                        plan=current['plan'];kinds.add(current['stage_type'])
                        if current['stage_type']=='theory':
                            self.assertTrue(current['rule_refs'] and current['material']['rules'][0]['body'])
                        else:
                            self.assertIsNone(current['locator']);self.assertIsNone(current['material'])
                            self.assertEqual(current['title'],'Повторення запитань')
                        run=self.good(self.start(learner,plan))
                        self.assertNotIn('review_timing_allowed',run)
                        ids=[q['id'] for q in run['questions']]
                        self.assertTrue(set(ids).isdisjoint(seen))
                        seen.update(ids)
                        for index,key in enumerate(ids):
                            self.answer(learner,run,key,key!=38)
                            if index==0 and not resumed:
                                resumed=True
                                self.good(self.call(learner,'/logout'))
                                self.good(self.login(learner,email))
                                restart=self.good(self.start(learner,plan))
                                self.assertEqual((restart['id'],len(restart['answers'])),(run['id'],1))
                        result=self.finish(learner,run)
                        self.assertEqual(self.finish(learner,run),result)
                    self.assertEqual(kinds,{'theory','questions'})
                    self.assertTrue(WRONG_IDS.issubset(seen))
                    summary=self.good(learner.get(endpoint))['result']
                    self.assertEqual(summary['incorrect'],1)
                    with accounts.connect() as conn:
                        retry=conn.execute('SELECT due_on,step FROM review_question_schedule WHERE account_id=%s AND question_id=38',
                                           (owner,)).fetchone()
                        self.assertEqual(retry,{'due_on':NEXT_DAY+timedelta(days=1),'step':-1})
                        self.assertEqual(conn.execute('SELECT count(*) AS n FROM learning_attempt WHERE run_id=%s',
                                                      (original['id'],)).fetchone()['n'],79)

    def test_active_section_is_preserved_and_preview_reports_corrected_errors_without_writes(self):
        self.register(self.owner)
        admin=self.admin()
        owner=self.info(self.owner)['id']
        self.seed_topic(self.owner)
        practice=self.good(self.owner.post('/api/runs',headers=self.csrf(self.owner),json={
            'request_id':str(uuid4()),'categories':['B'],'size':1,'question_ids':[315]}))
        self.answer(self.owner,practice,315,False)
        self.finish(self.owner,practice)
        with accounts.connect(write=True) as conn:
            conn.execute('UPDATE learning_attempt SET answered_at=%s WHERE run_id=%s',
                         (ANSWERED-timedelta(days=1),practice['id']))
            conn.execute('INSERT INTO user_preference(profile_id,categories) VALUES(%s,ARRAY[\'B\']) ON CONFLICT DO NOTHING',(owner,))
        with self.day(self.at_midnight(59)):
            section8=self.good(self.begin(self.owner,8))
        with self.day(self.at_midnight(0)):
            self.assertEqual([(r['section_number'],r['status']) for r in self.sections(self.owner)],[(1,'new'),(8,'active')])
            correction=self.good(self.owner.post('/api/runs',headers=self.csrf(self.owner),json={
                'request_id':str(uuid4()),'categories':['B'],'size':9,'question_ids':sorted(WRONG_IDS)}))
            for key in WRONG_IDS:
                self.answer(self.owner,correction,key,True)
            self.finish(self.owner,correction)
            self.assertEqual([(r['id'],r['section_number']) for r in self.sections(self.owner)],[(section8['id'],8)])
            self.assertEqual(self.begin(self.owner,1).status_code,409)
            url=f'/api/account/review/preview/{owner}'
            def snapshot():
                with accounts.connect() as conn:
                    rows=[conn.execute(f'SELECT * FROM {table} WHERE account_id=%s ORDER BY 1,2',(owner,)).fetchall()
                          for table in ('review_lesson','review_plan','review_schedule','review_question_schedule')]
                    rows.append(conn.execute('''SELECT s.* FROM account_device_session s JOIN account_device d
                        ON d.id=s.device_id WHERE d.account_id=%s ORDER BY s.id''',(owner,)).fetchall())
                    return rows
            self.assertEqual(self.owner.get(url).status_code,403)
            before=snapshot()
            details=self.good(admin.get(url))['queue']
            self.assertEqual(snapshot(),before)
            self.assertEqual({r['reason'] for r in details if r['question_id'] in WRONG_IDS},{'corrected'})
            self.assertEqual(self.owner.get('/api/account/review/demo?categories=B').status_code,403)

    def test_calendar_boundary_in_winter_and_summer(self):
        cases=[
            ('2026-11-23T23:59:00+00:00',date(2026,11,23)),
            ('2026-11-24T00:00:00+00:00',date(2026,11,24)),
            ('2026-07-14T22:59:00+00:00',date(2026,7,14)),
            ('2026-07-14T23:00:00+00:00',date(2026,7,15)),
            ('2026-03-29T00:00:00+00:00',date(2026,3,29)),
            ('2026-10-24T23:00:00+00:00',date(2026,10,25)),
        ]
        with accounts.connect() as conn:
            for stamp,expected in cases:
                self.assertEqual(study_day(conn,datetime.fromisoformat(stamp)),expected)
