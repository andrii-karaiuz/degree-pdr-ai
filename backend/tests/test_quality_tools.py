"""Quality and privacy routes against the existing isolated reference database."""
import os
import unittest
from uuid import uuid4

from backend.tests import test_accounts as fixture
from author_notes_isolated import connect


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class QualityTools(unittest.TestCase):
    setUpClass=classmethod(fixture.AccountTests.setUpClass.__func__)
    setUp=fixture.AccountTests.setUp
    for _helper in ('deliver','client','csrf','call','good','start_otp','verify','register','login','info',
                    'admin','confirm','issue','practice','question_id','answer'):
        locals()[_helper]=getattr(fixture.AccountTests,_helper)

    def test_material_dropdown_uses_published_links_and_keeps_search_scope(self):
        email=self.register(self.owner)
        admin=self.admin()
        with connect() as db:
            key=db.execute('SELECT source_key FROM practice_question WHERE id=1004').fetchone()['source_key']
        path='/api/search/questions'
        def search(material,term='',client=admin):
            return client.get(path,params={'material':material,'q':term,'categories':'B'})
        totals={name:self.good(search(name))['total'] for name in ('all','rules','school_note','video')}
        for name in ('rules','school_note','video'):
            self.assertGreater(totals[name],0)
            self.assertLess(totals[name],totals['all'])
        self.assertEqual([row['id'] for row in self.good(search('rules',key))['items']],[1004])
        self.assertEqual([row['id'] for row in self.good(search('video',key))['items']],[1004])
        self.assertEqual([row['source_key'] for row in self.good(search('school_note','4:14'))['items']],['4:14'])
        self.assertEqual(self.good(search('video','4:14'))['total'],0)
        term=self.good(search('all',key))['items'][0]['excerpt'].split()[0]
        self.assertTrue(any(row['id']==1004 for row in self.good(search('video',term))['items']))
        self.assertEqual(search('video',key,self.owner).status_code,403)
        self.assertEqual(search('all',key,self.owner).status_code,200)
        body={'request_id':str(uuid4()),'run_type':'search','search_query':key,
              'search_material':'video','categories':['B'],'size':1}
        self.assertEqual(self.owner.post('/api/runs',json=body,headers=self.csrf(self.owner)).status_code,403)
        run=self.good(admin.post('/api/runs',json=body,headers=self.csrf(admin)))
        self.assertEqual([q['id'] for q in run['questions']],[1004])

    def test_report_context_rate_limits_status_audit_and_private_notifications(self):
        self.register(self.owner)
        admin=self.admin()
        self.confirm(admin)
        code=self.issue(admin,count=1)
        self.good(self.call(self.owner,'/activate',{'code':code['code']}))
        owner=self.info(self.owner)['id']
        session=self.practice(self.owner,219)
        foreign=self.practice(admin,219)
        with connect() as db:
            block=db.execute('''SELECT b.id FROM regulation_block b JOIN regulation_revision r ON r.id=b.revision_id
                WHERE r.is_current AND b.locator='n311' ''').fetchone()['id']
            lecture=db.execute('SELECT id FROM video_lecture WHERE duration_seconds>120 ORDER BY id LIMIT 1').fetchone()['id']
        endpoint='/problem-reports'
        base='/api/account/admin/problem-reports'
        marker='Перевірка звернення '+uuid4().hex
        contexts=[
            ('answer',{'kind':'question','question_id':219,'run_id':session['id']}),
            ('rule_text',{'kind':'theory','block_id':block}),
            ('timecode',{'kind':'video','video_id':lecture,'start':90}),
            ('progress',{'kind':'application','page':'cabinet'}),
        ]
        sample={'request_id':str(uuid4()),'category':'answer','description':marker,'context':contexts[0][1]}
        self.assertEqual(self.call(self.owner,endpoint,{**sample,'attachment':'aGVsbG8='}).status_code,422)
        self.assertEqual(self.call(self.owner,endpoint,{**sample,'description':'x'*2001}).status_code,422)
        self.assertEqual(self.call(self.owner,endpoint,{**sample,'description':'access_token=sent-by-mistake'}).status_code,422)
        self.assertEqual(self.call(self.owner,endpoint,{**sample,'context':{**sample['context'],'run_id':foreign['id']}}).status_code,404)
        self.assertEqual(self.call(self.owner,endpoint,{**sample,'context':{**sample['context'],'question_id':220}}).status_code,404)
        self.assertEqual(self.call(self.owner,endpoint,{**sample,'category':'timecode'}).status_code,422)
        cases={}
        for kind,context in contexts:
            report={**sample,'request_id':str(uuid4()),'category':kind,'context':context}
            result=self.good(self.call(self.owner,endpoint,report))
            self.assertEqual(self.good(self.call(self.owner,endpoint,report)),result)
            cases[kind]=result['number']
        self.assertEqual(self.call(self.owner,endpoint,{**sample,'description':marker+' ще одне'}).status_code,429)
        self.assertEqual(self.owner.get(base).status_code,403)
        rows=self.good(admin.get(base,params={'q':marker,'status':'new'}))['items']
        self.assertEqual([row['number'] for row in rows],list(reversed(list(cases.values()))))
        rows={row['category']:row for row in rows}
        self.assertTrue(rows['answer']['context']['href'].startswith('#question/'))
        self.assertTrue(rows['rule_text']['context']['href'].endswith('/n311'))
        self.assertEqual(rows['timecode']['context']['start'],90)
        self.assertTrue(rows['timecode']['context']['youtube_id'])
        self.assertEqual(rows['progress']['context'],{'label':'Кабінет','page':'cabinet'})
        row=rows['answer']
        detail='/admin/problem-reports/'+row['id']
        self.assertEqual(self.owner.get(base+'/'+row['id']).status_code,403)
        self.assertEqual(self.call(self.owner,detail,{'revision':1,'status':'resolved'},'PATCH').status_code,403)
        self.assertEqual(self.good(admin.get(base+'/'+row['id']))['description'],marker)
        self.good(self.call(admin,detail,{'revision':1,'status':'in_progress'},'PATCH'))
        self.assertEqual(self.call(admin,detail,{'revision':1,'status':'resolved'},'PATCH').status_code,409)
        self.good(self.call(admin,detail,{'revision':2,'text':'Внутрішня примітка'},'PATCH'))
        resolved=self.good(self.call(admin,detail,{'revision':3,'status':'resolved'},'PATCH'))
        self.assertEqual([event['status'] for event in resolved['events']],['in_progress',None,'resolved'])
        rejection='/admin/problem-reports/'+rows['rule_text']['id']
        self.assertEqual(self.call(admin,rejection,{'revision':1,'status':'rejected'},'PATCH').status_code,422)
        self.good(self.call(admin,rejection,{'revision':1,'status':'rejected','text':'Потрібне уточнення'},'PATCH'))
        self.assertEqual(self.good(admin.get(base,params={'category':'answer','status':'resolved','q':marker}))['items'][0]['id'],row['id'])
        with connect() as db:
            actions=db.execute('SELECT action FROM account_audit WHERE object_id=%s ORDER BY id',(row['id'],)).fetchall()
            self.assertEqual([r['action'] for r in actions],['problem_report_status','problem_report_note','problem_report_status'])
            notices=db.execute("SELECT body FROM account_notification WHERE account_id=%s AND event_key LIKE 'problem-report:%%'",
                               (owner,)).fetchall()
            self.assertEqual(len(notices),2)
            self.assertTrue(any('Проблему виправлено' in item['body'] for item in notices))
            self.assertTrue(all('Внутрішня примітка' not in item['body'] for item in notices))

    def test_consent_defaults_to_off_and_revocation_preserves_answers(self):
        self.config.analytics_policy_version='test-v1'
        self.config.analytics_controller='Isolated controller'
        self.config.analytics_privacy_email='privacy@test.invalid'
        self.config.analytics_retention_days=14
        client=self.owner
        email=self.register(client)
        owner=self.info(client)['id']
        consent='/analytics-consent'
        timing='/analytics/answer-time'
        version='test-v1'
        self.assertFalse(self.good(client.get('/api/account'+consent))['active'])
        attempt=str(uuid4())
        body={'attempt_id':attempt,'bucket':'5_to_15s'}
        self.assertEqual(self.call(client,timing,body).status_code,403)
        self.assertEqual(self.call(client,consent,{'granted':True,'policy_version':'stale'},'PUT').status_code,409)
        self.assertTrue(self.good(self.call(client,consent,{'granted':True,'policy_version':version},'PUT'))['active'])
        self.assertEqual(self.call(client,timing,body).status_code,404)
        run=self.practice(client,219)
        with connect() as db:
            ordinal=db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=219 AND is_correct').fetchone()['ordinal']
        self.good(client.post('/api/answers',headers=self.csrf(client),json={'run_id':run['id'],'question_id':219,
            'selected_ordinal':ordinal,'attempt_id':attempt,'elapsed_ms':2000}))
        self.assertTrue(self.good(self.call(client,timing,body))['accepted'])
        self.assertEqual(self.call(client,timing,{**body,'mouse':[1,2]}).status_code,422)
        self.good(self.call(client,'/logout'))
        self.good(self.login(client,email))
        self.assertTrue(self.good(client.get('/api/account'+consent))['active'])
        self.assertFalse(self.good(self.call(client,consent,{'granted':False},'PUT'))['active'])
        self.assertEqual(self.call(client,timing,body).status_code,403)
        self.assertEqual(len(self.good(client.get('/api/runs/'+run['id']))['answers']),1)
        with connect() as db:
            self.assertFalse(db.execute('SELECT 1 FROM optional_answer_timing WHERE account_id=%s',(owner,)).fetchone())
            self.assertIsNone(db.execute('SELECT elapsed_ms FROM learning_attempt WHERE attempt_id=%s',(attempt,)).fetchone()['elapsed_ms'])
            events=db.execute('SELECT granted,policy_version FROM analytics_consent_event WHERE account_id=%s ORDER BY id',(owner,)).fetchall()
            self.assertEqual(events,[{'granted':True,'policy_version':version},{'granted':False,'policy_version':version}])
        joined=self.client()
        self.register(joined)
        self.assertFalse(self.good(joined.get('/api/account'+consent))['active'])
        self.assertTrue(self.good(self.call(joined,consent,{'granted':True,'policy_version':version},'PUT'))['active'])
