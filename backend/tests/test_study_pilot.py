from collections import Counter
from datetime import timedelta
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from pydantic import SecretStr, ValidationError

from backend.app.accounts import expire_account_sessions, password_hash
from backend.app.personal_review import study_day
from backend.app.study_protocol import TOPICS, assignments
from backend.tests import test_accounts as accounts


class PilotProtocol(unittest.TestCase):
    def test_full_topics_terms_select_a_new_protocol(self):
        from backend.app.config import Settings
        from backend.app.study_pilot import behavior_policy, current_protocol, pilot_policy
        from backend.app.study_protocol import FULL_CONSENT_VERSION, FULL_VERSION, VERSION
        settings=Settings(_env_file=None,public_mode=True,pilot_controller='Test controller',
                          pilot_contact='research@test.invalid',pilot_retention_days=365,
                          pilot_terms_document='Synthetic test document',behavior_review_enabled=True)
        self.assertEqual(current_protocol(settings),VERSION)
        settings.pilot_terms_version=FULL_CONSENT_VERSION
        self.assertEqual(current_protocol(settings),FULL_VERSION)
        self.assertTrue(pilot_policy(settings)['combined_consent'])
        self.assertEqual(behavior_policy(settings)['version'],FULL_CONSENT_VERSION)

    def test_full_topics_report_compares_the_same_questions(self):
        from backend.app.study_pilot_full import topic_view
        row={'topic_code':'2','ids':list(range(37)),'correct':19,'baseline_at':'2026-11-29',
             'review_answered':6,'review_correct':5,'paired_questions':4,'paired_before':1,'paired_after':3,
             'assigned':'C','actual':'B'}
        result=topic_view(row)
        self.assertEqual(result['baseline_accuracy'],51.35)
        self.assertEqual(result['review_accuracy'],83.33)
        self.assertEqual(result['matched_before_accuracy'],25.0)
        self.assertEqual(result['matched_after_accuracy'],75.0)
        self.assertEqual(result['matched_delta_pp'],50.0)
        self.assertNotIn('assigned',result)
        self.assertNotIn('actual',result)
        self.assertNotIn('ids',result)

    def test_question_only_review_can_span_multiple_source_sections(self):
        from backend.app.adaptive_review import Stage
        from backend.app.review_blocks import semantic_blocks
        decision={'level':'medium','target':4}
        blocks=semantic_blocks([Stage(None,[11,12],[11],decision),Stage(None,[21,22],[22],decision)],
                               {},[],strategy='adaptive',reason='pilot-full-topics')
        self.assertEqual([stage.question_ids for stage in blocks],[[11,12],[21,22]])

    def test_public_pilot_requires_the_single_approved_policy(self):
        from backend.app.config import Settings
        from backend.app.study_pilot import COMBINED_CONSENT_VERSION, behavior_policy, pilot_policy

        settings = Settings(_env_file=None, public_mode=True, pilot_controller='Test controller',
                            pilot_contact='research@test.invalid', pilot_retention_days=365,
                            pilot_terms_document='Synthetic test document', behavior_review_enabled=True)
        self.assertIsNone(pilot_policy(settings))
        settings.pilot_terms_version = COMBINED_CONSENT_VERSION
        settings.behavior_review_enabled = False
        self.assertIsNone(pilot_policy(settings))
        self.assertIsNone(behavior_policy(settings))
        settings.behavior_review_enabled = True
        self.assertTrue(pilot_policy(settings)['combined_consent'])
        self.assertEqual(behavior_policy(settings)['version'], COMBINED_CONSENT_VERSION)
        self.assertEqual(behavior_policy(settings)['document'], pilot_policy(settings)['document'])

    def test_survey_versions_keep_their_own_answer_categories(self):
        from backend.app.study_pilot import SurveySubmission

        consent={'participation':{'version':'synthetic','granted':True}}
        legacy={'age':'18-24','study':'studied','driving':'under2','familiarity':'training'}
        current={'version':'pilot-survey-v2','age':'18-24','study':'theory_and_practical_passed',
                 'driving':'practice_without_license','familiarity':'daily'}
        for questionnaire in (legacy,current):
            saved=SurveySubmission.model_validate({**consent,'questionnaire':questionnaire})
            self.assertEqual(saved.questionnaire.model_dump(),questionnaire)
        for questionnaire in ({**current,'study':'studied'}, {**current,'familiarity':'practice'},
                              {k:v for k,v in current.items() if k!='age'}):
            with self.assertRaises(ValidationError):
                SurveySubmission.model_validate({**consent,'questionnaire':questionnaire})

    def test_assignments_and_positions_are_balanced(self):
        rows=dict(assignments())
        self.assertEqual(set(rows),set(range(1,19)))
        self.assertEqual(set(Counter(tuple(t for t,_ in stages) for stages in rows.values()).values()),{3})
        self.assertEqual(set(Counter((t,a) for stages in rows.values() for t,a in stages).values()),{6})
        self.assertEqual(set(Counter((position,a) for stages in rows.values() for position,(_,a) in enumerate(stages)).values()),{6})
        self.assertEqual({tuple(dict(rows[i]).values()) for i in (1,3,9)},{('A','B','C'),('B','C','A'),('C','A','B')})
        self.assertTrue(all({a for _,a in stages}=={'A','B','C'} for stages in rows.values()))
        self.assertTrue(all(not set(before)&set(after) for _,_,before,after in TOPICS.values()))


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class StudyPilot(unittest.TestCase):
    setUpClass=classmethod(accounts.AccountTests.setUpClass.__func__)
    setUp=accounts.AccountTests.setUp
    for helper in ('deliver','client','csrf','call','good','start_otp','verify','register','login','info','admin','confirm'):
        locals()[helper]=getattr(accounts.AccountTests,helper)

    def configure(self):
        # The object is already captured by the routers.
        self.config.pilot_controller='Isolated pilot fixture'
        self.config.pilot_contact='research@test.invalid'
        self.config.pilot_retention_days=30
        self.config.pilot_terms_document='Synthetic participation terms. Only for isolated tests.'
        self.config.pilot_behavior_document='Synthetic optional behavior policy. Only for isolated tests.'
        self.config.behavior_review_enabled=True
        self.config.learning_analytics_version='synthetic-pilot-interactions'
        self.config.analytics_controller='Isolated analytics fixture'
        self.config.analytics_privacy_email='research@test.invalid'
        self.config.analytics_retention_days=14
        self.config.learning_research_secret=SecretStr('isolated research test fixture only')

    def test_two_pilot_participants_share_a_device_without_sharing_runs(self):
        from secrets import token_urlsafe
        from backend.app.accounts import DEVICE_COOKIE

        self.configure()
        admin=self.admin()
        self.confirm(admin)
        self.good(self.call(admin,'/admin/pilot/provision'))
        participants=('test14','test15')
        passwords={alias:token_urlsafe(24) for alias in participants}
        with accounts.connect(write=True) as conn,conn.transaction():
            assert conn.info.dbname==accounts.DATABASE=='degree_pdr_author_notes_test_20261121'
            for alias in participants:
                self.reset_password(conn,alias,passwords[alias])
        survey={'age':'18-24','study':'studied','driving':'under2','familiarity':'training'}
        owners=[]
        runs=[]
        device=None
        for alias in participants:
            self.good(self.login(self.owner,alias,passwords[alias]))
            account=self.info(self.owner)
            self.assertEqual(account['pilot_alias'],alias)
            owners.append(account['id'])
            self.reset_participant(account['id'])
            device=device or self.owner.cookies.get(DEVICE_COOKIE)
            self.assertEqual(self.owner.cookies.get(DEVICE_COOKIE),device)
            overview=self.good(self.owner.get('/api/account/pilot'))
            self.assertFalse(overview['accepted'])
            self.good(self.call(self.owner,'/pilot/survey',{'questionnaire':survey,
                'participation':{'version':overview['policy']['version'],'granted':True}},'PUT'))
            if runs:
                self.assertEqual(self.call(self.owner,f"/pilot/runs/{runs[0]['id']}/finish").status_code,404)
            task=next(t for t in self.good(self.owner.get('/api/account/pilot'))['topics'] if t['state']=='baseline')
            run=self.open(task)['run']
            self.assertEqual(run['answers'],[])
            runs.append(run)
            if len(runs)==1:
                self.complete_run(run,baseline=True)
            self.good(self.call(self.owner,'/logout'))
            self.assertFalse(self.info(self.owner)['authenticated'])
        self.assertNotEqual(runs[0]['id'],runs[1]['id'])
        self.good(self.login(self.owner,participants[0],passwords[participants[0]]))
        self.assertEqual(self.info(self.owner)['id'],owners[0])
        with accounts.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM learning_attempt WHERE run_id=%s',
                (runs[0]['id'],)).fetchone()['n'],len(runs[0]['questions']))
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM learning_attempt WHERE run_id=%s',
                (runs[1]['id'],)).fetchone()['n'],0)

    def test_pilot_lifecycle(self):
        self.configure()
        admin=self.admin()
        normal=self.client()
        self.register(normal)
        self.assertEqual(self.call(admin,'/admin/pilot/provision').status_code,403)
        self.assertEqual(self.call(normal,'/admin/pilot/provision').status_code,403)
        self.assertEqual(normal.get('/api/account/pilot').status_code,403)
        self.confirm(admin)
        created=self.good(self.call(admin,'/admin/pilot/provision'))['credentials']
        # Existing fixtures may be left by a browser run. A repeat never resets their password.
        if created:
            self.assertEqual(len(created),18)
            self.assertEqual(len({item['password'] for item in created}),18)
            from backend.app.study_pilot import PILOT_PASSWORD_ALPHABET
            self.assertTrue(all(len(item['password'])==8 and set(item['password'])<=set(PILOT_PASSWORD_ALPHABET)
                                for item in created))
        self.assertEqual(self.good(self.call(admin,'/admin/pilot/provision'))['credentials'],[])
        chart=self.good(admin.get('/api/account/admin/pilot'))['items']
        people={row['alias']:row['admission'] for row in chart}
        self.assertGreaterEqual(len(people),18)
        self.assertTrue(all(row['pro_granted_at'] and row['pro_revoked_at'] is None for row in chart))
        self.assertEqual({key for key,value in people.items() if value=='reserve'},{'test16','test17','test18'})
        self.assertEqual({key for key,value in people.items() if value=='active'},{f'test{i}' for i in range(1,16)})
        passwords={item['alias']:item['password'] for item in created}
        if not passwords:
            # Rotate one isolated fixture securely in memory so test replays do not recreate accounts.
            from secrets import token_urlsafe
            for key in ('test1','test9','test12','test16'):
                passwords[key]=token_urlsafe(24)
                with accounts.connect(write=True) as conn:
                    self.reset_password(conn,key,passwords[key])
        reserve=self.client()
        self.good(self.login(reserve,'test16',passwords['test16']))
        self.assertEqual(self.info(reserve)['pilot_alias'],'test16')
        self.assertTrue(self.info(reserve)['school_access'])
        self.assertEqual(reserve.get('/api/account/pilot').status_code,403)
        self.assertEqual(self.call(reserve,'/pilot/topics/2/open').status_code,403)
        self.good(self.login(self.owner,'test1',passwords['test1']))
        account=self.info(self.owner)
        self.assertTrue(account['research_access'])
        self.assertTrue(account['school_access'])
        self.assertEqual(account['pilot_alias'],'test1')
        owner=account['id']
        self.reset_participant(owner)
        self.assertFalse(self.good(self.owner.get('/api/account/analytics/capture'))['grant'])
        self.assertEqual(self.owner.get('/api/account/admin/pilot').status_code,403)
        version=self.good(self.owner.get('/api/account/pilot'))['policy']['version']
        self.good(self.owner.get('/api/account/review/lessons?categories=B'))
        self.assertTrue(self.good(self.owner.get('/api/theory/videos')))
        sales=self.sale_counts()
        self.assertFalse(self.good(self.owner.get('/api/account/payment'))['enabled'])
        click={'event_id':str(uuid4()),'feature_key':'video','source_screen':'theory_home'}
        self.good(self.call(self.owner,'/pro-interest/click',click))
        with accounts.connect() as conn:
            self.assertIsNone(conn.execute('SELECT 1 FROM pro_interest_event WHERE id=%s',(click['event_id'],)).fetchone())
        self.assertEqual(self.call(self.owner,'/pilot/topics/2/open').status_code,409)
        survey={'age':'18-24','study':'studied','driving':'under2','familiarity':'training'}
        consent={'version':version,'granted':True}
        submission={'questionnaire':survey,'participation':consent}
        self.assertEqual(self.call(self.owner,'/pilot/survey',{**submission,'participation':{**consent,'granted':False}},'PUT').status_code,409)
        self.good(self.call(self.owner,'/pilot/survey',submission,'PUT'))
        self.assertEqual(self.call(self.owner,'/pilot/survey',{**submission,'questionnaire':{**survey,'study':'never'}},'PUT').status_code,409)
        with accounts.connect() as conn:
            self.assertTrue(conn.execute('SELECT granted FROM study_pilot_participation_event WHERE account_id=%s AND version=%s',(owner,version)).fetchone()['granted'])
            self.assertIsNone(conn.execute('SELECT 1 FROM analytics_consent WHERE account_id=%s AND granted',(owner,)).fetchone())
        tasks=self.good(self.owner.get('/api/account/pilot'))['topics']
        self.assertEqual([t['state'] for t in tasks],['baseline','baseline_wait','baseline_wait'])
        original_rating=self.rating(owner)
        for task in tasks:
            run=self.open(task)['run']
            self.assertEqual(self.open(task)['run']['id'],run['id'])
            self.assertEqual(self.owner.get('/api/runs/'+run['id']).status_code,404)
            self.assertTrue(all(item['run_id']!=run['id'] for item in self.good(self.owner.get('/api/me/history?categories=B'))['items']))
            self.assertEqual(self.call(self.owner,f"/pilot/runs/{run['id']}/finish").status_code,409)
            self.complete_run(run,baseline=True)

        with accounts.connect() as conn:
            tomorrow=study_day(conn)+timedelta(days=1)
        with patch('backend.app.study_pilot.study_day',return_value=tomorrow):
            self.assertEqual(self.open(tasks[1])['phase'],'overview')
            for task in tasks:
                lesson=self.open(task)
                self.assertEqual(lesson['phase'],'review')
                while lesson['phase']=='review':
                    plan=lesson['lesson']['plan']
                    run=self.good(self.call(self.owner,f"/pilot/topics/{task['code']}/review/{plan}"))['run']
                    self.complete_run(run)
                    lesson=self.open(task)
        exported=self.good(admin.get('/api/account/admin/pilot/export'))
        results=[r for r in exported['items'] if r['alias']=='test1']
        self.assertEqual(len([r for r in results if r['phase']=='review' and r['finished_at']]),3)
        self.assertTrue(any(r['assigned']=='C' and r['actual']=='B' and r['review_reason']=='not_authorized' for r in results))
        self.assertTrue(all('account_id' not in r and 'password' not in r and 'email' not in r for r in results))
        for task in tasks:
            self.assertEqual(self.open(task)['phase'],'overview')
        with accounts.connect(write=True) as conn:
            # Simulate a later scheduled check by moving only the isolated fixture's due boundary.
            conn.execute("UPDATE study_pilot_assignment SET followup_due=now()-interval '1 second' WHERE account_id=%s",(owner,))
        for task in tasks:
            run=self.open(task)['run']
            self.assertEqual([q['id'] for q in run['questions']],list(TOPICS[task['code']][3]))
            self.complete_run(run,baseline=True)
        self.assertEqual(self.rating(owner),original_rating)
        self.assertEqual(self.sale_counts(),sales)
        ordinary=accounts.AccountTests.practice(self,self.owner,1004)
        accounts.AccountTests.answer(self,self.owner,ordinary,1004)
        self.good(self.owner.get(f"/api/runs/{ordinary['id']}/questions/1004/explanation"))
        behavior=self.config.learning_analytics_version
        self.good(self.call(self.owner,'/pilot/behavior',{'version':behavior,'granted':True},'PUT'))
        self.assertTrue(self.good(self.owner.get('/api/account/analytics/capture'))['grant'])
        self.good(self.call(self.owner,'/pilot/behavior',{'version':behavior,'granted':False},'PUT'))
        self.assertFalse(self.good(self.owner.get('/api/account/analytics/capture'))['grant'])
        self.good(self.call(self.owner,'/pilot/participation',{'version':version,'granted':False},'PUT'))
        self.assertTrue(self.good(self.owner.get('/api/account/pilot'))['withdrawn'])
        self.assertEqual(self.call(self.owner,'/pilot/topics/2/open').status_code,409)
        self.confirm(admin)
        for alias in ('test9','test12'):
            minor=self.client()
            self.good(self.login(minor,alias,passwords[alias]))
            identity=self.info(minor)
            self.assertTrue(identity['school_access'])
            self.reset_participant(identity['id'])
            self.assertFalse(self.good(minor.get('/api/account/pilot'))['accepted'])
            self.assertEqual(self.call(minor,'/pilot/topics/2/open').status_code,409)
            self.assertEqual(self.call(minor,'/pilot/survey',{**submission,'participation':{**consent,'granted':False}},'PUT').status_code,409)
            self.good(self.call(minor,'/pilot/survey',{**submission,'questionnaire':{**survey,'age':'16-17'}},'PUT'))
            dashboard=self.good(minor.get('/api/account/pilot'))
            first=next(task for task in dashboard['topics'] if task['state']=='baseline')
            self.assertFalse(dashboard['behavior_granted'])
            self.assertEqual(self.good(self.call(minor,f"/pilot/topics/{first['code']}/open"))['phase'],'baseline')
        answers_before=self.good(admin.get('/api/account/admin/pilot/export'))['answers']
        self.good(self.call(admin,'/admin/pilot/test1/pro',{'active':False},'PUT'))
        try:
            self.assertFalse(self.info(self.owner)['school_access'])
            self.assertEqual(self.owner.get('/api/theory/videos').status_code,403)
            self.assertEqual(self.owner.get('/api/account/review/lessons').status_code,403)
            self.assertEqual(self.rating(owner),original_rating)
            self.assertEqual(self.sale_counts(),sales)
            self.assertEqual(self.good(admin.get('/api/account/admin/pilot/export'))['answers'],answers_before)
        finally:
            self.good(self.call(admin,'/admin/pilot/test1/pro',{'active':True},'PUT'))

    def test_c_uses_consented_signals_and_limits_detailed_export_to_admin(self):
        self.configure()
        # A pilot policy can launch without enabling standard-account capture.
        self.config.pilot_behavior_version='synthetic-pilot-only-v1'
        self.config.learning_analytics_version=''
        admin=self.admin()
        self.confirm(admin)
        self.good(self.call(admin,'/admin/pilot/provision'))
        from secrets import token_urlsafe
        password=token_urlsafe(24)
        with accounts.connect(write=True) as conn:
            self.reset_password(conn,'test13',password)
        self.good(self.login(self.owner,'test13',password))
        owner=self.info(self.owner)['id']
        self.reset_participant(owner)
        pilot=self.good(self.owner.get('/api/account/pilot'))
        version=pilot['policy']['version']
        survey={'age':'25-39','study':'studied','driving':'under2','familiarity':'training'}
        choice={'version':pilot['behavior_policy']['version'],'granted':True}
        submission={'questionnaire':survey,'participation':{'version':version,'granted':True},'behavior':choice}
        self.assertEqual(self.call(self.owner,'/pilot/survey',{**submission,'behavior':{**choice,'version':'outdated'}},'PUT').status_code,409)
        with patch.object(self.config,'pilot_behavior_document',''):
            self.assertEqual(self.call(self.owner,'/pilot/survey',submission,'PUT').status_code,409)
        self.assertFalse(self.good(self.owner.get('/api/account/pilot'))['questionnaire_saved'])
        self.good(self.call(self.owner,'/pilot/survey',submission,'PUT'))
        grant=self.good(self.owner.get('/api/account/analytics/capture'))['grant']
        tasks=self.good(self.owner.get('/api/account/pilot'))['topics']
        for task in tasks:
            run=self.open(task)['run']
            if task['code']=='2':
                events=[{'event_id':str(uuid4()),'run_id':run['id'],'question_id':q['id'],
                    'observed_at':self.good(self.owner.get('/api/account/analytics/capture'))['server_time'],
                    'kind':'view','mouse_supported':False} for q in run['questions']]
                self.assertEqual(self.good(self.call(self.owner,'/analytics/interactions',{'version':1,'grant':grant,'events':events}))['inserted'],len(events))
            self.complete_run(run,baseline=True)
        with accounts.connect() as conn:
            tomorrow=study_day(conn)+timedelta(days=1)
        with patch('backend.app.study_pilot.study_day',return_value=tomorrow):
            self.assertEqual(self.open({'code':'2'})['phase'],'review')
        data=self.good(admin.get('/api/account/admin/pilot/export'))
        row=next(r for r in data['items'] if r['alias']=='test13' and r['topic']=='2')
        self.assertEqual((row['assigned'],row['actual']),('C','C'))
        self.assertEqual(row['questionnaire'],survey)
        self.assertEqual(row['questionnaire_version'],'pilot-survey-v1')
        self.assertFalse(any('event_id' in item or 'wall_ms' in item for item in data['answers']))
        exported_events=[item for item in data['behavior'] if item['alias']=='test13']
        self.assertTrue(exported_events)
        self.assertTrue(all(item['mouse_supported'] is False and item['hovers'] is None for item in exported_events))
        self.assertEqual(data['export_schema_version'],2)
        self.assertEqual({str(item['event_id']) for item in exported_events},{event['event_id'] for event in events})
        self.assertTrue(all('account_id' not in item for item in exported_events))
        self.assertEqual(self.owner.get('/api/account/admin/pilot/export').status_code,403)
        panel=self.good(admin.get('/api/account/admin/pilot'))
        self.assertTrue(any(item['alias']=='test13' for item in panel['behavior']))
        self.assertTrue(all('event_id' not in item for item in panel['behavior']))
        self.good(self.call(self.owner,'/pilot/behavior',{'version':pilot['behavior_policy']['version'],'granted':False},'PUT'))
        self.assertEqual(self.call(self.owner,'/analytics/interactions',{'version':1,'grant':grant,'events':events}).status_code,403)
        withdrawn=self.good(admin.get('/api/account/admin/pilot/export'))
        self.assertFalse(any(item['alias']=='test13' for item in withdrawn['behavior']))
        self.assertTrue(any(item['alias']=='test13' and item['scope']=='behavior' and not item['granted']
                            for item in withdrawn['consent_events']))
        self.assertTrue(self.info(self.owner)['school_access'])
        with accounts.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM learning_interaction WHERE account_id=%s',(owner,)).fetchone()['n'],0)

    def reset_participant(self,owner):
        from backend.app.analytics_consent import record
        with accounts.connect(write=True) as conn,conn.transaction():
            record(conn,owner,False,'')
            conn.execute('DELETE FROM study_pilot_participation_event WHERE account_id=%s',(owner,))
            conn.execute('''UPDATE study_pilot_participant SET accepted_at=NULL,participation_version=NULL,
                questionnaire=NULL,withdrawn_at=NULL WHERE account_id=%s''',(owner,))
            study=[row['run_id'] for row in conn.execute('SELECT run_id FROM study_pilot_run WHERE account_id=%s',(owner,))]
            conn.execute('DELETE FROM review_question_schedule WHERE account_id=%s',(owner,))
            conn.execute('DELETE FROM review_plan WHERE account_id=%s',(owner,))
            conn.execute('DELETE FROM review_lesson WHERE account_id=%s',(owner,))
            conn.execute('DELETE FROM learning_attempt WHERE run_id=ANY(%s::uuid[])',(study,))
            conn.execute('DELETE FROM learning_run_question WHERE run_id=ANY(%s::uuid[])',(study,))
            conn.execute('DELETE FROM learning_run WHERE id=ANY(%s::uuid[])',(study,))
            conn.execute('UPDATE study_pilot_assignment SET review_due=NULL,followup_due=NULL,actual=NULL,review_reason=NULL WHERE account_id=%s',(owner,))

    @staticmethod
    def reset_password(conn,alias,password):
        owner=conn.execute('UPDATE learner_account SET password_hash=%s WHERE login=%s RETURNING id',
                           (password_hash(password),alias)).fetchone()['id']
        expire_account_sessions(conn,owner)
        conn.execute('UPDATE account_device SET slot=NULL WHERE account_id=%s',(owner,))

    def rating(self,owner):
        with accounts.connect() as conn:
            return conn.execute('SELECT count(*) AS n FROM account_rating_event WHERE account_id=%s',(owner,)).fetchone()['n']

    def sale_counts(self):
        with accounts.connect() as conn:
            return [conn.execute(f'SELECT count(*) AS n FROM {table}').fetchone()['n']
                    for table in ('liqpay_pro_order','school_student','school_activation_code')]

    def open(self,task):
        return self.good(self.call(self.owner,f"/pilot/topics/{task['code']}/open"))

    def complete_run(self,run,baseline=False):
        with accounts.connect() as conn:
            wrong={row['question_id']:row['ordinal'] for row in conn.execute('''SELECT question_id,min(ordinal) AS ordinal
                FROM practice_answer_option WHERE question_id=ANY(%s) AND NOT is_correct GROUP BY question_id''',
                ([q['id'] for q in run['questions']],))}
        for question in run['questions']:
            payload=self.good(self.call(self.owner,'/pilot/answer',{'attempt_id':str(uuid4()),'run_id':run['id'],
                'question_id':question['id'],'selected_ordinal':wrong[question['id']]}))
            if baseline:
                self.assertEqual(set(payload),{'question_id','selected_ordinal'})
            else:
                self.assertFalse(payload['is_correct'])
        self.good(self.call(self.owner,f"/pilot/runs/{run['id']}/finish"))
