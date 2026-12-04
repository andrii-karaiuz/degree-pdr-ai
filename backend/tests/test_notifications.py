"""Run notification integration tests only in the named isolated PostgreSQL."""
from datetime import datetime, timedelta, timezone
import os
import unittest
from uuid import uuid4

from backend.app.learning_streak import summary
from backend.app.notification_delivery import deliver_pending, local_day, schedule_reminders
from backend.tests import test_accounts as fixture
from backend.tests import test_users_rating as rating_fixture

connect = fixture.connect


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class Notifications(unittest.TestCase):
    setUpClass=classmethod(fixture.AccountTests.setUpClass.__func__)
    for _helper in ('deliver','client','csrf','call','good','start_otp','verify','login','info','admin','confirm','issue'):
        locals()[_helper]=getattr(fixture.AccountTests,_helper)
    for _helper in ('start_practice','topic','answer','finish','complete_topic','exam'):
        locals()[_helper]=getattr(rating_fixture.UsersRating,_helper)

    def setUp(self):
        fixture.AccountTests.setUp(self)
        self.app.state.learning.analytics_origin='learner'
        self.pool=self.app.state.learning.pool

    def register(self, client):
        email=fixture.AccountTests.register(self,client)
        owner=self.info(client)['id']

        def remove_from_audiences():
            with connect(write=True) as db:
                db.execute('UPDATE learner_account SET is_test=true WHERE id=%s',(owner,))
        self.addCleanup(remove_from_audiences)
        return email

    def inbox(self, client, **params):
        return self.good(client.get('/api/account/notifications',params=params))

    def titles(self, client, **params):
        return [item['title'] for item in self.inbox(client,limit=50,**params)['items']]

    def settings(self,client,**changes):
        data=self.good(client.get('/api/account/notification-settings'))
        if changes:
            saved={key:value for key,value in data['settings'].items() if key!='timezone'}
            data=self.good(self.call(client,'/notification-settings',{**saved,**changes},'PATCH'))
        return data

    def test_private_inbox_forum_security_and_admin_deep_links(self):
        self.register(self.owner)
        email=self.info(self.owner)['email']
        owner=self.info(self.owner)['id']
        other=self.client()
        self.register(other)
        admin=self.admin()
        deliver_pending(self.pool,1000)
        self.assertEqual(self.client().get('/api/account/notifications').status_code,401)

        question={'title':'Як підготуватися до реєстрації на іспит?',
                  'question':'Підкажіть, будь ласка, як записатися на тренувальний іспит.','consent':True}
        response=self.call(self.owner,'/forum',question)
        self.assertEqual(response.status_code,201,response.text)
        topic=response.json()['id']
        review='/admin/forum/questions/'+topic
        self.good(self.call(admin,review,{'revision':1,'status':'answered','answer':'Чернетка відповіді.'},'PATCH'))
        deliver_pending(self.pool,1000)
        heading='На ваше запитання у форумі відповіли'
        self.assertNotIn(heading,self.titles(self.owner))
        staff=next(item for item in self.inbox(admin)['items'] if item['href']=='#admin/forum/'+topic)
        self.assertEqual(staff['category'],'admin')
        self.assertNotIn(staff['title'],self.titles(other))

        published={'revision':2,'status':'published','answer':'Відкрийте розділ тренувального іспиту.','privacy_reviewed':True}
        self.good(self.call(admin,review,published,'PATCH'))
        self.assertEqual(self.call(admin,review,published,'PATCH').status_code,409)
        deliver_pending(self.pool,1000);deliver_pending(self.pool,1000)
        self.assertEqual(self.titles(self.owner).count(heading),1)
        notice=next(item for item in self.inbox(self.owner)['items'] if item['title']==heading)
        self.assertEqual(notice['href'],'#parameters/forum/'+topic)
        self.assertIsNone(notice['read_at'])
        self.assertEqual(self.call(other,f'/notifications/{notice["id"]}/read').status_code,404)
        self.assertEqual(self.call(other,f'/notifications/{staff["id"]}/read').status_code,404)
        self.assertEqual(self.call(self.owner,f'/notifications/{notice["id"]}',method='DELETE').status_code,404)
        self.assertEqual(self.owner.post(f'/api/account/notifications/{notice["id"]}/read').status_code,403)

        second,third,fourth=self.client(),self.client(),self.client()
        self.good(self.login(second,email));self.good(self.login(third,email))
        self.assertEqual(self.login(fourth,email).status_code,409)
        for _ in range(4):self.assertEqual(self.login(fourth,email,'Wrong test password 9').status_code,401)
        for _ in range(3):self.assertEqual(self.call(self.owner,'/activate',{'code':'00000000'}).status_code,422)
        self.good(self.call(self.owner,'/leaderboard-nickname',{'nickname':'BlyatDriver'},'PATCH'))
        deliver_pending(self.pool,1000)
        self.assertEqual(self.titles(self.owner).count('Підключено довірений пристрій'),3)
        self.assertEqual(self.titles(second).count('Вхід із нового пристрою зупинено'),1)
        staff_titles=self.titles(admin)
        for title in ('Підключено третій довірений пристрій','Спроба входу з четвертого пристрою',
                      'Повторні невдалі спроби входу','Повторні помилки активації коду','Публічне ім’я потребує перевірки'):
            self.assertIn(title,staff_titles)
        self.assertTrue(any(item['href']=='#admin/devices/'+owner for item in self.inbox(admin)['items']))

        result=self.good(self.call(self.owner,f'/notifications/{notice["id"]}/read'))
        self.assertEqual(self.good(self.call(second,f'/notifications/{notice["id"]}/read')),result)
        self.assertNotIn(heading,self.titles(second,unread=True))
        self.good(self.call(second,'/notifications/read'))
        self.assertEqual(self.inbox(self.owner)['unread_count'],0)
        self.good(self.call(self.owner,'/logout'))
        self.good(self.login(self.owner,email))
        self.assertIn(heading,self.titles(self.owner))

    def test_announcement_preview_consent_audience_retry_and_dismissal(self):
        self.register(self.owner)
        other=self.client()
        self.register(other)
        self.settings(other,news=True)
        admin=self.admin()
        self.assertFalse(self.settings(self.owner)['settings']['news'])
        self.good(self.call(other,'/activate',{'code':self.issue(admin)['code']}))
        data={'title':'Нове тренування '+uuid4().hex[:8], 'body':'Навчайтеся у зручний для вас час.',
              'href':'#tests/topics','category':'promotion','audience':'pro'}
        self.assertEqual(self.call(other,'/admin/announcements/preview',data).status_code,403)
        for href in ('javascript:alert(1)','https://private@example.test','//example.test'):
            self.assertEqual(self.call(admin,'/admin/announcements/preview',{**data,'href':href}).status_code,422)
        preview=self.good(self.call(admin,'/admin/announcements/preview',data))
        self.assertGreaterEqual(preview['recipient_count'],1)
        action={**data,'id':str(uuid4())}
        result=self.good(self.call(admin,'/admin/announcements',action))
        self.assertEqual(result,self.good(self.call(admin,'/admin/announcements',action)))
        self.assertEqual(self.call(admin,'/admin/announcements',{**action,'title':'Змінений заголовок'}).status_code,409)
        self.assertNotIn(data['title'],self.titles(self.owner))
        item=next(item for item in self.inbox(other)['items'] if item['title']==data['title'])
        self.assertTrue(item['dismissible'])
        self.assertEqual(self.titles(other).count(data['title']),1)
        self.good(self.call(other,f'/notifications/{item["id"]}',method='DELETE'))
        self.assertNotIn(data['title'],self.titles(other))
        self.assertEqual(self.good(self.call(admin,'/admin/announcements',action)),result)
        self.assertNotIn(data['title'],self.titles(other))
        deliver_pending(self.pool,1000)
        self.assertIn('Доступ PRO активовано',self.titles(other))

    def test_distinct_practice_across_calendar_days_and_durable_reminders(self):
        self.register(self.owner)
        owner=self.info(self.owner)['id']
        self.assertNotIn('daily_goal',self.settings(self.owner)['settings'])
        self.assertEqual(self.settings(self.owner)['settings']['reminder_time'],'19:00')
        invalid={**self.settings(self.owner)['settings'],'reminder_time':'02:00'}
        invalid.pop('timezone')
        self.assertEqual(self.call(self.owner,'/notification-settings',invalid,'PATCH').status_code,422)
        # Use real run memberships, with synthetic practice timestamps in the isolated database.
        first=datetime(2026,3,28,18,15,tzinfo=timezone.utc)

        def run(size, ids=None):
            return self.good(self.owner.post('/api/runs',headers=self.csrf(self.owner),json={
                'request_id':str(uuid4()),'categories':['B'],'size':size,'selection_filter':'all',
                **({'question_ids':ids} if ids else {}),
            }))

        source=run(10)
        ids=[question['id'] for question in source['questions']]

        def answers(practice, stamp, count):
            with connect(write=True) as db, db.transaction():
                for query in practice['questions'][:count]:
                    db.execute('''INSERT INTO learning_attempt(profile_id,attempt_id,run_id,question_id,
                        selected_ordinal,correct_ordinal,answered_at) VALUES(%s,%s,%s,%s,1,2,%s)''',
                        (owner,uuid4(),practice['id'],query['id'],stamp))

        answers(source,first,10)
        answers(run(10,ids),first+timedelta(hours=1),10)
        for delta in range(1,30): answers(run(10,ids),first+timedelta(days=delta),10)
        partial=first+timedelta(days=30)
        answers(run(10,ids),partial,2)
        with connect() as db:
            self.assertEqual(summary(db,owner,'Europe/Kyiv',partial)['streak'],30)
            self.assertEqual(db.execute('SELECT answered FROM account_learning_day WHERE account_id=%s AND local_day=%s',
                                       (owner,first.date())).fetchone()['answered'],10)
            self.assertEqual(local_day(db,'Europe/Kyiv',datetime(2026,3,29,21,30,tzinfo=timezone.utc)).isoformat(),'2026-03-30')
            self.assertEqual(local_day(db,'America/New_York',datetime(2026,3,29,21,30,tzinfo=timezone.utc)).isoformat(),'2026-03-29')
        deliver_pending(self.pool,1000);deliver_pending(self.pool,1000)
        for title in ('3 дні поспіль!','7 днів поспіль!','14 днів поспіль!','30 днів поспіль!'):
            self.assertEqual(self.titles(self.owner).count(title),1)
        schedule_reminders(self.pool,first)
        schedule_reminders(self.pool,partial)
        schedule_reminders(self.pool,partial+timedelta(minutes=10))
        title='Твоя серія триває! 🔥'
        self.assertEqual(self.titles(self.owner).count(title),1)
        night=partial+timedelta(hours=7)
        def scheduled_during_scenario():
            with connect() as db:
                keys=[f'reminder:{local_day(db,"Europe/Kyiv",stamp)}'
                      for stamp in (first,partial,night,partial+timedelta(days=1))]
                return db.execute('''SELECT count(*) AS n FROM account_notification
                    WHERE account_id=%s AND event_key=ANY(%s)''',(owner,keys)).fetchone()['n']
        schedule_reminders(self.pool,night)
        self.assertEqual(scheduled_during_scenario(),1)
        self.settings(self.owner,reminders=False)
        schedule_reminders(self.pool,partial+timedelta(days=1))
        self.assertEqual(scheduled_during_scenario(),1)

    def test_first_topic_first_hundred_and_passed_exam_have_real_proof(self):
        self.register(self.owner)
        owner=self.info(self.owner)['id']
        perfect=self.complete_topic()
        failed=self.exam(False)
        passed=self.exam()
        with connect() as db:
            before=db.execute('SELECT unique_questions FROM account_rating_totals WHERE account_id=%s',
                              (owner,)).fetchone()['unique_questions']
        self.assertLess(before,100)
        training=self.start_practice(size=100-before,selection_filter='new')
        for index in range(len(training['questions'])):
            self.good(self.answer(training,index,correct=index!=0)[0])
        for completed in (perfect,failed,passed,training):
            self.finish(completed)
        with connect() as db:
            snapshot=db.execute('SELECT unique_questions,perfect_topics,passed_exams,points FROM account_rating_totals WHERE account_id=%s',
                                (owner,)).fetchone()
        self.assertEqual(snapshot,{'unique_questions':100,'perfect_topics':1,'passed_exams':1,'points':108})
        deliver_pending(self.pool,1000);deliver_pending(self.pool,1000)
        titles=self.titles(self.owner)
        for title in ('Перші 100 унікальних запитань!','Перша тема без помилок!','Тренувальний іспит складено!'):
            self.assertEqual(titles.count(title),1)
        with connect() as db:
            self.assertEqual(db.execute('SELECT unique_questions,perfect_topics,passed_exams,points FROM account_rating_totals WHERE account_id=%s',
                                        (owner,)).fetchone(),snapshot)
