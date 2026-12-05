from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend.app.accounts import digest,password_hash
from backend.app.models import RunRequest
from backend.app.study_pilot import attach_run
from backend.app.study_protocol import FIXED_CONSENT_VERSION,FIXED_VERSION,FULL_CONSENT_VERSION,FULL_VERSION
from backend.tests import test_accounts as accounts

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from fixed_pilot_isolated import FixedPilotDatabase

MANIFEST=json.loads((ROOT/'backend/app/study_fixed_questions.json').read_text(encoding='utf-8'))


class FixedManifest(unittest.TestCase):
    def test_exact_ids_membership_and_protocol_scopes(self):
        from backend.app.study_protocol import research_scope
        topics={row['code']:row for row in MANIFEST['topics']}
        self.assertEqual(set(topics),{'1','2','33.2'})
        self.assertTrue(all(len(row['questions'])==15 for row in topics.values()))
        self.assertEqual(len({q['id'] for row in topics.values() for q in row['questions']}),45)
        self.assertEqual([q['id'] for q in topics['33.2']['questions']],
            [1100,1101,1102,1263,1275,1318,1361,1363,1365,1368,1369,1371,1374,1375,1376])
        self.assertNotIn(797,[q['id'] for row in topics.values() for q in row['questions']])
        self.assertIn("s.protocol_version='pilot-18-v3'",research_scope(FIXED_VERSION,run='a.run_id'))
        self.assertNotIn('pilot-18-v2',research_scope(FIXED_VERSION,run='a.run_id'))


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Disposable local PostgreSQL clone only')
class FixedPilot(unittest.TestCase):
    for helper in ('deliver','client','csrf','call','good','start_otp','verify','register','login','info','admin','confirm'):
        locals()[helper]=getattr(accounts.AccountTests,helper)

    @classmethod
    def setUpClass(cls):
        cls.database=FixedPilotDatabase().__enter__()

    @classmethod
    def tearDownClass(cls):cls.database.__exit__(None,None,None)

    def setUp(self):
        stack=ExitStack();self.addCleanup(stack.close)
        def settings():return self.database.settings(pilot_terms_version=FIXED_CONSENT_VERSION,
            pilot_terms_document='Synthetic fixed pilot terms',pilot_controller='Synthetic controller',
            pilot_contact='research@test.invalid',pilot_retention_days=30,behavior_review_enabled=True)
        stack.enter_context(patch.object(accounts,'settings',settings))
        stack.enter_context(patch.object(accounts,'connect',self.database.connect))
        accounts.AccountTests.setUp(self)
        self.operator=self.admin();self.confirm(self.operator)
        self.good(self.call(self.operator,'/admin/pilot/provision'))
        self.identity=uuid4();self.alias='test'+str(900000+int(uuid4().hex[:8],16)%90000)
        with self.database.connect(write=True) as conn,conn.transaction():
            conn.execute("INSERT INTO anonymous_profile(id,token_sha256,expires_at) VALUES(%s,%s,now()+interval '2 days')",(self.identity,digest(uuid4().hex)))
            conn.execute('INSERT INTO learner_account(id,login,password_hash,is_test,leaderboard_visible) VALUES(%s,%s,%s,true,false)',
                         (self.identity,self.alias,password_hash(self.password)))
            conn.execute("INSERT INTO study_pilot_participant(account_id,alias,admission,local_password_only) VALUES(%s,%s,'active',false)",(self.identity,self.alias))
            conn.execute('''INSERT INTO study_pilot_assignment(account_id,topic_code,position,assigned)
                SELECT %s,a.topic_code,a.position,a.assigned FROM study_pilot_assignment a
                JOIN study_pilot_participant p ON p.account_id=a.account_id WHERE p.alias='test1' ''',(self.identity,))
        self.good(self.login(self.owner,self.alias))

    def enroll(self):
        return self.good(self.call(self.owner,'/pilot/survey',{'questionnaire':{
            'version':'pilot-survey-v2','age':'25-39','study':'self_study','driving':'never','familiarity':'occasionally'},
            'consent':{'version':FIXED_CONSENT_VERSION,'granted':True}},'PUT'))

    def test_defaults_preserve_explicit_false_across_login_and_other_changes(self):
        default=self.good(self.owner.get('/api/me/preferences'))
        self.assertFalse(default['auto_advance']);self.assertFalse(default['initialized'])
        response=self.owner.patch('/api/me/preferences',json={'auto_advance':False,'expected_revision':0},headers=self.csrf(self.owner))
        self.assertFalse(self.good(response)['auto_advance'])
        self.good(self.call(self.owner,'/logout'))
        self.good(self.login(self.owner,self.alias))
        self.assertFalse(self.good(self.owner.get('/api/me/preferences'))['auto_advance'])
        response=self.owner.patch('/api/me/preferences',json={'color_scheme':'dark'},headers=self.csrf(self.owner))
        self.assertFalse(self.good(response)['auto_advance'])

    def test_every_account_uses_the_same_sets_and_original_assignment_slots(self):
        self.enroll()
        overview=self.good(self.owner.get('/api/account/pilot'))
        self.assertEqual(overview['protocol'],FIXED_VERSION)
        self.assertEqual([row['code'] for row in overview['full_topics']],['2','1','33.2'])
        self.assertEqual([row['total'] for row in overview['full_topics']],[15,15,15])
        self.assertEqual(self.call(self.owner,'/pilot/topics/8.2/open').status_code,404)
        self.assertEqual(self.call(self.owner,'/pilot/topics/1/repeat').status_code,409)
        with self.database.connect() as conn:
            assignments=conn.execute('''SELECT a.assigned,a.position,a.topic_code AS original,f.topic_code
                FROM study_pilot_assignment a JOIN study_pilot_fixed_assignment f
                  ON f.account_id=a.account_id AND f.assignment_topic_code=a.topic_code
                WHERE a.account_id IN (SELECT account_id FROM study_pilot_participant WHERE alias ~ '^test([1-9]|1[0-8])$')''').fetchall()
            self.assertEqual(len(assignments),54)
            self.assertTrue(all(row['topic_code']==('1' if row['original']=='8.2' else row['original']) for row in assignments))
        for topic in MANIFEST['topics']:
            run=self.good(self.call(self.owner,f"/pilot/topics/{topic['code']}/open"))['run']
            self.assertEqual([q['id'] for q in run['questions']],[q['id'] for q in topic['questions']])
        for topic_id,count in ((66,79),(67,37),(278,28)):
            total,_=self.app.state.repository.questions(topic_id,1,100,['B'])
            self.assertEqual(total,count)

    def test_old_runs_and_signals_are_preserved_but_excluded_from_new_results(self):
        from psycopg.types.json import Jsonb
        store=self.app.state.learning
        with self.database.connect(write=True) as conn,conn.transaction():
            old=store.create_run_in(conn,self.identity,RunRequest(request_id=uuid4(),categories=['B'],question_ids=[100,101],size=2))
            attach_run(conn,self.identity,'2','baseline',old,protocol=FULL_VERSION)
            wrong=conn.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=100 AND NOT is_correct LIMIT 1').fetchone()['ordinal']
            from backend.app.study_pilot import Answer
            store._answer(conn,self.identity,Answer(run_id=old,attempt_id=uuid4(),question_id=100,selected_ordinal=wrong),[],'practice',pilot=True)
            conn.execute('''UPDATE study_pilot_participant SET questionnaire=%s,accepted_at=now()-interval '1 hour',participation_version=%s WHERE account_id=%s''',
                (Jsonb({'version':'pilot-survey-v2','age':'25-39','study':'self_study','driving':'never','familiarity':'occasionally'}),FULL_CONSENT_VERSION,self.identity))
            from backend.app.analytics_consent import record
            record(conn,self.identity,True,FULL_CONSENT_VERSION)
            conn.execute('''INSERT INTO learning_interaction(account_id,event_id,policy_version,version,run_id,question_id,kind,observed_at,received_at,expires_at,mouse_supported)
                VALUES(%s,%s,%s,1,%s,100,'view',now(),now(),now()+interval '1 day',false)''',(self.identity,uuid4(),FULL_CONSENT_VERSION,old))
        self.good(self.call(self.owner,'/pilot/survey',{'consent':{'version':FIXED_CONSENT_VERSION,'granted':True}},'PUT'))
        data=self.good(self.owner.get('/api/account/pilot'))
        self.assertTrue(all(row['answered']==0 and not row['baseline_at'] for row in data['full_topics']))
        self.assertEqual(len(data['history']),1)
        self.assertEqual(data['history'][0]['protocol_version'],FULL_VERSION)
        self.assertEqual(data['history'][0]['answered'],1)
        self.assertEqual(self.call(self.owner,f'/pilot/runs/{old}/finish').status_code,404)
        with self.database.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) n FROM learning_interaction WHERE account_id=%s',(self.identity,)).fetchone()['n'],1)
        exported=self.good(self.operator.get('/api/account/admin/pilot/export'))
        self.assertFalse(any(row['alias']==self.alias for row in exported['answers']))
        self.assertTrue(any(row['alias']==self.alias and row['protocol_version']==FULL_VERSION for row in exported['historical_answers']))

    def test_three_themes_then_abc_repetition_only_within_each_fixed_set(self):
        self.enroll()
        for topic in MANIFEST['topics']:
            code=topic['code']
            run=self.good(self.call(self.owner,f'/pilot/topics/{code}/open'))['run']
            self.assertEqual(self.call(self.owner,f"/pilot/runs/{run['id']}/finish").status_code,409)
            for question in topic['questions']:
                wrong=next(option['ordinal'] for option in question['options'] if not option['is_correct'])
                result=self.good(self.call(self.owner,'/pilot/answer',{'run_id':run['id'],'attempt_id':str(uuid4()),'question_id':question['id'],'selected_ordinal':wrong}))
                self.assertFalse(result['is_correct'])
            explanation=self.owner.get(f"/api/runs/{run['id']}/questions/{topic['questions'][0]['id']}/explanation")
            self.assertEqual(explanation.status_code,200,explanation.text)
            self.assertEqual(explanation.json()['status'],'ready')
            self.good(self.call(self.owner,f"/pilot/runs/{run['id']}/finish"))
        self.assertTrue(all(topic['review_available'] for topic in self.good(self.owner.get('/api/account/pilot'))['full_topics']))
        stages=0
        for topic in MANIFEST['topics']:
            code=topic['code'];allowed={q['id'] for q in topic['questions']}
            repeat=self.good(self.call(self.owner,f'/pilot/topics/{code}/repeat'))
            started=[]
            while repeat['phase']=='review':
                plan=repeat['lesson']['plan']
                run=self.good(self.call(self.owner,f'/pilot/topics/{code}/review/{plan}'))['run']
                started.append({'run_id':run['id'],'total':len(run['questions']),
                                'answered':len(run['questions']),'correct':len(run['questions'])})
                self.assertLessEqual({q['id'] for q in run['questions']},allowed)
                for question in run['questions']:
                    source=next(q for q in topic['questions'] if q['id']==question['id'])
                    correct=next(option['ordinal'] for option in source['options'] if option['is_correct'])
                    self.good(self.call(self.owner,'/pilot/answer',{'run_id':run['id'],'attempt_id':str(uuid4()),'question_id':question['id'],'selected_ordinal':correct}))
                result=self.good(self.call(self.owner,f"/pilot/runs/{run['id']}/finish?web_theory=true"))
                repeat=self.good(self.call(self.owner,f'/pilot/topics/{code}/repeat'))
                if repeat['phase']=='overview':
                    summary=result['topic_result']
                    self.assertEqual(summary['stages'],started)
                    self.assertEqual(summary['total'],sum(stage['total'] for stage in started))
                    old_result=self.good(self.call(self.owner,f"/pilot/runs/{run['id']}/finish"))
                    self.assertNotIn('topic_result',old_result)
                else:
                    self.assertNotIn('topic_result',result)
                stages+=1;self.assertLess(stages,60)
        final=self.good(self.owner.get('/api/account/pilot'))
        self.assertTrue(all(topic['reviewed_at'] for topic in final['full_topics']))
        exported=self.good(self.operator.get('/api/account/admin/pilot/export'))
        self.assertEqual(exported['export_schema_version'],2)
        plans=[plan for plan in exported['review_plans'] if plan['alias']==self.alias]
        self.assertEqual({plan['assigned'] for plan in plans},{'A','B','C'})
        self.assertTrue(all(plan['stages'] for plan in plans))
        for plan in plans:
            for stage in plan['stages']:
                self.assertEqual([q['question_id'] for q in stage['question_selection']],stage['question_ids'])
                self.assertTrue(stage['theory_selection']['mode'])
        behavior_plan=next(plan for plan in plans if plan['assigned']=='C')
        self.assertEqual(behavior_plan['actual'],'B')
        self.assertEqual(behavior_plan['fallback_reason'],'insufficient_samples')
        self.assertTrue(all(a['elapsed_ms'] is None for a in exported['answers'] if a['alias']==self.alias))
        with self.database.connect() as conn:
            algorithms=conn.execute('SELECT assigned FROM study_pilot_fixed_assignment WHERE account_id=%s',(self.identity,)).fetchall()
            self.assertEqual({row['assigned'] for row in algorithms},{'A','B','C'})
            self.assertEqual(conn.execute("SELECT count(*) n FROM study_pilot_run WHERE account_id=%s AND phase='followup'",(self.identity,)).fetchone()['n'],0)
