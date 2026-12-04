"""Consent, owned sessions and research features against isolated PostgreSQL."""
from datetime import datetime, timezone
import os
import unittest
from uuid import uuid4

from pydantic import SecretStr

from backend.app.learning_features import export_examples
from backend.tests import test_accounts as fixture

connect = fixture.connect


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class LearningInteractions(unittest.TestCase):
    setUpClass=classmethod(fixture.AccountTests.setUpClass.__func__)
    setUp=fixture.AccountTests.setUp
    for _helper in ('deliver','client','csrf','call','good','start_otp','verify','register','login','info','admin','confirm','issue'):
        locals()[_helper]=getattr(fixture.AccountTests,_helper)

    def configure(self):
        self.config.learning_analytics_version='isolated-interaction-v1'
        self.config.analytics_controller='Synthetic controller'
        self.config.analytics_privacy_email='privacy@test.invalid'
        self.config.analytics_retention_days=14

    def opt_in(self,client):
        self.good(self.call(client,'/analytics-consent',
            {'granted':True,'policy_version':self.config.learning_analytics_version},method='PUT'))
        return self.good(client.get('/api/account/analytics/capture'))['grant']

    def run_with(self,client,ids,source='topic'):
        return self.good(client.post('/api/runs',headers=self.csrf(client),json={
            'request_id':str(uuid4()),'categories':['B'],'size':len(ids),'question_ids':ids,'study_source':source,
        }))

    def answer_question(self,client,run,question,correct,key=None):
        with connect() as db:
            choice=db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct=%s LIMIT 1',
                              (question,correct)).fetchone()['ordinal']
        return self.good(client.post('/api/answers',headers=self.csrf(client),json={
            'run_id':run['id'],'attempt_id':key or str(uuid4()),'question_id':question,'selected_ordinal':choice,
        }))

    def event(self,run,question,kind,**fields):
        return {'event_id':str(uuid4()),'run_id':run['id'],'question_id':question,
                'observed_at':datetime.now(timezone.utc).isoformat(),'kind':kind,**fields}

    def test_completed_ordinary_practice_capture_is_consented_and_idempotent(self):
        self.configure()
        self.register(self.owner)
        grant=self.opt_in(self.owner)
        run=self.run_with(self.owner,[219])
        self.answer_question(self.owner,run,219,False)
        event=lambda: self.event(run,219,'explanation',telemetry_version=2,learning_stage='completed_review')
        send=lambda events: self.good(self.call(self.owner,'/analytics/interactions',{'version':1,'grant':grant,'events':events}))
        self.assertEqual(send([event()])['inserted'],0)
        self.good(self.owner.post('/api/runs/'+run['id']+'/finish',headers=self.csrf(self.owner)))
        recorded=event()
        self.assertEqual(send([recorded])['accepted'],[recorded['event_id']])
        self.assertEqual(send([recorded])['inserted'],0)
        with connect() as db:
            row=db.execute('SELECT learning_stage,telemetry_version FROM learning_interaction WHERE event_id=%s',
                           (recorded['event_id'],)).fetchone()
        self.assertEqual(row,{'learning_stage':'completed_review','telemetry_version':2})

    def test_ingest_resume_reports_and_withdrawal(self):
        self.configure()
        self.app.state.learning.analytics_origin='learner'
        client=self.owner
        email=self.register(client)
        owner=self.info(client)['id']
        admin=self.admin()
        other=self.client();self.register(other)
        with connect() as db:
            media=db.execute('''SELECT m.question_id,m.media_id,m.ordinal FROM question_media m
                WHERE m.question_id=ANY(ARRAY[1360,1372,1373,1374,1376,1453]) LIMIT 1''').fetchone()
        initial=self.run_with(client,[219])
        first=self.event(initial,219,'view',mouse_supported=False)
        endpoint='/analytics/interactions'
        denied={'version':1,'grant':datetime.now(timezone.utc).isoformat(),'events':[first]}
        self.assertEqual(self.call(client,endpoint,denied).status_code,403)
        self.answer_question(client,initial,219,True)
        self.good(client.post('/api/runs/'+initial['id']+'/finish',headers=self.csrf(client)))
        past_mistake=self.run_with(client,[219])
        self.answer_question(client,past_mistake,219,False)
        self.good(client.post('/api/runs/'+past_mistake['id']+'/finish',headers=self.csrf(client)))
        base=f'/api/account/admin/users/{owner}/learning-analytics'
        self.assertEqual(client.get(base).status_code,403)
        before=self.good(admin.get(base))
        self.assertEqual(before['capture'],'not_permitted')
        self.assertIsNone(before['behavior']['skips'])
        self.assertEqual(before['summary']['answers'],2)
        grant=self.opt_in(client)
        ids=[media['question_id'],220,219,315]
        run=self.run_with(client,ids)
        self.assertEqual(self.good(client.get('/api/account/practice/current')),{'id':run['id']})
        first,second,third,fourth=ids
        view=lambda q:self.event(run,q,'view',mouse_supported=True)
        events=[view(first),self.event(run,first,'sample',wall_ms=12000,active_ms=12000,hover_ms=2600,
                                      hovers=3,switches=2,hover_returns=1)]
        key=str(uuid4())
        saved=self.answer_question(client,run,first,True,key)
        self.assertEqual(saved,self.answer_question(client,run,first,True,key))
        events += [self.event(run,first,'image',image_media_id=media['media_id']),self.event(run,first,'sample',image_ms=750),
                   self.event(run,first,'move',destination_id=second),view(second),
                   self.event(run,second,'sample',wall_ms=14000,active_ms=9000)]
        self.answer_question(client,run,second,False)
        events += [self.event(run,second,'explanation'),self.event(run,second,'sample',explanation_ms=850),
                   self.event(run,second,'move',destination_id=third),view(third),
                   self.event(run,third,'move',destination_id=fourth),view(fourth),
                   self.event(run,fourth,'move',destination_id=third),view(third)]
        self.answer_question(client,run,third,False)
        events.append(self.event(run,third,'leave'))
        with connect() as db:
            score=db.execute('SELECT sum(points) AS n FROM account_rating_event WHERE account_id=%s',(owner,)).fetchone()['n']
            self.assertGreater(score,0)
        batch={'version':1,'grant':grant,'events':events}
        receipt=self.good(self.call(client,endpoint,batch))
        self.assertEqual(receipt['inserted'],len(events))
        again=self.good(self.call(client,endpoint,batch))
        self.assertEqual((set(again['accepted']),again['inserted']),(set(receipt['accepted']),0))
        bad={**events[0],'coordinates':[2,4]}
        self.assertEqual(self.call(client,endpoint,{**batch,'events':[bad]}).status_code,422)
        foreign_grant=self.opt_in(other)
        foreign=self.good(self.call(other,endpoint,{**batch,'grant':foreign_grant}))
        self.assertEqual(foreign,{'accepted':[],'inserted':0})
        self.assertEqual(admin.get(base+'/'+initial['id']).status_code,200)
        self.assertEqual(admin.get(f"/api/account/admin/users/{self.info(other)['id']}/learning-analytics/{run['id']}").status_code,404)
        self.good(self.call(client,'/logout'))
        restarted=self.client();self.good(self.login(restarted,email))
        self.assertEqual(self.good(restarted.get('/api/account/practice/current')),{'id':run['id']})
        self.assertEqual(len(self.good(restarted.get('/api/runs/'+run['id']))['answers']),3)
        summary=self.good(admin.get(base))
        self.assertEqual((summary['summary']['sessions'],summary['summary']['answers'],summary['summary']['correct']),(3,5,2))
        self.assertEqual(summary['summary']['repeated_errors'],1)
        self.assertEqual(summary['capture'],'permitted')
        self.assertEqual((summary['behavior']['avg_active_ms'],summary['behavior']['median_active_ms']),(10500,10500))
        self.assertEqual((summary['behavior']['backwards'],summary['behavior']['skips']),(1,2))
        self.assertEqual((summary['behavior']['images'],summary['behavior']['explanations']),(1,1))
        detail=self.good(admin.get(base+'/'+run['id']))
        self.assertEqual(detail['mode'],'topic')
        by_id={row['question_id']:row for row in detail['items']}
        self.assertEqual(by_id[first]['image_ordinals'],[media['ordinal']])
        self.assertTrue(by_id[third]['returned_after_skip'])
        self.assertTrue(by_id[third]['answered_after_skip'])
        self.assertTrue(by_id[third]['was_correct'])
        self.assertEqual(by_id[third]['prior_attempts'],2)
        self.assertEqual(by_id[third]['prior_errors'],1)
        self.assertIsNone(by_id[fourth]['is_correct'])
        with connect() as db:
            self.assertEqual(db.execute('SELECT sum(points) AS n FROM account_rating_event WHERE account_id=%s',(owner,)).fetchone()['n'],score)
            self.assertEqual(db.execute('SELECT count(*) AS n FROM learning_interaction WHERE account_id=%s',(owner,)).fetchone()['n'],len(events))
        self.good(restarted.post('/api/runs/'+run['id']+'/finish',headers=self.csrf(restarted)))
        self.assertIsNone(self.good(restarted.get('/api/account/practice/current')))
        self.good(self.call(restarted,'/analytics-consent',{'granted':False},method='PUT'))
        self.assertEqual(self.call(restarted,endpoint,batch).status_code,403)
        self.assertEqual(self.good(admin.get(base))['summary'],summary['summary'])
        self.assertIsNone(self.good(admin.get(base))['behavior']['mouse_supported'])
        renewed=self.opt_in(restarted)
        self.assertNotEqual(renewed,grant)
        self.assertEqual(self.call(restarted,endpoint,batch).status_code,403)

    def test_mobile_metrics_and_research_cutoff(self):
        self.configure()
        self.config.learning_research_version='isolated-research-v1'
        self.config.learning_research_description='Synthetic example with separate permission.'
        self.config.learning_research_secret=SecretStr('isolated-'+'r'*40)
        self.app.state.learning.analytics_origin='learner'
        client=self.owner;self.register(client)
        owner=self.info(client)['id']
        grant=self.opt_in(client)
        research='/analytics-research-consent'
        self.good(self.call(client,research,{'granted':True,'policy_version':'isolated-research-v1'},method='PUT'))
        run=self.run_with(client,[219])
        view=self.event(run,219,'view',mouse_supported=False)
        sample=self.event(run,219,'sample',wall_ms=13000,active_ms=12000)
        self.good(self.call(client,'/analytics/interactions',{'version':1,'grant':grant,'events':[view,sample]}))
        self.answer_question(client,run,219,False)
        self.good(client.post('/api/runs/'+run['id']+'/finish',headers=self.csrf(client)))
        second=self.run_with(client,[219])
        # A backdated sample received after the second run started is not a prior feature.
        late={**sample,'event_id':str(uuid4()),'wall_ms':17000,'active_ms':16000}
        self.good(self.call(client,'/analytics/interactions',{'version':1,'grant':grant,'events':[late]}))
        self.answer_question(client,second,219,True)
        admin=self.admin()
        route=f'/api/account/admin/users/{owner}/learning-analytics'
        self.assertIs(self.good(admin.get(route))['behavior']['mouse_supported'],False)
        with connect() as db:
            self.assertFalse(db.execute('SELECT is_test FROM learner_account WHERE id=%s',(owner,)).fetchone()['is_test'])
            examples=list(export_examples(db,self.config))
        examples=[row for row in examples if row['question_id']==219]
        self.assertEqual(len(examples),2)
        self.assertNotIn(owner,str(examples))
        self.assertEqual([row['outcome_correct'] for row in examples],[False,True])
        self.assertIsNone(examples[0]['features']['prior_active_ms']['value'])
        self.assertEqual(examples[1]['features']['prior_active_ms']['value'],12000)
        self.assertEqual(examples[1]['features']['prior_skips']['value'],0)
        self.assertFalse(examples[1]['features']['prior_mouse_switches']['available'])
        self.good(self.call(client,research,{'granted':False},method='PUT'))
        with connect() as db:
            self.assertEqual(list(export_examples(db,self.config)),[])
