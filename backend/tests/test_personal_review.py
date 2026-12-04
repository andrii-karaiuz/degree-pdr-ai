"""The pilot uses real questions and an isolated PostgreSQL account fixture."""
from datetime import date, datetime, timedelta, timezone
import os
from random import Random
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend.app.exam_groups import QUOTAS
from backend.app.exams import ExamStore
from backend.app.personal_review import current_links, pick, study_day
from backend.app.review_queue import verified_links
from backend.tests import test_accounts as fixture

connect = fixture.connect


class Selection(unittest.TestCase):
    def test_short_pool_and_bounded_error_queue(self):
        rows=[{'id':i,'latest_correct':False if i<=8 else None} for i in range(1,12)]
        reason, picked, errors=pick(rows,Random(42))
        self.assertEqual((reason,errors),('mistakes',[1,2,3,4]))
        self.assertEqual(set(picked),{1,2,3,4,9,10,11})
        self.assertEqual(len(set(picked)),len(picked))
        self.assertEqual(pick(rows[:1],Random(42)),('mistakes',[1],[1]))
        self.assertEqual(pick([{'id':9,'latest_correct':True}],Random(42)),('practice',[9],[]))


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class PersonalReview(unittest.TestCase):
    setUpClass=classmethod(fixture.AccountTests.setUpClass.__func__)
    setUp=fixture.AccountTests.setUp
    register=fixture.AccountTests.register_research
    for _helper in ('deliver','client','csrf','call','good','start_otp','verify','login','info','admin','confirm','issue'):
        locals()[_helper]=getattr(fixture.AccountTests,_helper)

    def pilot(self,client,identity=None,categories='B'):
        return self.good(client.get('/api/account/review',params={
            'categories':categories,**({'block_id':identity} if identity else {})}))

    def start(self, client, plan):
        return self.call(client,'/review/plans/'+plan['id']+'/start')

    def position(self, client, plan, index):
        return self.call(client,'/review/plans/'+plan['id']+'/position',{'position':index},method='PUT')

    def answer(self,client,run,identity,correct,mode='practice'):
        with connect() as c:
            option=c.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct=%s LIMIT 1',
                             (identity,correct)).fetchone()['ordinal']
        return self.good(client.post('/api/answers',params={'mode':mode},headers=self.csrf(client),json={'run_id':run['id'],'question_id':identity,
                         'attempt_id':str(uuid4()),'selected_ordinal':option}))

    def finish(self,client,run):
        return self.good(client.post('/api/runs/'+run['id']+'/finish',headers=self.csrf(client)))

    def existing(self,client,ids,correct,run_type='standard'):
        run=self.good(client.post('/api/runs',headers=self.csrf(client),json={
            'request_id':str(uuid4()),'categories':['B'],'size':len(ids),'question_ids':ids,'run_type':run_type}))
        for identity in ids:
            self.answer(client,run,identity,correct)
        self.finish(client,run)

    def make_answers_due(self,owner):
        with connect(write=True) as db:
            db.execute("UPDATE learning_attempt SET answered_at=answered_at-interval '2 days' WHERE profile_id=%s",(owner,))

    def test_adaptive_lesson_repartitions_only_future_questions_and_resumes_theory(self):
        admin=self.admin()
        account=self.info(admin)
        owner=account['id']
        path='/review/lessons/33/start?algorithm=adaptive&categories=B&categories=BE&categories=C&categories=D'
        empty=self.good(admin.get('/api/account/review/lessons?categories=B'))
        self.assertFalse(empty['has_history'])
        self.assertEqual(self.call(admin,path).status_code,409)
        self.existing(admin,[1360,1372,1373,1374,1376,1453,1382,1332,1333],False)
        self.make_answers_due(owner)
        with connect(write=True) as db:
            db.execute("INSERT INTO user_preference(profile_id,categories) VALUES(%s,ARRAY['B','BE','C','D']) "
                       "ON CONFLICT(profile_id) DO UPDATE SET categories=excluded.categories",(owner,))
        preview_url='/api/account/review/preview/'+owner
        comparison=self.good(admin.get(preview_url))
        self.assertEqual(comparison['algorithms'],{'analytical':'analytical-v1','adaptive':'adaptive-v1'})
        self.assertTrue(all(block['selected'] and block['adaptive'] for block in comparison['blocks']))
        with connect() as db:
            self.assertFalse(db.execute('SELECT 1 FROM review_lesson WHERE account_id=%s',(owner,)).fetchone())
            self.assertFalse(db.execute('SELECT 1 FROM review_plan WHERE account_id=%s',(owner,)).fetchone())
            verified={(row['block_id'],row['question_id']) for row in verified_links(db,blocks={b['block_id'] for b in comparison['blocks'] if b['block_id']})}
        identity=self.good(self.call(admin,path))['id']
        url='/api/account/review/lessons/'+identity
        first=self.good(admin.get(url))
        self.assertEqual(first['algorithm_version'],'adaptive-v1')
        budget=first['question_budget']
        self.assertEqual(len(budget),len(set(budget)))
        self.assertGreaterEqual(len(budget),11)
        self.assertEqual(first['progress']['answered'],0)
        self.assertEqual(first['progress']['stage'],1)
        run=self.good(self.start(admin,first['current']['plan']))
        self.assertNotIn('review_timing_allowed',run)
        first_count=len(run['questions'])
        self.assertGreaterEqual(first_count,3)
        self.assertEqual(set(run['review_progress']),{'stage','stages','before','total'})
        for question in run['questions']:
            self.assertIn((first['current']['block_id'],question['id']),verified)
            self.answer(admin,run,question['id'],False)
        self.finish(admin,run)
        second=self.good(admin.get(url))
        current=second['current']
        self.assertEqual(second['progress']['answered'],first_count)
        with connect() as db:
            decision=db.execute('SELECT decision FROM review_plan WHERE id=%s',(current['plan']['id'],)).fetchone()['decision']
        self.assertEqual(decision['adaptation']['reason'],'difficult_stage')
        self.assertEqual(current['decision']['theory'],'full')
        self.assertLess(len(current['plan']['question_ids']),len(run['questions']))
        self.assertEqual(second['question_budget'],budget)
        resumed_run=self.good(self.start(admin,current['plan']))
        input_id=resumed_run['questions'][0]['id']
        with connect() as db:
            ordinal=db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct',
                               (input_id,)).fetchone()['ordinal']
            self.assertFalse(db.execute('SELECT 1 FROM review_schedule WHERE account_id=%s',(owner,)).fetchone())
        submission={'run_id':resumed_run['id'],'question_id':input_id,'attempt_id':str(uuid4()),'selected_ordinal':ordinal}
        for _ in range(2):
            self.good(admin.post('/api/answers',headers=self.csrf(admin),json=submission))
        timing=self.call(admin,'/analytics/answer-time',{'attempt_id':submission['attempt_id'],'bucket':'5_to_15s'})
        self.assertEqual(timing.status_code,403)
        self.assertEqual(self.call(admin,'/analytics/answer-time',{
            'attempt_id':submission['attempt_id'],'bucket':'5_to_15s','coordinates':[[0,1]],
        }).status_code,422)
        self.good(self.call(admin,'/logout'))
        rejoined=self.client()
        self.good(self.login(rejoined,account['email']))
        with connect() as db:
            tomorrow=study_day(db)+timedelta(days=1)
        with patch('backend.app.personal_review.study_day',return_value=tomorrow):
            self.assertEqual(self.good(self.call(rejoined,path))['id'],identity)
        restored=self.good(rejoined.get(url))
        self.assertEqual(restored['current']['plan']['first_unanswered'],1)
        self.assertEqual(restored['progress']['answered'],first_count+1)
        self.assertEqual(current['plan']['id'],restored['current']['plan']['id'])
        store_run=self.good(self.start(rejoined,restored['current']['plan']))
        self.assertEqual(store_run['id'],resumed_run['id'])
        self.assertEqual(len(store_run['answers']),1)
        with connect() as db:
            plans=db.execute('SELECT * FROM review_plan WHERE lesson_id=%s ORDER BY lesson_position',(identity,)).fetchall()
            self.assertCountEqual(budget,[key for plan in plans for key in plan['question_ids']])
            self.assertEqual(str(plans[0]['id']),first['current']['plan']['id'])
            self.assertEqual(plans[0]['question_ids'],first['current']['plan']['question_ids'])
            self.assertFalse(db.execute('SELECT 1 FROM optional_answer_timing WHERE account_id=%s',(owner,)).fetchone())
            self.assertFalse(db.execute('SELECT 1 FROM learning_attempt WHERE profile_id=%s AND elapsed_ms IS NOT NULL',
                                        (owner,)).fetchone())
        detail=restored
        for _ in budget:
            if 'result' in detail:
                break
            stage=detail['current']
            test_run=self.good(self.start(rejoined,stage['plan']))
            saved={answer['question_id'] for answer in test_run['answers']}
            for question in test_run['questions']:
                self.assertIn((stage['block_id'],question['id']),verified)
                if question['id'] not in saved:
                    self.answer(rejoined,test_run,question['id'],True)
            self.finish(rejoined,test_run)
            detail=self.good(rejoined.get(url))
        self.assertEqual(detail['result']['correct']+detail['result']['incorrect'],len(budget))
        self.assertEqual(detail['result']['incorrect'],first_count)
        with connect() as db:
            scheduled=db.execute('SELECT question_id,step FROM review_question_schedule WHERE account_id=%s',(owner,)).fetchall()
            self.assertEqual(len(scheduled),len(budget))
            self.assertEqual({row['step'] for row in scheduled},{-1,0})

    def test_adaptive_timing_requires_both_feature_flag_and_voluntary_consent(self):
        self.config.analytics_policy_version='test-review-v1'
        self.config.analytics_controller='Isolated controller'
        self.config.analytics_privacy_email='privacy@test.invalid'
        self.config.analytics_retention_days=14
        admin=self.admin()
        owner=self.info(admin)['id']
        self.existing(admin,[219],False)
        self.make_answers_due(owner)
        path='/review/lessons/7/start?algorithm=adaptive&categories=B'
        lesson=self.good(self.call(admin,path))['id']
        detail=self.good(admin.get('/api/account/review/lessons/'+lesson))
        run=self.good(self.start(admin,detail['current']['plan']))
        self.assertNotIn('review_timing_allowed',run)
        self.config.adaptive_review_timing_enabled=True
        self.assertNotIn('review_timing_allowed',self.good(self.start(admin,detail['current']['plan'])))
        self.good(self.call(admin,'/analytics-consent',{'granted':True,'policy_version':'test-review-v1'},method='PUT'))
        self.assertTrue(self.good(self.start(admin,detail['current']['plan']))['review_timing_allowed'])
        result=self.answer(admin,run,run['questions'][0]['id'],True)
        body={'attempt_id':result['attempt_id'],'bucket':'5_to_15s'}
        self.config.adaptive_review_timing_enabled=False
        self.assertEqual(self.call(admin,'/analytics/answer-time',body).status_code,403)
        self.config.adaptive_review_timing_enabled=True
        for _ in range(2):
            self.good(self.call(admin,'/analytics/answer-time',body))
        with connect() as db:
            samples=db.execute('SELECT bucket FROM optional_answer_timing WHERE account_id=%s',(owner,)).fetchall()
            self.assertEqual(samples,[{'bucket':'5_to_15s'}])
        self.good(self.call(admin,'/analytics-consent',{'granted':False},method='PUT'))
        self.assertEqual(self.call(admin,'/analytics/answer-time',body).status_code,403)
        with connect() as db:
            self.assertFalse(db.execute('SELECT 1 FROM optional_answer_timing WHERE account_id=%s',(owner,)).fetchone())
            self.assertTrue(db.execute('SELECT 1 FROM learning_attempt WHERE profile_id=%s AND attempt_id=%s',
                                       (owner,body['attempt_id'])).fetchone())

    def test_section_lesson_freezes_order_and_only_schedules_after_the_last_rule(self):
        admin=self.admin()
        account=self.info(admin)
        owner=account['id']
        base='/api/account/review/lessons'
        with connect() as db:
            stop_ids=[link['question_id'] for link in current_links(db)
                      if link['question_id'] in (1360,1372,1373,1374,1376,1453)
                      and db.execute("SELECT question_matches_categories(%s,ARRAY['B']) AS matches",
                                     (link['question_id'],)).fetchone()['matches']]
        self.assertGreaterEqual(len(stop_ids),4)
        self.existing(admin,[1372,1373,1382],False)
        self.make_answers_due(owner)
        listing=self.good(admin.get(base,params={'categories':'B'}))['sections']
        self.assertEqual([(row['section_number'],row['status']) for row in listing],[(33,'new')])
        identity=self.good(self.call(admin,'/review/lessons/33/start?categories=B'))['id']
        self.assertEqual(self.good(self.call(admin,'/review/lessons/33/start?categories=B'))['id'],identity)
        url=base+'/'+identity
        self.assertEqual(self.admin().get(url).status_code,404)
        self.register(self.owner)
        self.assertEqual(self.owner.get(url).status_code,404)
        lesson=self.good(admin.get(url))
        first=lesson['current']
        self.assertEqual(first['locator'],'n2028')
        self.assertNotIn('result',lesson)
        with connect() as db:
            second_plan=str(db.execute('SELECT id FROM review_plan WHERE lesson_id=%s AND lesson_position=1',
                                       (identity,)).fetchone()['id'])
        self.assertEqual(self.start(admin,{'id':second_plan}).status_code,409)
        run=self.good(self.start(admin,first['plan']))
        self.assertEqual([q['id'] for q in run['questions']],first['plan']['question_ids'])
        self.assertEqual(len(run['questions']),4)
        for question in run['questions']:
            self.answer(admin,run,question['id'],True)
        self.assertEqual(self.finish(admin,run)['review'],{'outcome':'passed','due_on':None})
        lesson=self.good(admin.get(url))
        second=lesson['current']
        self.assertEqual((second['locator'],second['plan']['id']),('n2043',second_plan))
        self.assertNotIn('result',lesson)
        second_run=self.good(self.start(admin,second['plan']))
        second_ids=[q['id'] for q in second_run['questions']]
        self.assertGreaterEqual(len(second_ids),2)
        saved=self.answer(admin,second_run,second_ids[0],True)
        with connect(write=True) as db:
            self.assertFalse(db.execute('SELECT 1 FROM review_schedule WHERE account_id=%s',(owner,)).fetchone())
            day=study_day(db)
            yesterday=day-timedelta(days=1)
            db.execute('UPDATE review_lesson SET study_day=%s WHERE id=%s',(yesterday,identity))
            db.execute('UPDATE review_plan SET study_day=%s WHERE lesson_id=%s',(yesterday,identity))
        self.good(self.call(admin,'/logout'))
        rejoined=self.client()
        self.good(self.login(rejoined,account['email']))
        listing=self.good(rejoined.get(base,params={'categories':'A'}))['sections']
        self.assertIn((identity,'active'),[(row['id'],row['status']) for row in listing])
        resume=self.good(rejoined.get(url))
        self.assertEqual(resume['study_day'],str(yesterday))
        self.assertEqual(resume['current']['locator'],'n2043')
        self.assertEqual(resume['current']['plan']['question_ids'],second_ids)
        restored=self.good(self.start(rejoined,resume['current']['plan']))
        self.assertEqual((restored['id'],restored['answers']),(second_run['id'],[saved]))
        self.assertEqual([q['id'] for q in restored['questions']],second_ids)
        self.answer(rejoined,restored,second_ids[1],False)
        for key in second_ids[2:]:
            self.answer(rejoined,restored,key,True)
        finished=self.finish(rejoined,restored)
        self.assertEqual(self.finish(rejoined,restored),finished)
        summary=self.good(rejoined.get(url))['result']
        self.assertEqual((summary['correct'],summary['incorrect'],summary['next_day']),
                         (len(run['questions'])+len(second_ids)-1,1,str(day+timedelta(days=1))))
        self.assertIn('3.4',[rule['sign'] for rule in summary['needs_review']])
        listing=self.good(rejoined.get(base,params={'categories':'B'}))['sections']
        self.assertEqual([(row['id'],row['status']) for row in listing],[(identity,'complete')])
        with connect() as db:
            plans=db.execute('''SELECT p.outcome,p.next_day,count(a.id) AS n
                FROM review_plan p JOIN learning_attempt a ON a.run_id=p.run_id
                WHERE p.lesson_id=%s GROUP BY p.id ORDER BY p.lesson_position''',(identity,)).fetchall()
            self.assertEqual([(row['outcome'],row['n']) for row in plans],[('passed',len(run['questions'])),('mistakes',len(second_ids))])
            self.assertTrue(all(row['next_day'] for row in plans))

    def test_unfinished_review_resumes_across_days_and_only_completion_changes_schedule(self):
        admin=self.admin()
        self.app.state.learning.analytics_origin='learner'
        owner=self.info(admin)['id']
        self.existing(admin,[219,220],True)
        point=next(row for row in self.pilot(admin)['blocks'] if row['locator']=='n311')
        plan=point['plan']
        self.assertIsNone(plan['run_id'])
        run=self.good(self.start(admin,plan))
        self.assertEqual(run['review_position'],0)
        ids=[question['id'] for question in run['questions']]
        with connect() as db:
            before=db.execute('SELECT * FROM review_schedule WHERE account_id=%s AND block_id=%s',(owner,point['block_id'])).fetchone()
        self.assertEqual(admin.post('/api/runs/'+run['id']+'/finish',headers=self.csrf(admin)).status_code,409)
        state=self.pilot(admin,point['block_id'])['blocks'][0]
        self.assertNotIn('result',state)
        self.assertIsNone(state['plan']['completed_at'])
        self.assertIsNone(self.good(self.start(admin,plan))['finished_at'])
        self.assertEqual(self.good(self.position(admin,plan,1)),{'position':1})
        self.assertEqual(self.position(admin,plan,2).status_code,422)
        intruder=self.admin()
        self.assertEqual(self.position(intruder,plan,0).status_code,404)
        self.assertEqual(self.start(intruder,plan).status_code,404)
        self.assertEqual(intruder.get('/api/runs/'+run['id']).status_code,404)

        answer=self.answer(admin,run,ids[0],True)
        duplicate=self.good(admin.post('/api/answers',headers=self.csrf(admin),json={
            'run_id':run['id'],'question_id':ids[0],'attempt_id':answer['attempt_id'],
            'selected_ordinal':answer['selected_ordinal']}))
        self.assertEqual(duplicate,answer)
        self.assertEqual(admin.post('/api/runs/'+run['id']+'/finish',headers=self.csrf(admin)).status_code,409)
        with connect(write=True) as db:
            day=study_day(db)
            prior=day-timedelta(days=1)
            self.assertEqual(db.execute('SELECT * FROM review_schedule WHERE account_id=%s AND block_id=%s',
                                        (owner,point['block_id'])).fetchone(),before)
            db.execute('UPDATE review_plan SET study_day=%s WHERE id=%s',(prior,plan['id']))
        reopened=next(row['plan'] for row in self.pilot(admin,categories='A')['blocks'] if row['locator']=='n311')
        self.assertEqual((reopened['id'],reopened['study_day'],reopened['category_codes']),(plan['id'],str(prior),['B']))
        restored=self.good(self.start(admin,reopened))
        self.assertEqual((restored['id'],restored['review_position'],restored['answers']),(run['id'],1,[answer]))
        self.assertEqual([question['id'] for question in restored['questions']],ids)
        self.answer(admin,run,ids[1],True)
        finished=self.finish(admin,run)
        self.assertEqual(finished['review'],{'outcome':'passed','due_on':str(day+timedelta(days=1))})
        self.assertEqual(self.finish(admin,run),finished)
        result=self.good(admin.get('/api/account/review',params={'categories':'B','block_id':point['block_id'],'result':True}))['blocks'][0]
        self.assertEqual(result['result'],{'correct':2,'incorrect':0})
        self.assertEqual(result['plan']['study_day'],str(prior))
        with connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM learning_attempt WHERE run_id=%s',(run['id'],)).fetchone()['n'],2)
            self.assertEqual(db.execute("""SELECT count(*) AS n FROM account_rating_event WHERE account_id=%s
                AND kind='question' AND subject=ANY(%s)""",(owner,[str(key) for key in ids])).fetchone()['n'],2)

    def test_mastery_stays_at_100_when_later_exam_and_review_answers_are_wrong(self):
        admin=self.admin()
        owner=self.info(admin)['id']
        self.app.state.learning.analytics_origin='learner'
        def assert_topic(count,percent,mistakes):
            topics=self.good(admin.get('/api/me/topics?categories=B'))
            topic=next(row for row in topics if row['code']=='8.2')
            self.assertEqual((topic['question_count'],topic['correct_unique'],topic['progress_percent'],topic['current_mistakes']),
                             (7,count,percent,mistakes))
            stats=self.good(admin.get('/api/me/statistics?categories=B'))
            self.assertEqual(stats['selected']['correct_unique'],sum(row['correct_unique'] for row in topics))
            self.assertEqual(stats['overall']['correct_unique'],count)
        def exam_for(question):
            original=ExamStore.pools
            def known_questions(store,conn,category,catalogue=None):
                groups,unknown=original(store,conn,category,catalogue)
                road=groups['road_rules']
                wanted=next(row for row in road if row['id']==question)
                groups={name:rows[:QUOTAS[name]] for name,rows in groups.items()}
                groups['road_rules']=[wanted]+[row for row in road if row['id']!=question][:QUOTAS['road_rules']-1]
                return groups,unknown
            with patch.object(ExamStore,'pools',known_questions):
                return self.good(admin.post('/api/exams',headers=self.csrf(admin),json={'request_id':str(uuid4()),'category':'B'}))
        assert_topic(0,0,0)
        self.existing(admin,[309,310,311,312,315],True)
        assert_topic(5,71,0)
        self.existing(admin,[315],False)
        assert_topic(5,71,1)
        learning=self.app.state.learning
        scope=learning.scope
        def random_fixture(*args):
            query,params=scope(*args)
            return query.replace('scoped AS MATERIALIZED','category_scope_fixture AS MATERIALIZED')+''',
                scoped AS (SELECT * FROM category_scope_fixture WHERE id=%s)''',params+(313,)
        with patch.object(learning,'scope',random_fixture):
            random_run=self.good(admin.post('/api/runs',headers=self.csrf(admin),json={
                'request_id':str(uuid4()),'categories':['B'],'size':1,'run_type':'random'}))
        self.assertEqual(random_run['run_type'],'random')
        self.answer(admin,random_run,313,True)
        self.finish(admin,random_run)
        assert_topic(6,86,1)
        exam=exam_for(314)
        self.answer(admin,exam,314,True,'exam')
        self.good(admin.post(f"/api/exams/{exam['id']}/finish",headers=self.csrf(admin)))
        assert_topic(7,100,1)
        self.existing(admin,[315],True)
        point=next(row for row in self.pilot(admin)['blocks'] if row['locator']=='n332')
        self.assertEqual(point['plan']['question_ids'],[315])
        run=self.good(self.start(admin,point['plan']))
        self.answer(admin,run,315,True)
        self.assertEqual(self.finish(admin,run)['review']['outcome'],'passed')
        exam=exam_for(315)
        self.answer(admin,exam,315,False,'exam')
        self.good(admin.post(f"/api/exams/{exam['id']}/finish",headers=self.csrf(admin)))
        assert_topic(7,100,1)
        mistakes=self.good(admin.get('/api/me/questions?categories=B&selection_filter=mistakes'))
        self.assertIn(315,[row['id'] for row in mistakes['items']])
        self.good(admin.patch('/api/me/preferences',headers=self.csrf(admin),json={'categories':['B']}))
        tomorrow=self.good(admin.get(f'/api/account/review/preview/{owner}'))
        recommendation=next(row for row in tomorrow['blocks'] if row['locator']=='n332')
        self.assertEqual(recommendation['plan']['reason'],'mistakes')
        self.assertEqual([row['id'] for row in recommendation['selected']],[315])
        with connect(write=True) as db,db.transaction():
            # Move only this fixture's completed plan to the previous day. The exam error remains later.
            day=study_day(db)
            db.execute('UPDATE review_plan SET study_day=%s WHERE id=%s',(day-timedelta(days=1),point['plan']['id']))
            db.execute('UPDATE review_schedule SET due_on=%s WHERE account_id=%s AND block_id=%s',
                       (day+timedelta(days=7),owner,point['block_id']))
        point=next(row for row in self.pilot(admin)['blocks'] if row['locator']=='n332')
        self.assertEqual(point['plan']['mistake_ids'],[315])
        run=self.good(self.start(admin,point['plan']))
        self.answer(admin,run,315,False)
        result=self.finish(admin,run)['review']
        self.assertEqual(result,{'outcome':'mistakes','due_on':str(day+timedelta(days=1))})
        assert_topic(7,100,1)
        with connect() as db:
            event=db.execute("""SELECT count(*) AS n,sum(points) AS points FROM account_rating_event
                WHERE account_id=%s AND kind='question' AND subject='315'""",(owner,)).fetchone()
            self.assertEqual(event,{'n':1,'points':1})

    def test_tomorrow_preview_is_admin_only_read_only_and_uses_the_selected_accounts_history(self):
        self.register(self.owner)
        owner=self.info(self.owner)['id']
        admin=self.admin()
        self.good(self.owner.patch('/api/me/preferences',headers=self.csrf(self.owner),json={'categories':['B']}))
        self.existing(self.owner,[219,220],True)
        self.existing(self.owner,[315],False)
        path=f'/api/account/review/preview/{owner}'
        self.assertEqual(self.owner.get(path).status_code,403)
        self.assertEqual(admin.get(f'/api/account/review/preview/{uuid4()}').status_code,404)
        def saved(db):
            return {table:db.execute(f'SELECT * FROM {table} WHERE {column}=%s',(owner,)).fetchall()
                    for table,column in (('learner_account','id'),('user_preference','profile_id'),
                    ('learning_attempt','profile_id'),('learning_run','profile_id'),('account_rating_event','account_id'),
                    ('review_plan','account_id'),('review_schedule','account_id'),('review_theory_seen','account_id'))}
        with connect() as db:
            before=saved(db)
            day=study_day(db)+timedelta(days=1)
        preview=self.good(admin.get(path))
        self.assertTrue(preview['simulation'])
        self.assertEqual(preview['study_day'],str(day))
        self.assertEqual([row['locator'] for row in preview['blocks']],['n332'])
        categories=preview['categories']
        self.assertEqual(categories,['B'])
        self.assertEqual([row['source_key'] for row in preview['blocks'][0]['selected'] if row['mistake']],['8.2:7'])
        self.assertEqual({row['reason'] for row in preview['queue'] if row['question_id'] in (219,220)},
                         {'no_schedule'})
        repeated=self.good(admin.get(path))
        self.assertGreaterEqual(repeated['comparison']['as_of'],preview['comparison']['as_of'])
        def without_clock(value):
            if isinstance(value,dict):
                return {key:without_clock(item) for key,item in value.items() if key!='as_of'}
            if isinstance(value,list):
                return [without_clock(item) for item in value]
            return value
        self.assertEqual(without_clock(preview),without_clock(repeated))
        self.assertEqual(self.good(admin.get('/api/account/review/preview/'+self.info(admin)['id']))['blocks'],[])
        with connect() as db:
            self.assertEqual(before,saved(db))
        with patch('backend.app.personal_review.study_day',return_value=day):
            lesson=self.good(self.call(self.owner,'/review/lessons/8/start?categories=B'))
        with connect() as db:
            plans=db.execute('SELECT question_ids FROM review_plan WHERE lesson_id=%s ORDER BY lesson_position',(lesson['id'],))
            self.assertEqual([key for plan in plans for key in plan['question_ids']],
                             [q['id'] for block in preview['blocks'] for q in block['selected']])

    def test_access_empty_history_links_and_reloading_the_same_run(self):
        self.assertEqual(self.owner.get('/api/account/review?categories=B').status_code,401)
        self.register(self.owner)
        self.assertEqual(self.owner.get('/api/account/review?categories=B').status_code,403)
        admin=self.admin()
        self.assertEqual(self.pilot(admin)['blocks'],[])
        self.assertFalse(self.pilot(admin)['has_history'])
        self.existing(admin,[1372],True)
        today=self.pilot(admin)
        self.assertEqual(len(today['blocks']),1)
        self.assertTrue(all(row['plan']['reason']=='practice' and len(row['plan']['question_ids'])==2 for row in today['blocks']))
        stop=next(item for item in today['blocks'] if item['locator']=='n2028')
        detail=self.pilot(admin,stop['block_id'])['blocks'][0]
        self.assertIn(stop['block_id'],self.good(admin.get('/api/account/review/blocks'))['blocks'])
        rules=detail['material']['rules']
        self.assertEqual([rule['locator'] for rule in rules],['n2028','n2027','n2036','n2384'])
        self.assertTrue(rules[0]['illustrations'])
        section=self.good(admin.get('/api/theory/sections/33'))['section']
        exact=next(point for point in section['blocks'] if point['locator']=='n2028')
        self.assertEqual(exact['id'],stop['block_id'])
        self.assertTrue(exact['illustrations'])
        video=detail['video']
        self.assertEqual((video['start_seconds'],video['end_seconds']),(5700,5770))
        self.good(admin.get(f"/api/theory/videos/{video['video_id']}?start={video['start_seconds']}&end={video['end_seconds']}"))
        plan=detail['plan']
        self.assertEqual(self.start(self.owner,plan).status_code,404)
        another=self.admin()
        self.assertEqual(self.start(another,plan).status_code,404)
        run=self.good(self.start(admin,plan))
        self.assertEqual([q['id'] for q in run['questions']],plan['question_ids'])
        for question in run['questions']:
            self.assertTrue(question['images'])
            for image in question['images']:
                self.assertEqual(set(image),{'id','ordinal','url'})
                self.assertEqual(admin.get(image['url']).status_code,200)
        self.answer(admin,run,plan['question_ids'][0],True)
        resumed=self.good(self.start(admin,plan))
        self.assertEqual(resumed['id'],run['id'])
        self.assertEqual(len(resumed['answers']),1)
        self.assertEqual(self.pilot(another)['blocks'],[])

    def test_demonstration_answers_never_create_training_history_or_schedule(self):
        admin=self.admin()
        owner=self.info(admin)['id']
        self.register(self.owner)
        self.assertEqual(self.owner.get('/api/account/review/demo?categories=B').status_code,403)
        self.assertEqual(self.owner.get('/api/account/review/mapping?q=1372').status_code,403)
        block=self.good(admin.get('/api/account/review/demo?categories=B'))['blocks'][0]
        prefix=f"/review/demo/{block['block_id']}"
        questions=self.good(admin.get('/api/account'+prefix+'/questions?categories=B'))['questions']
        self.assertEqual([question['id'] for question in questions],block['question_ids'])
        for question in questions:
            self.assertNotIn('is_correct',question['options'][0])
            reply=self.good(self.call(admin,prefix+'/answer?categories=B',{'question_id':question['id'],'ordinal':1}))
            self.assertFalse(reply['history_saved'])
        self.assertEqual(self.pilot(admin)['blocks'],[])
        with connect() as db:
            for table,column in (('review_plan','account_id'),('review_schedule','account_id'),
                                 ('review_theory_seen','account_id'),('learning_run','profile_id'),
                                 ('learning_attempt','profile_id'),('account_rating_event','account_id')):
                self.assertFalse(db.execute(f'SELECT 1 FROM {table} WHERE {column}=%s',(owner,)).fetchone())

    def test_theory_access_can_add_only_the_rules_really_opened(self):
        admin=self.admin()
        blocks=self.good(admin.get('/api/account/review/demo?categories=B'))['blocks']
        ids={b['locator']:b['block_id'] for b in blocks}
        self.good(admin.get('/api/theory/sections/33'))
        self.assertEqual(self.pilot(admin)['blocks'],[])
        for point in ('n2028','n2043'):
            self.good(admin.put('/api/theory/progress',headers=self.csrf(admin),json={'block_id':ids[point]}))
        self.assertEqual({b['locator'] for b in self.pilot(admin)['blocks']},{'n2028','n2043'})

    def test_clean_history_mistakes_small_blocks_and_exact_source_filter(self):
        admin=self.admin()
        self.existing(admin,[1372,1373],False)
        self.existing(admin,[1382,1383,1384],True)
        rows={row['locator']:row for row in self.pilot(admin)['blocks']}
        stop=rows['n2028']['plan']
        self.assertEqual((stop['reason'],set(stop['mistake_ids'])),('mistakes',{1372,1373}))
        with connect() as db:
            confirmed={row['question_id'] for row in current_links(db,rows['n2028']['block_id'])}
            pool=db.execute('''SELECT question_id FROM review_pilot_link WHERE block_id=%s
                AND question_matches_categories(question_id,ARRAY['B'])''',(rows['n2028']['block_id'],)).fetchall()
        self.assertEqual(len(stop['question_ids']),min(len(pool),6))
        self.assertEqual(len(set(stop['question_ids'])),len(stop['question_ids']))
        self.assertTrue(set(stop['question_ids']).issubset(confirmed))
        self.assertEqual(rows['n2043']['plan']['reason'],'practice')
        self.assertEqual(len(rows['n2043']['plan']['question_ids']),2)

    def test_interval_growth_failure_and_idempotence(self):
        admin=self.admin()
        self.existing(admin,[1372],True)
        owner=self.info(admin)['id']
        block=next(item for item in self.pilot(admin)['blocks'] if item['locator']=='n2028')
        identity=block['block_id']
        def reset_day():
            # Only move the test account’s plan history. No server clock change or real profile.
            with connect(write=True) as db,db.transaction():
                day=study_day(db)
                previous=db.execute('SELECT min(study_day) AS first FROM review_plan WHERE account_id=%s AND block_id=%s',
                                    (owner,identity)).fetchone()['first']
                db.execute('UPDATE review_plan SET study_day=%s WHERE account_id=%s AND block_id=%s AND study_day=%s',
                           (previous-timedelta(days=1),owner,identity,day))
                db.execute('UPDATE review_schedule SET due_on=%s WHERE account_id=%s AND block_id=%s',(day,owner,identity))
        def complete(correct,interval,outcome):
            payload=self.pilot(admin,identity)
            plan=payload['blocks'][0]['plan']
            run=self.good(self.start(admin,plan))
            for question in run['questions']:
                self.answer(admin,run,question['id'],correct)
            result=self.finish(admin,run)['review']
            self.assertEqual(result,{'outcome':outcome,'due_on':str(date.fromisoformat(payload['study_day'])+timedelta(days=interval))})
            self.assertEqual(self.finish(admin,run)['review'],result)
            self.assertEqual(self.pilot(admin,identity)['blocks'][0]['plan']['outcome'],outcome)
            return run
        for interval in (1,3,7,14,30):
            complete(True,interval,'passed')
            reset_day()
        lost=complete(False,1,'mistakes')
        reset_day()
        previous=self.good(admin.get('/api/account/review',params={'block_id':identity,'result':True}))['blocks'][0]
        self.assertEqual(previous['plan']['run_id'],lost['id'])
        self.assertEqual(previous['result'],{'correct':0,'incorrect':len(lost['questions'])})
        plan=self.pilot(admin,identity)['blocks'][0]['plan']
        self.assertEqual(set(plan['mistake_ids']),{q['id'] for q in lost['questions']})
        complete(True,30,'passed')
        with connect() as db:
            self.assertEqual(db.execute('SELECT step FROM review_schedule WHERE account_id=%s AND block_id=%s',(owner,identity)).fetchone()['step'],4)

    def test_study_day_boundaries_in_kyiv(self):
        with connect() as db:
            for before,after in ((datetime(2026,1,2,0,0,tzinfo=timezone.utc),
                                  date(2026,1,2)),(datetime(2026,7,1,23,0,tzinfo=timezone.utc),date(2026,7,2))):
                self.assertEqual(study_day(db,before-timedelta(seconds=1)),after-timedelta(days=1))
                self.assertEqual(study_day(db,before),after)

    def test_mapping_edit_requires_confirmation_and_keeps_drafts_out_of_the_plan(self):
        admin=self.admin()
        self.existing(admin,[1332],True)
        block=next(item for item in self.pilot(admin)['blocks'] if item['locator']=='n2054')
        identity=block['block_id']
        path=f'/review/mapping/{identity}'
        source={'question_id':1372,'kind':'additional','status':'candidate',
                'rationale':'Ізольована чернетка для перевірки прав модератора.'}
        self.assertEqual(self.call(admin,path,source,method='PUT').status_code,403)
        self.confirm(admin)
        self.assertEqual(self.call(admin,path,{**source,'question_id':9223372036854775807},method='PUT').status_code,404)
        try:
            self.good(self.call(admin,path,source,method='PUT'))
            with connect() as db:
                self.assertNotIn(source['question_id'],{q['question_id'] for q in current_links(db,identity)})
            detail=self.good(admin.get('/api/account/review/mapping/question/1372'))
            self.assertTrue(any(link['block_id']==identity and link['status']=='needs_review' for link in detail['links']))
        finally:
            with connect(write=True) as db:
                db.execute('DELETE FROM review_pilot_link WHERE block_id=%s AND question_id=%s AND status=%s',
                           (identity,source['question_id'],'candidate'))

    def test_whole_bank_editor_checks_exact_sources_and_keeps_existing_lessons(self):
        self.register(self.owner)
        admin=self.admin()
        root='/api/account/review/mapping'
        self.assertEqual(self.owner.get(root+'/question/25').status_code,403)
        page=self.good(admin.get(root,params={'q':'25'}))
        self.assertEqual([row['id'] for row in page['items']],[25])
        self.assertEqual(self.good(admin.get(root))['total'],2332)
        detail=self.good(admin.get(root+'/question/25'))
        self.assertEqual(sum(option['is_correct'] for option in detail['options']),1)
        match=next(link for link in detail['links'] if link['rule']['locator']=='n1352')
        block=match['block_id']
        path=f'/review/mapping/{block}'
        source={'question_id':25,'kind':'primary','status':'verified','rationale':
                'Визначення проїзної частини прямо визначає, для яких транспортних засобів вона призначена.'}
        self.confirm(admin)
        self.assertEqual(self.call(admin,path,source,method='PUT').status_code,422)
        payload={**source,'content_checked':True,'question_sha256':detail['question_sha256'],
                 'block_sha256':match['rule']['block_sha256']}
        self.assertEqual(self.call(admin,path,{**payload,'block_sha256':'0'*64},method='PUT').status_code,409)
        self.existing(self.owner,[25],False)
        self.make_answers_due(self.info(self.owner)['id'])
        lesson_id=self.good(self.call(self.owner,'/review/lessons/1/start?categories=B'))['id']
        lesson_url='/api/account/review/lessons/'+lesson_id
        active=self.good(self.owner.get(lesson_url))['current']
        self.assertEqual(active['block_id'],block)
        with connect() as db:
            before=db.execute('SELECT * FROM review_plan ORDER BY id').fetchall()
            history=db.execute('SELECT count(*) FROM learning_attempt').fetchone()
        try:
            self.good(self.call(admin,path,payload,method='PUT'))
            self.assertEqual(self.good(admin.get(root+'/question/25'))['links'][0]['origin'],'administrator')
            self.good(self.call(admin,path,{**payload,'status':'excluded','content_checked':False},method='PUT'))
            self.assertEqual(self.good(self.owner.get(lesson_url))['current'],active)
            with connect() as db:
                self.assertFalse(verified_links(db,questions=[25]))
                self.assertEqual(db.execute('SELECT * FROM review_plan ORDER BY id').fetchall(),before)
                self.assertEqual(db.execute('SELECT count(*) FROM learning_attempt').fetchone(),history)
        finally:
            with connect(write=True) as db:
                db.execute('DELETE FROM review_pilot_link WHERE block_id=%s AND question_id=25',(block,))
