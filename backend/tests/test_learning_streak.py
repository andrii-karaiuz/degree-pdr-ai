"""Streak checks with real account, test and exam routes in isolated PostgreSQL."""
from datetime import datetime, timedelta, timezone
import os
import unittest
from uuid import uuid4

from backend.app.learning_streak import credit_interval, summary
from backend.tests import test_accounts as fixture
from backend.tests import test_users_rating as rating_fixture

connect = fixture.connect


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class LearningStreak(unittest.TestCase):
    setUpClass = classmethod(fixture.AccountTests.setUpClass.__func__)
    setUp = fixture.AccountTests.setUp
    for _helper in ('deliver','client','csrf','call','good','start_otp','verify','register','login','info','admin','issue'):
        locals()[_helper] = getattr(fixture.AccountTests,_helper)
    for _helper in ('start_practice','answer','finish'):
        locals()[_helper] = getattr(rating_fixture.UsersRating,_helper)

    def current_streak(self, client=None):
        return self.good((client or self.owner).get('/api/account/learning-streak'))

    def register_owner(self):
        email=self.register(self.owner)
        return email,self.info(self.owner)['id']

    def test_login_does_not_count_and_tenth_unique_answer_qualifies_once(self):
        email,owner=self.register_owner()
        self.assertEqual(self.current_streak()['streak'],0)
        self.assertFalse(self.current_streak()['qualified_today'])
        run=self.start_practice(size=10)
        for index in range(9): self.good(self.answer(run,index,correct=index%2==0)[0])
        self.assertFalse(self.current_streak()['qualified_today'])
        self.finish(run)
        repeat=self.start_practice(size=1,question_ids=[run['questions'][0]['id']])
        self.good(self.answer(repeat)[0])
        self.assertFalse(self.current_streak()['qualified_today'])
        last=self.start_practice(size=1,question_ids=[run['questions'][9]['id']])
        self.good(self.answer(last,correct=False)[0])
        self.assertTrue(self.current_streak()['qualified_today'])
        self.assertEqual(self.current_streak()['streak'],1)
        self.good(self.answer(last,correct=False)[0])
        self.good(self.call(self.owner,'/logout'))
        self.good(self.login(self.owner,email))
        self.assertEqual(self.current_streak()['streak'],1)
        with connect() as db:
            self.assertEqual(db.execute('SELECT answered FROM account_learning_day WHERE account_id=%s',(owner,)).fetchone()['answered'],10)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM account_notice_event WHERE account_id=%s AND kind='streak_day'",(owner,)).fetchone()['n'],1)

    def test_abandoned_exam_is_excluded_even_though_a_genuine_failed_exam_qualifies(self):
        self.register_owner()
        def exam():
            return self.good(self.owner.post('/api/exams',headers=self.csrf(self.owner),
                json={'request_id':str(uuid4()),'category':'B'}))
        def finish(run):
            return self.good(self.owner.post('/api/exams/'+run['id']+'/finish',headers=self.csrf(self.owner)))['exam']
        first=exam()
        self.assertFalse(self.current_streak()['qualified_today'])
        self.assertEqual(finish(first)['finish_reason'],'voluntary')
        self.assertFalse(self.current_streak()['qualified_today'])
        second=exam()
        for index in range(3): self.good(self.answer(second,index,False,'exam')[0])
        self.assertEqual(finish(second)['status'],'failed')
        self.assertEqual(finish(second)['finish_reason'],'third_error')
        self.assertTrue(self.current_streak()['qualified_today'])
        self.assertEqual(self.current_streak()['streak'],1)

    def test_reading_time_is_bounded_per_account_and_requires_three_minutes(self):
        email,owner=self.register_owner()
        current=self.owner
        second=self.client()
        self.good(self.login(second,email))
        with connect() as db:
            theory=db.execute('''SELECT s.id FROM regulation_section s JOIN regulation_revision r ON r.id=s.revision_id
                WHERE r.is_current ORDER BY s.id LIMIT 1''').fetchone()['id']
        def start(content,client=current):
            packet={'kind':'theory','content_id':content,'clock_id':str(uuid4()),'sequence':0,'elapsed_ms':0}
            return packet,self.call(client,'/study-activity',packet)
        self.assertEqual(start(9223372036854775807)[1].status_code,404)

        def tick(packet,duration,client=current,available=None):
            # Shift only the isolated clock's preceding server tick to exercise timestamps
            # without sleeping three minutes. The real authenticated route processes the report.
            with connect(write=True) as db:
                db.execute('UPDATE account_study_clock SET tick_at=clock_timestamp()-%s*interval \'1 millisecond\' WHERE account_id=%s',
                           (available if available is not None else duration+20,owner))
            packet['sequence']+=1
            packet['elapsed_ms']=duration
            return self.good(self.call(client,'/study-activity',packet))

        first,response=start(theory)
        self.assertEqual(self.good(response)['credited_ms'],0)
        partial=tick(first,7000,available=20)['credited_ms']
        self.assertLess(partial,7000)
        self.assertEqual(tick(first,7000,available=20_000)['credited_ms'],0)
        for _ in range(8): self.assertEqual(tick(first,10_000)['credited_ms'],10_000)
        self.assertEqual(self.good(self.call(current,'/study-activity',first))['credited_ms'],0)
        self.assertFalse(self.current_streak()['qualified_today'])
        other,response=start(theory,second)
        self.good(response)
        first['sequence']+=1
        self.assertFalse(self.good(self.call(current,'/study-activity',first))['active'])
        for _ in range(9): self.assertEqual(tick(other,10_000,second)['credited_ms'],10_000)
        remaining=10_000-partial
        self.assertEqual(tick(other,remaining-1,second)['credited_ms'],remaining-1)
        self.assertFalse(self.current_streak()['qualified_today'])
        self.assertEqual(tick(other,1,second)['credited_ms'],1)
        self.assertTrue(self.current_streak()['qualified_today'])
        with connect() as db:
            day=db.execute('SELECT reading_ms FROM account_learning_day WHERE account_id=%s',(owner,)).fetchone()
            self.assertEqual(day['reading_ms'],180_000)
            self.assertEqual(db.execute("SELECT count(*) AS n FROM account_notice_event WHERE account_id=%s AND kind='streak_day'",(owner,)).fetchone()['n'],1)

    def test_video_start_qualifies_immediately_only_with_lecture_access(self):
        email,owner=self.register_owner()
        with connect() as db:
            video=db.execute('''SELECT id FROM video_lecture WHERE metadata_status='youtube' AND embedding_status<>'blocked'
                ORDER BY id LIMIT 1''').fetchone()['id']
        path='/study-activity/video-start'
        packet={'content_id':video}
        self.assertEqual(self.call(self.owner,path,packet).status_code,403)
        self.good(self.call(self.owner,'/activate',{'code':self.issue(self.admin())['code']}))
        self.assertEqual(self.call(self.owner,path,{'content_id':9223372036854775807}).status_code,404)
        self.good(self.owner.get(f'/api/theory/videos/{video}?start=0'))
        self.assertFalse(self.current_streak()['qualified_today'])
        self.assertTrue(self.good(self.call(self.owner,path,packet))['qualified_today'])
        self.assertTrue(self.current_streak()['qualified_today'])
        self.good(self.call(self.owner,path,packet))
        self.good(self.call(self.owner,'/logout'))
        self.good(self.login(self.owner,email))
        self.assertEqual(self.current_streak()['streak'],1)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM account_notice_event WHERE account_id=%s AND kind='streak_day'",(owner,)).fetchone()['n'],1)
            self.assertFalse(db.execute('SELECT 1 FROM account_study_clock WHERE account_id=%s',(owner,)).fetchone())

    def test_reading_itself_qualifies_and_calendar_gaps_reset_the_streak(self):
        _,owner=self.register_owner()
        before=datetime(2026,3,28,21,59,59,tzinfo=timezone.utc)
        after=before+timedelta(seconds=3)
        with connect(write=True) as db, db.transaction():
            # Kyiv midnight on this date is 22:00 UTC, before the shift to summer time.
            credit_interval(db,owner,'Europe/Kyiv',before,178_000)
            self.assertFalse(summary(db,owner,'Europe/Kyiv',before)['qualified_today'])
            credit_interval(db,owner,'Europe/Kyiv',after,4000)
            self.assertEqual(summary(db,owner,'Europe/Kyiv',before)['streak'],1)
            self.assertEqual(summary(db,owner,'Europe/Kyiv',after),{
                'date':after.date()+timedelta(days=1),'qualified_today':False,'streak':1})
            second=after+timedelta(hours=12)
            credit_interval(db,owner,'Europe/Kyiv',second,178_000)
            self.assertEqual(summary(db,owner,'Europe/Kyiv',second)['streak'],2)
            self.assertEqual(summary(db,owner,'Europe/Kyiv',second+timedelta(days=2))['streak'],0)
