"""Expert adaptation policy and the real consent-gated planning path."""
from datetime import datetime, timedelta, timezone
import os
import unittest
from uuid import uuid4

from backend.app.adaptive_review import Stage
from backend.app.review_learning_state import (apply_behavior, behavior_context, behavior_visits, question_history,
    retained_behavior, rule_state)
from backend.tests import test_accounts as accounts, test_personal_review as shared


NOW=datetime(2026,11,25,12,tzinfo=timezone.utc)


def visit(question,correct,**values):
    return {'question_id':question,'is_correct':correct,'views':1,'interruptions':0,'wall_ms':9000,
            'active_ms':8000,'illustrated':False,'options':3,'text_length':225,'skipped':False,'explanation':False,
            'run_id':values.pop('run_id',question),**values}


class LearningStatePolicy(unittest.TestCase):
    def test_distinct_comparators_and_repeated_slow_wrong(self):
        baseline=[visit(key,True) for key in range(1,6)]
        errors=[visit(11,False,wall_ms=18000,active_ms=17000),visit(12,False,wall_ms=18000,active_ms=17000)]
        self.assertEqual(behavior_context(baseline+errors,{'2':{11,12}})['2']['flags'],['slow_wrong'])
        for change in ({'illustrated':True},{'text_length':410},{'options':4},{'interruptions':1},{'views':2},
                       {'wall_ms':40000},{'is_correct':True},{'run_id':11}):
            with self.subTest(change=change):
                self.assertEqual(behavior_context(baseline+[errors[0],{**errors[1],**change}],{'2':{11,12}})['2']['flags'],[])
        self.assertEqual(behavior_context(baseline[:4]+errors,{'2':{11,12}})['2']['flags'],[])

    def test_context_needs_repetition_and_a_primary_difficulty(self):
        items=[visit(11,False,explanation=True,skipped=True),visit(12,False,explanation=True,skipped=True)]
        flags=behavior_context(items,{'2':{11,12}})
        self.assertEqual(flags['2']['flags'],['repeated_skips','explanations_after_errors'])
        self.assertEqual(behavior_context(items[:1],{'2':{11,12}})['2']['flags'],[])
        self.assertEqual(behavior_context([visit(11,True,explanation=True,hovers=200,backwards=15,images=12,wall_ms=60000)],
                                         {'2':{11}})['2']['flags'],[])
        self.assertEqual(rule_state([],[],{})['confidence'],'insufficient')

        def stage(rule,key,state,day):
            return Stage(rule,[key],[key],{'learning_state':{'due_on':day},
                'coaching':{'rules':{str(rule):{'state':state}},'state':state},
                'curriculum':{'rules':[rule]}})
        due='2026-11-25'
        first=stage(1,10,'difficult',due)
        neutral=stage(2,11,'neutral',due)
        expiration=(NOW+timedelta(days=1)).isoformat()
        unchanged=apply_behavior([first,neutral],'available',flags,expiration,NOW,{2:{'images':7}})
        self.assertEqual([item.block_id for item in unchanged],[1,2])
        self.assertFalse(unchanged[1].decision['behavior']['guided_theory'])
        difficult=stage(2,11,'difficult',due)
        changed=apply_behavior([first,difficult],'available',flags,expiration,NOW,{2:{'images':7}})
        self.assertEqual([item.block_id for item in changed],[2,1])
        self.assertTrue(changed[0].decision['behavior']['guided_theory'])
        self.assertTrue(changed[0].decision['behavior']['priority_changed'])
        self.assertIsNone(retained_behavior(changed[0].decision,'not_authorized',NOW,NOW))
        self.assertIsNone(retained_behavior(changed[0].decision,'available',NOW+timedelta(days=2),NOW))
        self.assertIsNone(retained_behavior(changed[0].decision,'available',NOW,NOW+timedelta(seconds=10)))
        later=stage(2,11,'difficult','2026-11-26')
        same=apply_behavior([first,later],'available',flags,expiration,NOW,{})
        self.assertEqual([item.block_id for item in same],[1,2])


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class BehaviorRoutes(unittest.TestCase):
    setUpClass=classmethod(accounts.AccountTests.setUpClass.__func__)
    setUp=accounts.AccountTests.setUp
    register=accounts.AccountTests.register_research
    for _name in ('deliver','client','csrf','call','good','start_otp','verify','login','info','admin'):
        locals()[_name]=getattr(accounts.AccountTests,_name)
    for _name in ('answer','finish','start'):
        locals()[_name]=getattr(shared.PersonalReview,_name)

    def prepare(self, client):
        self.config.behavior_review_enabled=True
        self.config.learning_analytics_version='isolated-review-behavior-v1'
        self.config.analytics_controller='Isolated test controller'
        self.config.analytics_privacy_email='privacy@test.invalid'
        self.config.analytics_retention_days=14
        owner=self.info(client)['id']
        self.good(self.call(client,'/analytics-consent',{'granted':True,
            'policy_version':self.config.learning_analytics_version},'PUT'))
        for key,another in ((25,58),(58,25),(29,36),(36,29)):
            for _ in range(2):
                run=self.good(client.post('/api/runs',headers=self.csrf(client),json={
                    'request_id':str(uuid4()),'categories':['B'],'size':2,'question_ids':[key,another]}))
                self.answer(client,run,key,False)
                self.finish(client,run)
        with accounts.connect(write=True) as db,db.transaction():
            self.assertEqual(db.info.dbname,accounts.DATABASE)
            db.execute("UPDATE analytics_consent SET granted_at=now()-interval '4 days' WHERE account_id=%s",(owner,))
            db.execute("""UPDATE learning_run SET started_at=started_at-interval '2 days 20 seconds',
                finished_at=finished_at-interval '2 days'+interval '2 seconds' WHERE profile_id=%s""",(owner,))
            db.execute("UPDATE learning_attempt SET answered_at=answered_at-interval '2 days' WHERE profile_id=%s",(owner,))
            db.execute("INSERT INTO user_preference(profile_id,categories) VALUES(%s,ARRAY['B']) ON CONFLICT DO NOTHING",(owner,))
            db.execute("""INSERT INTO learning_interaction(account_id,event_id,run_id,question_id,version,policy_version,
                observed_at,received_at,expires_at,kind,destination_id,mouse_supported)
                SELECT a.profile_id,gen_random_uuid(),a.run_id,a.question_id,1,%s,
                    a.answered_at + e.offset_seconds*interval '1 second',
                    a.answered_at + interval '40 seconds',now()+interval '7 days',e.kind,
                    CASE WHEN kind='move' THEN CASE a.question_id WHEN 25 THEN 58 ELSE 25 END END,
                    CASE WHEN kind='view' THEN false END
                FROM learning_attempt a CROSS JOIN (VALUES ('view',-12),('move',-6),('explanation',1)) e(kind,offset_seconds)
                WHERE a.profile_id=%s AND a.question_id IN (25,58)""",
                (self.config.learning_analytics_version,owner))
        return owner

    def test_comparison_and_withdrawal_keep_exact_active_plan(self):
        email=self.register(self.owner)
        owner=self.prepare(self.owner)
        admin=self.admin()
        preview='/api/account/review/preview/'+owner
        self.assertEqual(self.owner.get(preview).status_code,403)
        compared=self.good(admin.get(preview))
        def order(data,name):
            return [tuple(item['id'] for item in stage['questions']) for stage in data['layouts'][name]]
        layouts={name:order(compared,name) for name in ('analytical','adaptive','behavioral')}
        self.assertEqual(len({tuple(sorted(key for part in layout for key in part)) for layout in layouts.values()}),1)
        self.assertNotEqual(layouts['adaptive'],layouts['behavioral'])
        self.assertEqual(layouts['behavioral'],order(self.good(admin.get(preview)),'behavioral'))
        applied=[stage['decision']['behavior'] for stage in compared['layouts']['behavioral']
                 if stage['decision'].get('behavior',{}).get('priority_changed')]
        self.assertTrue(applied)
        self.assertIn('repeated_skips',applied[0]['rules']['1693']['flags'])
        self.assertEqual(compared['comparison']['optional_status'],'available')
        started=self.good(self.call(self.owner,'/review/lessons/1/start?categories=B'))['id']
        path='/api/account/review/lessons/'+started
        before=self.good(self.owner.get(path))
        self.assertIn(25,before['current']['plan']['question_ids'])
        self.assertNotIn('behavior',before['current']['decision'])
        active=self.good(self.start(self.owner,before['current']['plan']))
        self.answer(self.owner,active,active['questions'][0]['id'],True)
        self.good(self.call(self.owner,'/analytics-consent',{'granted':False},'PUT'))
        denied=self.good(self.owner.get('/api/account/analytics/capture'))
        self.assertIsNone(denied['grant'])
        self.good(self.call(self.owner,'/logout'))
        self.good(self.login(self.owner,email))
        restored=self.good(self.owner.get(path))
        self.assertEqual(restored['question_budget'],before['question_budget'])
        self.assertEqual(restored['current']['plan']['id'],before['current']['plan']['id'])
        self.assertEqual(len(self.good(self.start(self.owner,restored['current']['plan']))['answers']),1)
        with accounts.connect() as db:
            self.assertFalse(db.execute('SELECT 1 FROM learning_interaction WHERE account_id=%s',(owner,)).fetchone())
            self.assertFalse(db.execute("SELECT 1 FROM review_plan WHERE account_id=%s AND decision ? 'behavior'",(owner,)).fetchone())
        after=self.good(admin.get(preview))
        self.assertEqual(after['comparison']['optional_status'],'not_authorized')
        self.assertEqual(order(after,'adaptive'),order(after,'behavioral'))

    def test_historical_queries_exclude_late_received_events_and_future_answers(self):
        self.register(self.owner)
        owner=self.prepare(self.owner)
        with accounts.connect(write=True) as db,db.transaction():
            stamp=db.execute("""SELECT granted_at,clock_timestamp() AS cutoff FROM analytics_consent
                WHERE account_id=%s""",(owner,)).fetchone()
            cutoff=stamp['cutoff']-timedelta(days=1)
            grant=stamp['granted_at']
            approved={'version':self.config.learning_analytics_version}
            visits=behavior_visits(db,owner,approved,grant,cutoff)
            self.assertTrue(visits)
            history=question_history(db,owner,{25,58},cutoff)
            run=db.execute('SELECT run_id FROM learning_attempt WHERE profile_id=%s AND question_id=25 LIMIT 1',(owner,)).fetchone()['run_id']
            db.execute("""UPDATE learning_interaction SET received_at=%s WHERE account_id=%s AND kind='move'""",
                       (cutoff+timedelta(seconds=1),owner))
            db.execute("""UPDATE learning_attempt SET answered_at=%s WHERE run_id=%s""",
                       (cutoff+timedelta(seconds=1),run))
            filtered=behavior_visits(db,owner,approved,grant,cutoff)
            self.assertFalse(any(row['skipped'] for row in filtered))
            self.assertLess(question_history(db,owner,{25,58},cutoff)[25]['attempts'],history[25]['attempts'])

    def test_medical_question_keeps_existing_after_answer_explanation(self):
        learner=self.admin()
        owner=self.info(learner)['id']
        key=1642
        initial=self.good(learner.post('/api/runs',headers=self.csrf(learner),json={
            'request_id':str(uuid4()),'categories':['B'],'size':1,'question_ids':[key]}))
        self.answer(learner,initial,key,False)
        self.finish(learner,initial)
        with accounts.connect(write=True) as db:
            db.execute("UPDATE learning_attempt SET answered_at=answered_at-interval '2 days' WHERE profile_id=%s",(owner,))
        lesson=self.good(self.call(learner,'/review/lessons/37/start?categories=B'))['id']
        current=self.good(learner.get('/api/account/review/lessons/'+lesson))['current']
        self.assertEqual(current['stage_type'],'questions')
        self.assertIsNone(current['material'])
        self.assertEqual(current['plan']['question_ids'],[key])
        run=self.good(self.start(learner,current['plan']))
        self.answer(learner,run,key,True)
        explanation=self.good(learner.get(f"/api/runs/{run['id']}/questions/{key}/explanation"))
        self.assertEqual(explanation['status'],'ready')
        self.assertTrue(explanation['external']['explanation_text'])
