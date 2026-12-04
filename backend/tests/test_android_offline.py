"""Offline sync integrates through real account routes in the named test database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
from threading import Barrier, Event
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.tests import test_accounts as accounts
from backend.tests import test_study_pilot as study


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS') == '1', 'Named isolated PostgreSQL only')
class AndroidOffline(unittest.TestCase):
    setUpClass=classmethod(accounts.AccountTests.setUpClass.__func__)
    for helper in ('deliver','client','admin','csrf','call','good','start_otp','verify','register','login','info','confirm'):
        locals()[helper]=getattr(accounts.AccountTests,helper)

    def setUp(self):
        accounts.AccountTests.setUp(self)
        config=self.config.model_copy(update={'android_offline_enabled':True})
        self.config=config
        self.app=create_app(config)
        client=TestClient(self.app,client=(uuid4().hex,50000))
        self.owner=client.__enter__()
        self.addCleanup(client.__exit__,None,None,None)

    def test_combined_consent_needs_server_confirmation_and_withdraws_both_permissions(self):
        from backend.app.study_pilot import COMBINED_CONSENT_VERSION, provision

        study.StudyPilot.configure(self)
        self.config.pilot_terms_version = COMBINED_CONSENT_VERSION
        alias, password = 'test10', 'Fixture-'+uuid4().hex
        with accounts.connect(write=True) as conn, conn.transaction():
            provision(conn,self.config.edition,issue_credentials=False)
            study.StudyPilot.reset_password(conn,alias,password)
        client = self.owner
        self.good(self.login(client,alias,password))
        owner = self.info(client)['id']
        study.StudyPilot.reset_participant(self,owner)
        self.good(self.call(client,'/confirm/password',{'password':password}))
        prepared = self.good(self.call(client,'/offline/prepare'))
        research = prepared['research']
        self.assertTrue(research['policy']['combined_consent'])
        self.assertIsNone(research['accepted'])
        self.assertIsNone(research['behavior_grant'])

        def operation(package):
            return {'id':str(uuid4()),'lease':package['lease'],'version':package['permit']['version'],
                    'claim':package['research']['claim'],'observed_at':datetime.now(timezone.utc).isoformat()}

        decision = {'version':COMBINED_CONSENT_VERSION,'granted':True}
        questionnaire = {'version':'pilot-survey-v2','age':'18-24','study':'self_study','driving':'never','familiarity':'often'}
        survey = operation(prepared)
        survey['survey'] = {'questionnaire':questionnaire,'consent':decision}
        legacy = {**survey,'survey':{'questionnaire':questionnaire,'participation':decision,'behavior':decision}}
        self.assertEqual(self.call(client,'/offline/sync/research',legacy).status_code,409)
        self.good(self.call(client,'/offline/sync/research',survey))
        first = research['tasks'][0]
        old = {**operation(prepared),'assessment':{'topic':first['code'],'phase':'baseline',
                'started_at':survey['observed_at'],'answers':[]}}
        self.assertEqual(self.call(client,'/offline/sync/research',old).status_code,409)

        refreshed = self.good(self.call(client,'/offline/prepare'))
        policy = refreshed['research']
        self.assertEqual(policy['accepted'],policy['behavior_grant'])
        self.assertIsNotNone(policy['accepted'])
        withdrawal = {**operation(refreshed),'withdraw_behavior':True}
        receipt = self.good(self.call(client,'/offline/sync/research',withdrawal))
        self.assertEqual(self.good(self.call(client,'/offline/sync/research',withdrawal)),receipt)
        self.assertTrue(self.good(client.get('/api/account/pilot'))['withdrawn'])
        self.assertIsNone(self.good(client.get('/api/account/analytics/capture'))['grant'])
        self.assertEqual(self.call(client,f"/pilot/topics/{first['code']}/open").status_code,409)
        with accounts.connect() as conn:
            self.assertIsNone(conn.execute('SELECT 1 FROM study_pilot_run WHERE account_id=%s',(owner,)).fetchone())

    def test_four_profiles_share_content_and_organizer_replays_only_authorized_rows(self):
        client=self.owner
        prepares=[]
        submissions=[]
        owner_ids=[]
        for index in range(4):
            self.register(client)
            self.confirm(client)
            owner=self.info(client)['id'];owner_ids.append(owner)
            pack=self.good(self.call(client,'/offline/prepare'))
            prepares.append(pack['package'])
            self.assertEqual(len(pack['content']['questions']),2332)
            self.assertEqual(len(pack['content']['sections']),34)
            self.assertTrue(pack['content']['assets'])
            self.assertEqual(pack['permit']['owner'],owner)
            self.assertEqual(self.call(client,'/offline/organizer/authorize').status_code,403)
            question=next(q for q in pack['content']['questions'] if 'B' in q['categories'])
            start=datetime.fromisoformat(pack['permit']['issued'])+timedelta(milliseconds=2)
            answer={'id':str(uuid4()),'question_id':question['id'],'ordinal':question['correct_ordinal'],'recorded_at':start.isoformat()}
            submissions.append({'lease':pack['lease'],'version':pack['permit']['version'],'id':str(uuid4()),'categories':['B'],
                'source':'random','question_ids':[question['id']],'started_at':start.isoformat(),'finished_at':start.isoformat(),'answers':[answer]})
            if index:
                self.assertEqual(self.call(client,'/offline/sync/run',submissions[0]).status_code,403)
            self.good(self.call(client,'/logout'))
        self.assertEqual(len(set(prepares)),1)
        email=self.register(client)
        actor=self.info(client)['id']
        with accounts.connect(write=True) as conn:
            self.assertEqual(conn.info.dbname,accounts.DATABASE)
            self.assertTrue(accounts.update_role(conn,actor,'admin'))
        self.good(self.login(client,email))
        self.assertEqual(self.call(client,'/offline/organizer/authorize').status_code,403)
        self.confirm(client)
        self.good(self.call(client,'/offline/organizer/authorize'))
        ids=[]
        for body in submissions:
            ack=self.good(self.call(client,'/offline/organizer/run',body));ids.append(ack['server_run'])
            self.assertEqual(ack['answers'],[body['answers'][0]['id']])
        for body,expected in zip(submissions,ids,strict=True):
            self.assertEqual(self.good(self.call(client,'/offline/organizer/run',body))['server_run'],expected)
        with accounts.connect() as conn:
            for owner,body,run in zip(owner_ids,submissions,ids,strict=True):
                rows=conn.execute('SELECT profile_id,answered_at FROM learning_attempt WHERE run_id=%s',(run,)).fetchall()
                self.assertEqual(len(rows),1)
                self.assertEqual(str(rows[0]['profile_id']),owner)
                self.assertEqual(rows[0]['answered_at'].astimezone(timezone.utc),datetime.fromisoformat(body['answers'][0]['recorded_at']))
        with accounts.connect(write=True) as conn,conn.transaction():
            conn.execute('UPDATE account_device SET slot=NULL WHERE account_id=%s',(owner_ids[0],))
        self.assertEqual(self.call(client,'/offline/organizer/run',submissions[0]).status_code,403)

    def test_ordinary_snapshot_and_preference_replay_respect_owner_and_server_revision(self):
        client=self.owner
        email=self.register(client)
        owner=self.info(client)['id']
        self.confirm(client)
        ordinary=self.good(self.call(client,'/offline/prepare'))
        self.assertEqual(ordinary['explanations'],{})
        with accounts.connect(write=True) as conn:
            conn.execute('UPDATE learner_account SET school_access=true WHERE id=%s',(owner,))
        self.good(self.call(client,'/logout'))
        self.good(self.login(client,email))
        self.confirm(client)
        prepared=self.good(self.call(client,'/offline/prepare'))
        self.assertEqual(ordinary['package'],prepared['package'])
        self.assertTrue(prepared['explanations'])
        covered={int(key) for key in prepared['explanations']}
        covered.update(row['question_id'] for row in prepared['content']['links'])
        self.assertEqual(len(covered),2332)
        snapshot=self.good(client.get('/api/account/offline/snapshot'))
        self.assertEqual(snapshot['owner'],owner)
        body={'lease':prepared['lease'],'version':prepared['permit']['version'],
              'preferences':{'expected_revision':snapshot['preferences']['revision'],'sound_enabled':True}}
        path='/offline/sync/preferences'
        saved=self.good(self.call(client,path,body))
        self.assertEqual(saved,self.good(self.call(client,path,body)))
        self.good(client.patch('/api/me/preferences',json={'sound_enabled':False,'expected_revision':saved['revision']},
                               headers=self.csrf(client)))
        self.assertEqual(self.call(client,path,body).status_code,409)
        self.assertFalse(self.good(client.get('/api/account/offline/snapshot'))['preferences']['sound_enabled'])
        other=self.client()
        self.register(other)
        self.assertEqual(self.call(other,path,body).status_code,403)
        question=next(q for q in prepared['content']['questions'] if 'B' in q['categories'])
        start=(datetime.fromisoformat(prepared['permit']['issued'])+timedelta(milliseconds=1)).isoformat()
        operation={'lease':body['lease'],'version':body['version'],'id':str(uuid4()),'categories':['B'],'source':'topic',
                   'question_ids':[question['id']],'started_at':start,'finished_at':start,
                   'answers':[{'id':str(uuid4()),'question_id':question['id'],'ordinal':question['correct_ordinal'],'recorded_at':start}]}
        ack=self.good(self.call(client,'/offline/sync/run',operation))
        replay=self.good(self.call(client,'/offline/sync/run',operation))
        self.assertEqual(ack['server_run'],replay['server_run'])
        changed={**operation,'answers':[{**operation['answers'][0],'ordinal':2 if question['correct_ordinal']==1 else 1}]}
        self.assertEqual(self.call(client,'/offline/sync/run',changed).status_code,409)
        changed_end={**operation,'finished_at':(datetime.fromisoformat(start)+timedelta(milliseconds=1)).isoformat()}
        self.assertEqual(self.call(client,'/offline/sync/run',changed_end).status_code,409)
        history=self.good(client.get('/api/account/offline/snapshot'))['history']['items']
        self.assertEqual([(row['id'],row['answered']) for row in history],[(ack['server_run'],1)])
        self.assertFalse(self.good(other.get('/api/account/offline/snapshot'))['history']['items'])
        self.config.public_mode=True
        self.assertEqual(client.get('https://testserver/api/account/offline/status').status_code,403)
        self.config.android_offline_account_allowlist=frozenset([UUID(owner)])
        self.assertTrue(self.good(client.get('https://testserver/api/account/offline/status'))['available'])
        for path in ('status','snapshot','media/1'):
            self.assertEqual(other.get(f'https://testserver/api/account/offline/{path}').status_code,403)
        media=next(path for path in prepared['content']['assets'] if path.startswith('/api/account/offline/media/'))
        download=client.get('https://testserver'+media)
        self.assertEqual(download.status_code,200)
        self.assertIn('no-store',download.headers['Cache-Control'])
        csrf=self.good(client.get('https://testserver/api/session'))['csrf_token']
        public=self.good(client.post('https://testserver/api/account/offline/prepare',headers={'X-CSRF-Token':csrf}))
        self.assertEqual(public['permit']['owner'],owner)
        self.assertEqual(public['content']['links'],prepared['content']['links'])
        self.assertFalse(any(section.get('presentation') for section in public['content']['sections']))
        self.assertEqual(set(public['asset_sizes']),set(public['content']['assets'].values()))
        self.assertIsNone(public['research'])
        self.assertEqual(client.post('https://testserver/api/account/offline/organizer/authorize',
                                     headers={'X-CSRF-Token':csrf}).status_code,404)

    def test_package_preparation_bounds_concurrency_and_releases_slots_on_failure(self):
        clients=[self.owner,self.client(),self.client()]
        for client in clients:
            self.register(client)
            self.confirm(client)
        entered=Barrier(3)
        finish=Event()

        def hold_slot(*args, **kwargs):
            entered.wait(15)
            self.assertTrue(finish.wait(15))
            raise RuntimeError('simulated preparation failure')

        with ThreadPoolExecutor(max_workers=2) as executor:
            with patch('backend.app.android_offline.shared_package',side_effect=hold_slot):
                requests=[executor.submit(self.call,client,'/offline/prepare') for client in clients[:2]]
                try:
                    entered.wait(15)
                    busy=self.call(clients[2],'/offline/prepare')
                    self.assertEqual(busy.status_code,503)
                    self.assertEqual(busy.headers['Retry-After'],'15')
                finally:
                    finish.set()
                for request in requests:
                    with self.assertRaisesRegex(RuntimeError,'simulated preparation failure'):
                        request.result(15)
        self.assertTrue(self.good(self.call(clients[2],'/offline/prepare'))['package'])

    def test_bookmark_deletion_revision_blocks_stale_add_even_when_absent_again(self):
        mobile=self.owner
        email=self.register(mobile)
        self.confirm(mobile)
        pack=self.good(self.call(mobile,'/offline/prepare'))
        self.assertEqual(set(pack['asset_sizes']),set(pack['content']['assets'].values()))
        self.assertEqual(len(pack['asset_sizes']),2731)
        question=next(q['id'] for q in pack['content']['questions'] if 'B' in q['categories'])
        self.assertNotIn(str(question),pack['bookmark_revisions'])
        web=self.client()
        self.good(self.login(web,email))
        web_path=f'/api/bookmarks/{question}?categories=B'
        endpoint='/offline/sync/bookmark'
        stale={'lease':pack['lease'],'version':pack['permit']['version'],'question_id':question,
               'expected':None,'saved':True}
        self.good(web.put(web_path,headers=self.csrf(web)))
        added=self.good(web.get('/api/account/offline/snapshot'))['bookmark_revisions'][str(question)]
        self.good(web.delete(web_path,headers=self.csrf(web)))
        deleted=self.good(web.get('/api/account/offline/snapshot'))['bookmark_revisions'][str(question)]
        self.assertGreater(deleted,added)
        conflict=self.good(self.call(mobile,endpoint,{**stale,'expected_revision':0}))
        self.assertEqual(conflict,{'stamp':None,'revision':deleted,'conflict':True})
        self.assertEqual(self.call(mobile,endpoint,stale).status_code,409)
        self.assertFalse(self.good(web.get('/api/account/offline/snapshot'))['bookmarks'])
        fresh=self.good(self.call(mobile,endpoint,{**stale,'expected_revision':deleted}))
        self.assertGreater(fresh['revision'],deleted)
        self.assertEqual(self.good(self.call(mobile,endpoint,{**stale,'expected_revision':deleted})),fresh)
        self.assertEqual(self.good(self.call(mobile,endpoint,{**stale,'saved':False,'expected_revision':deleted})),
                         {**fresh,'conflict':True})

    def test_signed_exam_replays_canonical_result_and_records_a_single_receipt(self):
        client=self.owner
        self.register(client)
        self.confirm(client)
        owner=self.info(client)['id']
        pack=self.good(self.call(client,'/offline/prepare'))
        ticket=next(t for t in pack['exams'] if t['category']=='B')
        issued=datetime.fromisoformat(pack['permit']['issued'])
        start=issued+timedelta(milliseconds=5)
        correct={q['id']:q['correct_ordinal'] for q in pack['content']['questions']}
        answers=[{'id':str(uuid4()),'question_id':q,'ordinal':correct[q],
                  'recorded_at':(start+timedelta(milliseconds=i)).isoformat()} for i,q in enumerate(ticket['questions'])]
        body={'id':ticket['id'],'ticket':ticket['ticket'],'lease':pack['lease'],'version':pack['permit']['version'],
              'started_at':start.isoformat(),'observed_at':answers[-1]['recorded_at'],'reason':'completed','answers':answers}
        self.assertEqual(self.call(client,'/offline/sync/exam',{**body,'reason':'voluntary'}).status_code,422)
        ack=self.good(self.call(client,'/offline/sync/exam',body))
        self.assertEqual(self.good(self.call(client,'/offline/sync/exam',body)),ack)
        self.assertEqual(self.call(client,'/offline/sync/exam',{**body,'observed_at':start.isoformat()}).status_code,422)
        with accounts.connect() as conn:
            exam=conn.execute("""SELECT e.*,r.started_at FROM exam_attempt e JOIN learning_run r ON r.id=e.run_id
                WHERE r.profile_id=%s AND r.request_id=%s""",(owner,body['id'])).fetchone()
            self.assertEqual((exam['status'],exam['finish_reason'],exam['correct_count']),('passed','completed',20))
            self.assertEqual(exam['started_at'],start)
        third,timeout=(t for t in pack['exams'] if t['category'] in {'A','C'})
        choices={q['id']:next(o['ordinal'] for o in q['options'] if o['ordinal']!=q['correct_ordinal'])
                 for q in pack['content']['questions'] if len(q['options'])>1}
        wrong=[{'id':str(uuid4()),'question_id':q,'ordinal':choices[q],'recorded_at':start.isoformat()}
               for q in third['questions'][:3]]
        failed={**body,'id':third['id'],'ticket':third['ticket'],'answers':wrong,'reason':'third_error','observed_at':start.isoformat()}
        self.assertTrue(self.good(self.call(client,'/offline/sync/exam',failed))['saved'])
        deadline=start+timedelta(minutes=20)
        class ExamTime(datetime):
            @classmethod
            def now(cls,*args,**kwargs):return deadline+timedelta(seconds=1)
        with patch('backend.app.android_offline.datetime',ExamTime):
            elapsed={**body,'id':timeout['id'],'ticket':timeout['ticket'],'answers':[],'reason':'timeout','observed_at':deadline.isoformat()}
            self.assertTrue(self.good(self.call(client,'/offline/sync/exam',elapsed))['saved'])
        with accounts.connect() as conn:
            rows=conn.execute("""SELECT e.finish_reason,e.elapsed_seconds,e.incorrect_count
                FROM exam_attempt e JOIN learning_run r ON r.id=e.run_id WHERE r.profile_id=%s""",(owner,)).fetchall()
            self.assertIn(('timeout',1200,0),[tuple(row.values()) for row in rows])
            self.assertIn(('third_error',0,3),[tuple(row.values()) for row in rows])

    def test_new_offline_consent_requires_a_server_receipt_and_a_fresh_package(self):
        from backend.app.study_pilot import provision
        study.StudyPilot.configure(self)
        alias='test10'
        password='Fixture-'+uuid4().hex
        with accounts.connect(write=True) as conn,conn.transaction():
            self.assertEqual(conn.info.dbname,accounts.DATABASE)
            provision(conn,self.config.edition,issue_credentials=False)
            study.StudyPilot.reset_password(conn,alias,password)
        client=self.owner
        self.good(self.login(client,alias,password))
        owner=self.info(client)['id']
        study.StudyPilot.reset_participant(self,owner)
        self.good(self.call(client,'/confirm/password',{'password':password}))
        with patch.object(self.config,'pilot_terms_document',''):
            blocked=self.good(self.call(client,'/offline/prepare'))
            self.assertTrue(blocked['research_terms_pending'])
            self.assertIsNone(blocked['research'])
        with patch.object(self.config,'pilot_behavior_document',''):
            optional_off=self.good(self.call(client,'/offline/prepare'))['research']
            self.assertTrue(optional_off['policy']['document'])
            self.assertIsNone(optional_off['behavior_policy'])
        package=self.good(self.call(client,'/offline/prepare'))
        pilot=package['research']
        self.assertIsNone(pilot['behavior_grant'])
        self.assertIsNone(self.good(client.get('/api/account/analytics/capture'))['grant'])
        recorded=datetime.fromisoformat(package['permit']['issued'])+timedelta(milliseconds=1)
        questionnaire={'version':'pilot-survey-v2','age':'18-24','study':'theory_exam_passed',
                       'driving':'practice_without_license','familiarity':'often'}
        survey={'id':str(uuid4()),'lease':package['lease'],'version':package['permit']['version'],
                'claim':pilot['claim'],'observed_at':recorded.isoformat(),
                'survey':{'questionnaire':questionnaire,
                          'participation':{'version':pilot['policy']['version'],'granted':True},
                          'behavior':{'version':pilot['behavior_policy']['version'],'granted':True}}}
        with patch.object(self.config,'pilot_behavior_document','Changed document'):
            self.assertEqual(self.call(client,'/offline/sync/research',survey).status_code,409)
        receipt=self.good(self.call(client,'/offline/sync/research',survey))
        self.assertTrue(receipt['saved'])
        self.assertEqual(self.good(self.call(client,'/offline/sync/research',survey)),receipt)
        refreshed=self.good(self.call(client,'/offline/prepare'))['research']
        self.assertIsNone(pilot['behavior_grant'])
        self.assertEqual(datetime.fromisoformat(refreshed['behavior_grant']),recorded)
        self.assertNotEqual(refreshed['claim'],pilot['claim'])
        exported=self.good(self.admin().get('/api/account/admin/pilot/export'))
        row=next(row for row in exported['items'] if row['alias']==alias)
        self.assertEqual(row['questionnaire'],questionnaire)
        self.assertEqual(row['questionnaire_version'],'pilot-survey-v2')
        self.assertEqual(row['participation_version'],pilot['policy']['version'])
        self.assertIsNotNone(row['last_synced_at'])
        self.assertIn(row['next_state'], ('baseline','baseline_wait'))
        grants=[row for row in exported['consent_events'] if row['alias']==alias and row['granted']]
        self.assertIn(('behavior',pilot['behavior_policy']['version'],recorded),
                      [(row['scope'],row['version'],datetime.fromisoformat(row['recorded_at'])) for row in grants])

        self.good(self.call(client,'/pilot/behavior',{'version':refreshed['behavior_policy']['version'],'granted':False},'PUT'))
        self.assertIsNone(self.good(client.get('/api/account/analytics/capture'))['grant'])
        self.assertIsNone(self.good(self.call(client,'/offline/prepare'))['research']['behavior_grant'])

    def test_organizer_prepares_shared_roster_without_participant_sessions(self):
        from backend.app.android_offline import decode_lease
        from backend.app.study_pilot import provision

        study.StudyPilot.configure(self)
        self.assertIn(self.call(self.owner,'/offline/organizer/prepare').status_code,(401,403))
        admin=self.admin()
        self.assertEqual(self.call(admin,'/offline/organizer/prepare').status_code,403)
        self.confirm(admin)
        aliases=('test5','test6','test7','test8')
        with accounts.connect(write=True) as conn,conn.transaction():
            assert conn.info.dbname==accounts.DATABASE
            provision(conn,self.config.edition,issue_credentials=False)
            owners=conn.execute('SELECT account_id FROM study_pilot_participant WHERE alias=ANY(%s)',(list(aliases),)).fetchall()
        for row in owners:
            study.StudyPilot.reset_participant(self,row['account_id'])
        batch=self.good(self.call(admin,'/offline/organizer/prepare'))
        self.assertEqual(len(batch['content']['questions']),2332)
        self.assertEqual(len(batch['content']['sections']),34)
        profiles={profile['alias']:profile for profile in batch['profiles']}
        self.assertEqual(set(profiles),{f'test{i}' for i in range(1,19)})
        for alias in ('test16','test17','test18'):
            self.assertEqual(profiles[alias],{'alias':alias,'status':'reserve'})
        before=self.good(admin.get('/api/account/admin/pilot/export'))
        questionnaire={'version':'pilot-survey-v2','age':'18-24','study':'self_study',
                       'driving':'practice_without_license','familiarity':'occasionally'}
        other=self.admin()
        self.confirm(other)
        expected={}
        for alias in aliases:
            snapshot=profiles[alias]['snapshot']
            pilot=snapshot['research']
            lease=decode_lease(snapshot['lease'],self.config)
            self.assertEqual(lease['organizer'],self.info(admin)['id'])
            self.assertFalse(pilot['accepted'])
            self.assertFalse(pilot['behavior_grant'])
            self.assertEqual(len(pilot['tasks']),3)
            self.assertNotIn('content',snapshot)
            self.assertNotIn('password_hash',snapshot)
            base={'lease':snapshot['lease'],'version':lease['version'],'claim':pilot['claim']}
            now=datetime.fromisoformat(lease['issued'])
            survey={**base,'id':str(uuid4()),'observed_at':now.isoformat(),'survey':{'questionnaire':questionnaire,
                'participation':{'granted':True,'version':pilot['policy']['version']},
                'behavior':{'granted':True,'version':pilot['behavior_policy']['version']}}}
            self.assertEqual(self.call(other,'/offline/organizer/research',survey).status_code,403)
            self.assertTrue(self.good(self.call(admin,'/offline/organizer/research',survey))['saved'])
            task=pilot['tasks'][0]
            answers=[{'id':str(uuid4()),'question_id':q,'ordinal':1,'recorded_at':now.isoformat()} for q in task['baseline']]
            operation={**base,'id':str(uuid4()),'observed_at':now.isoformat(),'assessment':{
                'topic':task['code'],'phase':'baseline','started_at':now.isoformat(),'finished_at':now.isoformat(),'answers':answers}}
            ack=self.good(self.call(admin,'/offline/organizer/research',operation))
            self.assertEqual(self.good(self.call(admin,'/offline/organizer/research',operation)),ack)
            expected[lease['owner']]=len(answers)
        after=self.good(admin.get('/api/account/admin/pilot/export'))
        self.assertEqual(len(before['items']),len(after['items']))
        with accounts.connect() as conn:
            for owner,count in expected.items():
                matches=conn.execute('''SELECT count(a.attempt_id) AS answers FROM study_pilot_run s
                    JOIN learning_attempt a ON a.run_id=s.run_id WHERE s.account_id=%s AND a.profile_id=s.account_id''',
                    (owner,)).fetchone()
                self.assertEqual(matches['answers'],count)

    def test_pilot_reset_rejects_old_shared_lease_without_revoking_organizer(self):
        from backend.app.study_pilot import provision

        study.StudyPilot.configure(self)
        with accounts.connect(write=True) as conn,conn.transaction():
            provision(conn,self.config.edition,issue_credentials=False)
            participant=conn.execute("SELECT account_id,offline_revoked_at FROM study_pilot_participant WHERE alias='test5'").fetchone()

        def set_cutoff(stamp):
            with accounts.connect(write=True) as conn:
                conn.execute('UPDATE study_pilot_participant SET offline_revoked_at=%s WHERE account_id=%s',
                             (stamp,participant['account_id']))

        self.addCleanup(set_cutoff,participant['offline_revoked_at'])
        admin=self.admin()
        self.confirm(admin)
        first=self.good(self.call(admin,'/offline/organizer/prepare'))
        snapshots={p['alias']:p['snapshot'] for p in first['profiles'] if p['status']=='active'}
        question=next(q for q in first['content']['questions'] if 'B' in q['categories'])

        def submit(snapshot):
            stamp=snapshot['permit']['issued']
            body={'lease':snapshot['lease'],'version':snapshot['permit']['version'],'id':str(uuid4()),
                  'source':'random','categories':['B'],'question_ids':[question['id']],
                  'started_at':stamp,'finished_at':stamp,'answers':[{'id':str(uuid4()),
                  'question_id':question['id'],'ordinal':question['correct_ordinal'],'recorded_at':stamp}]}
            return self.call(admin,'/offline/organizer/run',body)

        cutoff=datetime.now(timezone.utc)
        set_cutoff(cutoff)
        rejected=submit(snapshots['test5'])
        self.assertEqual(rejected.status_code,403)
        self.assertIn('дозвіл відкликано',rejected.json()['detail'])
        self.good(submit(snapshots['test6']))
        second=self.good(self.call(admin,'/offline/organizer/prepare'))
        fresh=next(p['snapshot'] for p in second['profiles'] if p['alias']=='test5')
        self.assertEqual(datetime.fromisoformat(fresh['permit']['offline_revoked_at']),cutoff)
        new_run=self.good(submit(fresh))['server_run']
        with accounts.connect() as conn:
            row=conn.execute('SELECT profile_id,is_correct FROM learning_attempt WHERE run_id=%s',(new_run,)).fetchone()
            self.assertEqual(row,{'profile_id':participant['account_id'],'is_correct':True})

    def test_four_pilots_replay_ordered_assessments_consent_and_168_hour_gate(self):
        from backend.app.study_pilot import provision
        study.StudyPilot.configure(self)
        client=self.owner
        aliases=('test1','test2','test3','test4')
        passwords={a:'Fixture-'+uuid4().hex for a in aliases}
        with accounts.connect(write=True) as conn,conn.transaction():
            assert conn.info.dbname==accounts.DATABASE
            provision(conn,self.config.edition,issue_credentials=False)
            for alias in aliases:
                study.StudyPilot.reset_password(conn,alias,passwords[alias])
        transfers=[]
        questionnaire={'version':'pilot-survey-v2','age':'18-24','study':'self_study',
                       'driving':'practice_without_license','familiarity':'occasionally'}
        for index,alias in enumerate(aliases):
            self.good(self.login(client,alias,passwords[alias]))
            owner=self.info(client)['id']
            study.StudyPilot.reset_participant(self,owner)
            self.good(self.call(client,'/confirm/password',{'password':passwords[alias]}))
            if index<2:
                policies=self.good(client.get('/api/account/pilot'))
                self.good(self.call(client,'/pilot/survey',{'questionnaire':questionnaire,
                    'participation':{'version':policies['policy']['version'],'granted':True},
                    'behavior':{'version':policies['behavior_policy']['version'],'granted':True}},'PUT'))
            pack=self.good(self.call(client,'/offline/prepare'))
            pilot=pack['research']
            base={'lease':pack['lease'],'version':pack['permit']['version'],'claim':pilot['claim']}
            start=datetime.fromisoformat(pack['permit']['issued'])+timedelta(milliseconds=5)
            def when(seconds=0):return (start+timedelta(milliseconds=seconds)).isoformat()
            self.assertEqual(len(pilot['tasks']),3)
            self.assertFalse(any(t.get('followup') for t in pilot['tasks']))
            correct={q['id']:q['correct_ordinal'] for q in pack['content']['questions']}
            operations=[]
            if index>=2:
                operations.append({**base,'id':str(uuid4()),'observed_at':when(),'survey':{'questionnaire':questionnaire,
                    'participation':{'granted':True,'version':pilot['policy']['version']},
                    'behavior':{'granted':False,'version':pilot['behavior_policy']['version']}}})
            if index==1:
                self.good(self.call(client,'/pilot/behavior',{'version':pilot['behavior_policy']['version'],'granted':False},'PUT'))
            first=None
            for position,t in enumerate(pilot['tasks'],1):
                mark_id=str(uuid4())
                marks=[{'id':str(uuid4()),'question_id':q,'ordinal':correct[q],'recorded_at':when(position*20+i+1)}
                       for i,q in enumerate(t['baseline'])]
                event={'event_id':str(uuid4()),'run_id':mark_id,'question_id':t['baseline'][0],'observed_at':when(position*20+1),
                       'kind':'sample','wall_ms':1,'active_ms':1}
                operation={**base,'id':mark_id,'observed_at':when(position*20+18),'assessment':{
                    'topic':t['code'],'phase':'baseline','started_at':when(position*20),'finished_at':when(position*20+18),
                    'answers':marks,'events':[event]}}
                if position==1:first=operation
                operations.append(operation)
            if index==0:
                self.assertEqual(self.call(client,'/offline/sync/research',operations[1]).status_code,409)
                draft={**first,'assessment':{**first['assessment'],'finished_at':None,'answers':first['assessment']['answers'][:1]}}
                self.assertFalse(self.good(self.call(client,'/offline/sync/research',draft))['saved'])
            if transfers:
                self.assertEqual(self.call(client,'/offline/sync/research',transfers[0][2][0]).status_code,403)
            transfers.append((alias,owner,operations,first))
            self.good(self.call(client,'/logout'))
        mail=self.register(client)
        with accounts.connect(write=True) as conn:
            assert conn.info.dbname==accounts.DATABASE
            self.assertTrue(accounts.update_role(conn,self.info(client)['id'],'admin'))
        self.good(self.login(client,mail))
        self.confirm(client)
        before=self.good(client.get('/api/account/admin/pilot/export'))
        self.assertFalse(any(a['alias']==aliases[1] and a['selected_ordinal'] for a in before['answers']))
        for _,owner,operations,first in transfers:
            for operation in operations:
                saved=self.good(self.call(client,'/offline/organizer/research',operation))
                self.assertTrue(saved['saved'])
                self.assertEqual(self.good(self.call(client,'/offline/organizer/research',operation)),saved)
            with accounts.connect() as conn:
                expected=datetime.fromisoformat(first['observed_at'])+timedelta(hours=168)
                due=conn.execute('SELECT followup_due FROM study_pilot_assignment WHERE account_id=%s AND topic_code=%s',
                                 (owner,first['assessment']['topic'])).fetchone()['followup_due']
                self.assertEqual(due,expected)
                events=conn.execute('SELECT count(*) AS n FROM learning_interaction WHERE account_id=%s',(owner,)).fetchone()['n']
                self.assertEqual(events,3 if owner==transfers[0][1] else 0)
        export=self.good(client.get('/api/account/admin/pilot/export'))
        self.assertEqual(sum(1 for a in export['answers'] if a['alias'] in aliases and a['phase']=='baseline' and a['selected_ordinal']),96)
        self.assertEqual(len({(row['alias'],row['topic']) for row in export['items']}),54)
        events=[row for row in export['behavior'] if row['alias'] in aliases]
        self.assertEqual({row['alias'] for row in events},{aliases[0]})
        self.assertEqual(len(events),3)
        self.assertTrue(all(row['phase']=='baseline' and row['active_ms']==1 and row['hovers'] is None for row in events))
        refused=[row for row in export['consent_events'] if row['alias'] in aliases[2:] and row['scope']=='behavior'
                 and row['version']==self.config.learning_analytics_version and not row['granted']]
        self.assertEqual({row['alias'] for row in refused},set(aliases[2:]))
        synced=[row for row in export['offline_timing'] if row['alias'] in aliases]
        self.assertEqual(len(synced),12)
        self.assertTrue(all(datetime.fromisoformat(r['synchronized_at'])>datetime.fromisoformat(r['finished_at']) for r in synced))
        self.good(self.call(client,'/logout'))
        alias,owner,_,first=transfers[0]
        self.good(self.login(client,alias,passwords[alias]))
        self.good(self.call(client,'/confirm/password',{'password':passwords[alias]}))
        threshold=datetime.fromisoformat(first['observed_at'])+timedelta(hours=168)
        class TestTime(datetime):
            value=threshold
            @classmethod
            def now(cls,*args,**kwargs):return cls.value
        with patch('backend.app.android_offline.datetime',TestTime):
            TestTime.value=threshold-timedelta(microseconds=1)
            early=self.good(self.call(client,'/offline/prepare'))
            self.assertFalse(any(t.get('followup') for t in early['research']['tasks']))
            TestTime.value=threshold
            ready=self.good(self.call(client,'/offline/prepare'))
            eligible=[t for t in ready['research']['tasks'] if t.get('followup')]
            self.assertEqual([t['code'] for t in eligible],[first['assessment']['topic']])
            TestTime.value=threshold+timedelta(seconds=1)
            start=threshold+timedelta(milliseconds=10)
            body={'id':str(uuid4()),'lease':ready['lease'],'version':ready['permit']['version'],
                  'claim':ready['research']['claim'],'observed_at':start.isoformat(),'assessment':{
                  'topic':eligible[0]['code'],'phase':'followup','started_at':start.isoformat(),
                  'finished_at':start.isoformat(),'answers':[{'id':str(uuid4()),'question_id':q,
                  'ordinal':1,'recorded_at':start.isoformat()} for q in eligible[0]['followup']]}}
            self.assertTrue(self.good(self.call(client,'/offline/sync/research',body))['saved'])

    def test_server_plans_match_online_review_for_a_b_c_and_c_fallback(self):
        from backend.app.personal_review import study_day
        from backend.app.study_pilot import provision
        study.StudyPilot.configure(self)
        client=self.owner
        cases=(('test11','A','A',False),('test14','B','B',False),('test13','C','C',True),('test9','C','B',False))
        passwords={alias:'Fixture-'+uuid4().hex for alias,*_ in cases}
        with accounts.connect(write=True) as conn,conn.transaction():
            assert conn.info.dbname==accounts.DATABASE
            provision(conn,self.config.edition,issue_credentials=False)
            for alias in passwords:
                study.StudyPilot.reset_password(conn,alias,passwords[alias])
        for alias,assigned,actual,consent in cases:
            with self.subTest(alias=alias):
                self.good(self.login(client,alias,passwords[alias]))
                owner=self.info(client)['id']
                study.StudyPilot.reset_participant(self,owner)
                policy=self.good(client.get('/api/account/pilot'))
                self.good(self.call(client,'/pilot/survey',{
                    'questionnaire':{'age':'18-24','study':'studied','driving':'under2','familiarity':'training'},
                    'participation':{'version':policy['policy']['version'],'granted':True},
                    'behavior':{'version':policy['behavior_policy']['version'],'granted':consent}},'PUT'))
                tasks=self.good(client.get('/api/account/pilot'))['topics']
                for index,t in enumerate(tasks):
                    run=study.StudyPilot.open(self,t)['run']
                    if consent and not index:
                        state=self.good(client.get('/api/account/analytics/capture'))
                        events=[{'event_id':str(uuid4()),'run_id':run['id'],'question_id':q['id'],
                                 'observed_at':state['server_time'],'kind':'view','mouse_supported':False}
                                for q in run['questions']]
                        self.assertEqual(self.good(self.call(client,'/analytics/interactions',{
                            'version':1,'grant':state['grant'],'events':events}))['inserted'],len(events))
                    study.StudyPilot.complete_run(self,run,baseline=True)
                self.good(self.call(client,'/confirm/password',{'password':passwords[alias]}))
                with accounts.connect() as conn:
                    tomorrow=study_day(conn)+timedelta(days=1)
                with patch('backend.app.android_research.study_day',return_value=tomorrow):
                    pack=self.good(self.call(client,'/offline/prepare'))
                    pilot=pack['research']
                    task=next(t for t in pilot['tasks'] if t.get('review'))
                    plan=task['review']
                    online=study.StudyPilot.open(self,{'code':task['code']})['lesson']
                    self.assertEqual((task['assigned'],plan['actual']),(assigned,actual))
                    self.assertEqual((plan['id'],plan['rules'],plan['rule_ids']),
                                     (online['plan'],online['rules'],[rule['id'] for rule in online['rules']]))
                    self.assertTrue(plan['reason'] if assigned!=actual else True)
                    with accounts.connect() as conn:
                        saved=conn.execute('SELECT question_ids FROM review_plan WHERE id=%s',(plan['id'],)).fetchone()
                    self.assertEqual(plan['question_ids'],saved['question_ids'])
                    time=datetime.fromisoformat(pack['permit']['issued'])+timedelta(milliseconds=20)
                    correct={q['id']:q['correct_ordinal'] for q in pack['content']['questions']}
                    body={'id':str(uuid4()),'lease':pack['lease'],'version':pack['permit']['version'],'claim':pilot['claim'],
                          'observed_at':time.isoformat(),'assessment':{'topic':task['code'],'phase':'review',
                          'started_at':time.isoformat(),'finished_at':time.isoformat(),'answers':[
                          {'id':str(uuid4()),'question_id':q,'ordinal':correct[q],'recorded_at':time.isoformat()}
                          for q in plan['question_ids']]}}
                    self.assertTrue(self.good(self.call(client,'/offline/sync/research',body))['saved'])
                    with accounts.connect() as conn:
                        result=conn.execute('SELECT outcome,completed_at FROM review_plan WHERE id=%s',(plan['id'],)).fetchone()
                        self.assertEqual((result['outcome'],result['completed_at']),('passed',time))
                self.good(self.call(client,'/logout'))
