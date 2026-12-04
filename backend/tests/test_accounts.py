"""Exercises the actual account and learning routes using an isolated PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
from threading import Barrier
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.app.accounts import digest
from backend.app.account_maintenance import send_pending_notice
from backend.app.main import create_app
from backend.app import password_login_limit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'database/scripts'))
from author_notes_isolated import connect, settings, DATABASE
from category_postgres_importer import apply_migrations
from manage_account_admin import update_role


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS') == '1', 'Named isolated PostgreSQL only')
class AccountTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with connect(write=True) as conn:
            assert conn.info.dbname == DATABASE
            apply_migrations(conn)
            apply_migrations(conn)

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.password = 'Synthetic strong test password 1'
        self.sent = {}
        config = settings().model_copy(update={
            'accounts_enabled': True, 'school_code_encryption_key':SecretStr('cHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHA='), 'school_code_secret': SecretStr('test-only-'+'s'*40),
            'auth_secret': SecretStr('test-only-'+'v'*40),
            'smtp_host': 'smtp.test.invalid', 'smtp_from': 'no-reply@test.invalid',
            'sms_sid': 'AC'+'a'*32, 'sms_token': SecretStr('local-test'), 'sms_from': '+12025550199',
            'google_client_id': 'isolated-google', 'google_client_secret': SecretStr('local-test'),
            'public_origin': 'http://127.0.0.1:5191',
        })
        self.config = config
        stack.enter_context(patch('backend.app.account_providers.deliver', side_effect=self.deliver))
        self.app = create_app(config)
        self.address = str(uuid4())
        self.owner = stack.enter_context(TestClient(self.app, client=(self.address, 50000)))

    def deliver(self, _, channel, destination, code):
        self.sent[(channel,destination)] = code

    def client(self, same_address=False):
        address = self.address if same_address else str(uuid4())
        client = TestClient(self.app, client=(address, 50000))
        self.addCleanup(client.close)
        return client

    def csrf(self, client):
        state = client.get('/api/session')
        self.assertEqual(state.status_code, 200, state.text)
        return {'X-CSRF-Token': state.json()['csrf_token']}

    def call(self, client, path, data=None, method='POST'):
        return client.request(method, '/api/account'+path, json=data, headers=self.csrf(client))

    def good(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def start_otp(self, client, destination, purpose='register', channel='email'):
        return self.good(self.call(client,'/challenge',{'channel':channel,
                         'purpose':purpose,'destination':destination,
                         **({'terms_version':self.config.terms_version} if purpose=='register' else {})}))['id']

    def verify(self, client, identity, code, password=None):
        return self.call(client,'/challenge/verify',{'id':identity,'code':code,'password':password,
                         'first_name':'Тестовий','last_name':'Учень','terms_version':self.config.terms_version})

    def register(self, client):
        email = f'test-{uuid4().hex}@test.invalid'
        identity = self.start_otp(client,email)
        self.good(self.verify(client,identity,self.sent['email',email],self.password))
        return email

    def register_research(self,client):
        email=AccountTests.register(self,client)
        self.app.state.learning.research_account_ids |= {UUID(self.info(client)['id'])}
        return email

    def test_pro_review_entitlements_preserve_basic_history_and_research_stays_separate(self):
        email=f'test1@{uuid4().hex}.test.invalid'
        challenge=self.start_otp(self.owner,email)
        self.good(self.verify(self.owner,challenge,self.sent['email',email],self.password))
        owner=self.info(self.owner)
        self.assertFalse(owner['research_access'])
        self.assertFalse(owner['school_access'])
        root='/api/account/review'
        identity=uuid4()
        paths=(self.owner.get(root+'/lessons'),self.owner.get(f'{root}/lessons/{identity}'),
               self.call(self.owner,'/review/lessons/1/start?categories=B'),
               self.call(self.owner,f'/review/plans/{identity}/start'),
               self.call(self.owner,f'/review/plans/{identity}/position',{'position':0},method='PUT'))
        for response in paths:
            self.assertEqual(response.status_code,403)
            self.assertEqual(response.headers['X-PDR-Required-Access'],'school')
        self.assertTrue(self.good(self.owner.get(root+'/blocks'))['blocks'])
        run=self.practice(self.owner,1004)
        self.answer(self.owner,run,1004)
        self.good(self.owner.post(f"/api/runs/{run['id']}/finish",headers=self.csrf(self.owner)))
        self.assertTrue(self.good(self.owner.get(f"/api/runs/{run['id']}/review"))['answers'])
        self.assertTrue(self.good(self.owner.get('/api/me/completed-runs'))['items'])
        self.assertEqual(self.owner.get('/api/theory/videos').status_code,403)

        researcher=self.client()
        self.register_research(researcher)
        research=self.good(researcher.get('/api/session'))['account']
        self.assertTrue(research['research_access'])
        self.assertFalse(research['school_access'])
        self.good(researcher.get(root+'/lessons'))
        self.assertTrue(self.good(researcher.get('/api/theory/videos')))
        research_run=self.practice(researcher,1004)
        self.answer(researcher,research_run,1004)
        self.good(researcher.get(f"/api/runs/{research_run['id']}/questions/1004/explanation"))
        self.assertFalse(self.good(researcher.get('/api/account/payment'))['enabled'])
        self.assertIsNone(self.good(self.call(researcher,'/pro-interest/offer',{'placement':'cabinet'}))['offer_id'])
        locked={'event_id':str(uuid4()),'feature_key':'ai_review','source_screen':'tests_home'}
        self.good(self.call(researcher,'/pro-interest/click',locked))
        self.good(self.call(self.owner,'/pro-interest/click',locked))
        with connect() as conn:
            row=conn.execute('SELECT account_id,feature_key FROM pro_interest_event WHERE id=%s',(locked['event_id'],)).fetchone()
            self.assertEqual((str(row['account_id']),row['feature_key']),(owner['id'],'ai_review'))
            self.assertFalse(conn.execute('SELECT school_access FROM learner_account WHERE id=%s',(research['id'],)).fetchone()['school_access'])
        self.assertEqual(researcher.get(root+'/demo').status_code,403)

        admin=self.admin()
        self.confirm(admin)
        self.good(self.call(self.owner,'/activate',{'code':self.issue(admin)['code']}))
        paid=self.info(self.owner)
        self.assertTrue(paid['school_access'])
        self.assertFalse(paid['research_access'])
        self.good(self.owner.get(root+'/lessons'))
        self.assertTrue(self.good(self.owner.get('/api/theory/videos')))

    def test_pro_interest_clicks_offers_and_confirmed_conversions(self):
        self.register(self.owner)
        admin=self.admin()
        owner=self.info(self.owner)['id']
        other=self.client()
        self.register(other)
        path='/pro-interest/click'
        event=str(uuid4())
        video={'event_id':event,'feature_key':'video','source_screen':'theory_home'}
        explain={'event_id':str(uuid4()),'feature_key':'explanations','source_screen':'quiz'}
        self.assertEqual(self.call(self.owner,path,{**video,'source_screen':'quiz'}).status_code,422)
        self.assertEqual(self.owner.post('/api/account'+path,json=video).status_code,403)
        self.assertEqual(self.call(self.client(),path,video).status_code,401)
        self.assertIsNone(self.good(self.call(admin,path,video))['offer_id'])
        for _ in range(2):
            self.assertIsNone(self.good(self.call(self.owner,path,video))['offer_id'])
        self.good(self.call(other,f'{path}/{event}/buy'))
        self.good(self.call(self.owner,f'{path}/{event}/dismiss'))
        self.assertIsNone(self.good(self.call(self.owner,path,explain))['offer_id'])
        self.assertEqual(self.owner.get('/api/account/admin/pro-interest').status_code,403)

        self.answer(self.owner,self.practice(self.owner,1004),1004)
        offer=self.good(self.call(self.owner,'/pro-interest/offer',{'placement':'cabinet'}))['offer_id']
        self.assertIsNotNone(offer)
        self.assertIsNone(self.good(self.call(self.owner,'/pro-interest/offer',{'placement':'tests_home'}))['offer_id'])
        self.good(self.call(other,f'/pro-interest/offer/{offer}/shown'))
        with connect() as conn:
            self.assertIsNone(conn.execute('SELECT shown_at FROM pro_interest_offer WHERE id=%s',(offer,)).fetchone()['shown_at'])
        for _ in range(2):
            self.good(self.call(self.owner,f'/pro-interest/offer/{offer}/shown'))
        self.good(self.call(self.owner,f"{path}/{explain['event_id']}/buy"))
        self.good(self.call(self.owner,f"{path}/{explain['event_id']}/dismiss"))
        self.assertIsNone(self.good(self.call(self.owner,'/pro-interest/offer',{'placement':'tests_home'}))['offer_id'])

        def report(status='all'):
            data=self.good(admin.get('/api/account/admin/pro-interest',params={'status':status,'feature':'video','limit':100}))
            return next((row for row in data['items'] if row['account_id']==owner),None)

        row=report('high')
        self.assertEqual(row['features'],{'video':1,'explanations':1})
        self.assertEqual((row['distinct_features'],row['modal_shown'],row['buy_clicks'],row['dismissed']),(2,2,1,1))
        self.assertIsNotNone(report('offered')['last_offer'])
        self.assertIsNone(report('converted'))
        with connect(write=True) as conn:
            for mode,state in [('sandbox','paid'),('live','pending')]:
                conn.execute('''INSERT INTO liqpay_pro_order(id,account_id,mode,merchant,amount,currency,state,paid_at)
                    VALUES (%s,%s,%s,%s,648,'UAH',%s,clock_timestamp())''',(uuid4(),owner,mode,uuid4().hex,state))
        self.assertIsNone(report('converted'))
        with connect(write=True) as conn:
            conn.execute("UPDATE liqpay_pro_order SET state='paid' WHERE account_id=%s AND mode='live'",(owner,))
        self.assertTrue(report('converted')['after_modal'])
        self.assertTrue(report('converted')['after_offer'])

        self.confirm(admin)
        code=self.issue(admin)['code']
        self.good(self.call(self.owner,'/activate',{'code':code}))
        bypass={**explain,'event_id':str(uuid4())}
        self.assertIsNone(self.good(self.call(self.owner,path,bypass))['offer_id'])
        self.assertEqual(report()['clicks'],2)
        self.assertIsNone(report('high'))
        with connect() as conn:
            stored=conn.execute('SELECT session_id,clicked_at,modal_shown_at FROM pro_interest_event WHERE id=%s',(event,)).fetchone()
            self.assertIsNotNone(stored['session_id'])
            self.assertLessEqual(stored['clicked_at'],stored['modal_shown_at'])

    def test_pro_interest_repeated_feature_and_offer_cooldown(self):
        email=self.register(self.owner)
        second=self.client()
        self.good(self.login(second,email))
        owner=self.info(self.owner)['id']
        self.answer(self.owner,self.practice(self.owner,1004),1004)

        def click(client, show_offer=True):
            return self.good(self.call(client,'/pro-interest/click',{
                'event_id':str(uuid4()),'feature_key':'video','source_screen':'theory_home','personal_offer':show_offer,
            }))['offer_id']

        self.assertIsNone(click(self.owner))
        self.assertIsNone(click(second))
        with ThreadPoolExecutor(max_workers=2) as pool:
            offers=list(filter(None,pool.map(click,[self.owner,second])))
        self.assertEqual(len(offers),1)
        self.good(self.call(self.owner,f'/pro-interest/offer/{offers[0]}/shown'))
        self.assertIsNone(click(second))
        with connect(write=True) as conn:
            conn.execute("UPDATE pro_interest_offer SET shown_at=now()-interval '8 days',created_at=now()-interval '8 days' WHERE account_id=%s",(owner,))
        self.assertIsNone(click(self.owner,show_offer=False))
        self.assertIsNotNone(self.good(self.call(second,'/pro-interest/offer',{'placement':'tests_home'}))['offer_id'])

    def test_registration_requires_current_terms_without_granting_analytics(self):
        email=f'test-{uuid4().hex}@test.invalid'
        draft={'channel':'email','purpose':'register','destination':email}
        version=self.good(self.owner.get('/api/account/methods'))['registration_terms']['version']
        for invalid in ({},{'terms_version':'outdated'}):
            self.assertEqual(self.call(self.owner,'/challenge',{**draft,**invalid}).status_code,422)
        self.assertNotIn(('email',email),self.sent)
        challenge=self.good(self.call(self.owner,'/challenge',{**draft,'terms_version':version}))['id']
        body={'id':challenge,'code':self.sent['email',email],'password':self.password,
              'first_name':'Олена','last_name':'Коваль'}
        self.assertEqual(self.call(self.owner,'/challenge/verify',body).status_code,422)
        self.assertFalse(self.info(self.owner)['authenticated'])
        self.good(self.call(self.owner,'/challenge/verify',{**body,'terms_version':version}))
        owner=self.info(self.owner)['id']
        with connect() as db:
            pending=db.execute('SELECT registration_terms_at FROM account_challenge WHERE id=%s',(challenge,)).fetchone()
            stored=db.execute('SELECT terms_version,accepted_at FROM account_terms_acceptance WHERE account_id=%s',(owner,)).fetchone()
            self.assertEqual(stored,{'terms_version':version,'accepted_at':pending['registration_terms_at']})
            self.assertFalse(db.execute('SELECT 1 FROM analytics_consent_event WHERE account_id=%s',(owner,)).fetchone())

    def test_forum_authorship_review_publication_and_audit(self):
        self.assertEqual(self.owner.get('/api/account/forum').status_code,401)
        self.register(self.owner)
        reader=self.client()
        self.register(reader)
        admin=self.admin()
        self.assertEqual(reader.get('/api/account/admin/forum').status_code,403)
        self.assertFalse(self.info(self.owner)['school_access'])
        base='/api/account/forum'
        faq=self.good(reader.get(base))['items']
        self.assertEqual(len([row for row in faq if row['id'].startswith('67351000-')]),3)
        matching=self.good(reader.get(base,params={'q':'ПРАКТИЧНОГО'}))['items']
        self.assertTrue(any(row['title']=='Що робити в день практичного іспиту?' for row in matching))
        self.assertEqual(self.good(reader.get(base+'/'+faq[0]['id']))['kind'],'faq')
        payload={'title':'Чи можна змінити категорію іспиту?','question':'Підкажіть, як обрати іншу категорію перед записом.','consent':True}
        self.assertEqual(self.call(self.owner,'/forum',{**payload,'consent':False}).status_code,422)
        self.assertEqual(self.call(self.owner,'/forum',{**payload,'question':'Напишіть мені на someone@example.test.'}).status_code,422)
        created=self.call(self.owner,'/forum',payload)
        self.assertEqual(created.status_code,201,created.text)
        identity=created.json()['id']
        queue='/api/account/admin/forum'
        matches=self.good(admin.get(queue,params={'kind':'question','status':'new','q':'ЗМІНИТИ КАТЕГОРІЮ'}))['items']
        self.assertIn(identity,[row['id'] for row in matches])
        self.assertNotIn(identity,[row['id'] for row in self.good(admin.get(queue,
            params={'kind':'question','status':'published','q':'ЗМІНИТИ КАТЕГОРІЮ'}))['items']])
        self.assertEqual(self.call(self.owner,'/forum',{**payload,'title':'Така сама заявка'}).status_code,409)
        self.assertEqual(reader.get(base+'/'+identity).status_code,404)
        self.assertEqual(reader.get(base,params={'view':'mine'}).json()['items'],[])
        self.assertEqual(self.owner.get(base,params={'view':'mine'}).json()['items'][0]['status'],'new')
        route='/admin/forum/questions/'+identity
        draft={'revision':1,'status':'answered','answer':'Оберіть іншу категорію в параметрах запису.'}
        self.assertEqual(self.call(reader,route,draft,'PATCH').status_code,403)
        self.good(self.call(admin,route,draft,'PATCH'))
        self.assertEqual(self.good(self.owner.get(base+'/'+identity))['answer'],draft['answer'])
        self.assertEqual(reader.get(base+'/'+identity).status_code,404)
        update={**draft,'revision':2,'status':'published','pinned':True}
        self.assertEqual(self.call(admin,route,update,'PATCH').status_code,422)
        self.assertEqual(self.call(admin,route,{**update,'privacy_reviewed':True,'answer':'Зателефонуйте 050 123 45 67.'},'PATCH').status_code,422)
        self.good(self.call(admin,route,{**update,'privacy_reviewed':True},'PATCH'))
        public=self.good(reader.get(base+'/'+identity))
        self.assertEqual(public['status'],'published')
        self.assertNotIn('author_id',public)
        self.assertNotIn('updated_by',public)
        self.assertNotIn('rejection_reason',public)
        self.assertEqual(self.call(admin,route,{**draft,'status':'hidden'},'PATCH').status_code,409)
        self.good(self.call(admin,route,{**draft,'revision':3,'status':'hidden'},'PATCH'))
        self.assertEqual(reader.get(base+'/'+identity).status_code,404)
        self.assertEqual(self.call(admin,route,{**draft,'revision':4,'status':'rejected'},'PATCH').status_code,422)
        self.good(self.call(admin,route,{**draft,'revision':4,'status':'rejected','rejection_reason':'Потрібне уточнення'},'PATCH'))
        self.assertEqual(self.good(self.owner.get(base+'/'+identity))['rejection_reason'],'Потрібне уточнення')
        self.assertEqual(self.call(self.owner,'/forum',{**payload,'question':'Реклама на https://example.test.'}).status_code,422)
        self.assertEqual(self.call(self.owner,'/forum',{**payload,'question':'Телефонуйте 050 123 45 67.'}).status_code,422)
        self.assertEqual(self.call(self.owner,'/forum',{**payload,'title':'Додаткове запитання'},'POST').status_code,429)
        with connect() as conn:
            rows=conn.execute('SELECT action,actor_id FROM account_audit WHERE object_id=%s ORDER BY id',(identity,)).fetchall()
        self.assertEqual([row['action'] for row in rows],['forum_question_answered','forum_question_published','forum_question_hidden','forum_question_rejected'])
        self.assertEqual({str(row['actor_id']) for row in rows},{self.info(admin)['id']})

    def test_forum_faq_draft_reorder_publish_and_hide(self):
        admin=self.admin()
        self.register(self.owner)
        payload={'title':'Окреме тестове запитання автошколи','answer':'Перевірена тестова відповідь.',
                 'status':'draft','sources':[{'label':'ГСЦ МВС','url':'https://hsc.gov.ua/e-zapis/'}],'pinned':True,'sort_order':0}
        path='/admin/forum/faq'
        self.assertEqual(self.call(self.owner,path,payload).status_code,403)
        self.assertEqual(self.call(admin,path,{**payload,'video_url':'javascript:alert(1)'}).status_code,422)
        response=self.call(admin,path,payload)
        self.assertEqual(response.status_code,201,response.text)
        identity=response.json()['id']
        detail='/api/account/forum/'+identity
        self.assertEqual(self.owner.get(detail).status_code,404)
        self.good(self.call(admin,path+'/'+identity,{**payload,'revision':1,'status':'published'},'PATCH'))
        self.assertEqual(self.good(self.owner.get(detail))['sources'],payload['sources'])
        self.assertEqual(self.good(self.owner.get('/api/account/forum'))['items'][0]['id'],identity)
        self.good(self.call(admin,path+'/'+identity,{**payload,'revision':2,'sort_order':999,'status':'published'},'PATCH'))
        self.assertNotEqual(self.good(self.owner.get('/api/account/forum'))['items'][0]['id'],identity)
        self.good(self.call(admin,path+'/'+identity,{**payload,'revision':3},'PATCH'))
        self.assertEqual(self.owner.get(detail).status_code,404)

    def test_admin_grant_links_the_same_code_and_keeps_purchase_and_history(self):
        email=self.register(self.owner)
        identity=self.info(self.owner)['id']
        admin=self.admin()
        older=self.issue(admin)
        issued=self.issue(admin,full_name='Покупець, окремий від учня')
        number=issued['number']
        path=f'/admin/users/{identity}'
        free=self.good(admin.get(f'/api/account{path}/available-codes',params={'q':issued['code']}))['items']
        selected=next(row for row in free if row['number']==number)
        payload={'code_id':selected['id'],'confirmed':True}
        self.assertEqual(self.call(self.owner,path+'/grant-pro',payload).status_code,403)
        self.assertEqual(self.call(admin,path+'/grant-pro',payload).status_code,403)
        self.confirm(admin)
        self.assertEqual(self.call(admin,path+'/grant-pro',{**payload,'confirmed':False}).status_code,422)
        available=self.good(admin.get('/api/account/admin/accesses',params={'numbers':number}))['items'][0]
        self.assertIsNone(available['linked_account_id'])
        self.assertIsNone(available['user_email'])
        self.assertIsNone(available['code_activated_at'])
        saved=self.good(self.call(admin,path+'/grant-pro',payload))
        self.assertEqual(saved['access'],'pro')
        self.assertEqual(saved['id'],identity)
        self.assertEqual(saved['pro_activation']['code'],issued['code'])
        self.assertEqual(saved['pro_activation']['method'],'admin')
        self.assertEqual(saved['pro_activation']['student_number'],number)
        learner=self.info(self.owner)
        self.assertTrue(learner['school_access'])
        self.assertEqual(learner['id'],identity)
        linked=self.good(admin.get('/api/account/admin/accesses',params={'numbers':number}))['items'][0]
        self.assertEqual(linked['linked_account_id'],identity)
        self.assertEqual(linked['user_email'],email)
        self.assertEqual(linked['user_full_name'],saved['full_name'])
        self.assertEqual(linked['code_activated_at'],saved['pro_activation']['activated_at'])
        self.assertEqual(linked['full_name'],'Покупець, окремий від учня')
        listing=self.good(admin.get('/api/account/admin/users',params={'q':email}))['items']
        self.assertEqual(listing[0]['pro_activation'],saved['pro_activation'])
        self.assertEqual(self.call(admin,path+'/grant-pro',payload).status_code,409)
        other=self.client()
        self.register(other)
        other_id=self.info(other)['id']
        self.assertEqual(self.call(admin,f'/admin/users/{other_id}/grant-pro',payload).status_code,409)
        self.assertEqual(self.call(other,'/activate',{'code':issued['code']}).status_code,422)
        self.assertFalse(self.info(other)['school_access'])
        with connect() as conn:
            events=conn.execute("""SELECT actor_id,target_id,details FROM account_audit
                WHERE action='code_redeemed' AND object_id=%s""",(selected['id'],)).fetchall()
        self.assertEqual(len(events),1)
        self.assertEqual(str(events[0]['actor_id']),self.info(admin)['id'])
        self.assertEqual(str(events[0]['target_id']),identity)
        self.assertEqual(events[0]['details']['activation_method'],'admin')
        self_issued=self.issue(admin)
        self.good(self.call(other,'/activate',{'code':self_issued['code']}))
        self_detail=self.good(admin.get('/api/account/admin/users/'+other_id))
        self.assertEqual(self_detail['pro_activation']['method'],'self')
        self.assertEqual(self_detail['pro_activation']['code'],self_issued['code'])
        self.good(self.call(admin,f'/admin/students/{number}/revoke'))
        revoked=self.good(admin.get('/api/account/admin/accesses',params={'numbers':number}))['items'][0]
        self.assertEqual((revoked['status'],revoked['code'],revoked['linked_account_id']),
                         ('revoked',issued['code'],identity))
        free=self.good(admin.get(f'/api/account{path}/available-codes',params={'q':older['code']}))['items']
        older_id=next(row['id'] for row in free if row['number']==older['number'])
        restored=self.good(self.call(admin,path+'/grant-pro',{'code_id':older_id,'confirmed':True}))
        self.assertEqual([event['code'] for event in restored['activation_history']],[older['code'],issued['code']])
        current=self.good(admin.get('/api/account/admin/accesses',params={'numbers':number}))['items'][0]
        self.assertEqual(current['code'],older['code'])
        self.assertEqual(current['linked_account_id'],identity)
        self.assertEqual(current['full_name'],'Покупець, окремий від учня')

    def test_admin_and_learner_can_redeem_a_code_only_once_concurrently(self):
        admin=self.admin()
        self.confirm(admin)
        self.register(self.owner)
        learner=self.client()
        self.register(learner)
        identity=self.info(self.owner)['id']
        issued=self.issue(admin)
        path=f'/admin/users/{identity}'
        free=self.good(admin.get(f'/api/account{path}/available-codes',params={'q':issued['code']}))['items']
        code_id=next(row['id'] for row in free if row['number']==issued['number'])
        gate=Barrier(2)
        def submit(client, route, payload):
            headers=self.csrf(client)
            gate.wait(timeout=10)
            return client.post('/api/account'+route,json=payload,headers=headers).status_code
        with ThreadPoolExecutor(max_workers=2) as executor:
            grant=executor.submit(submit,admin,path+'/grant-pro',{'code_id':code_id,'confirmed':True})
            activate=executor.submit(submit,learner,'/activate',{'code':issued['code']})
            result=(grant.result(timeout=15),activate.result(timeout=15))
        self.assertIn(result,((200,422),(409,200)))
        self.assertNotEqual(self.info(self.owner)['school_access'],self.info(learner)['school_access'])

    def test_parallel_registration_assigns_distinct_permanent_user_numbers(self):
        admin=self.admin()
        learners=[self.client(),self.client()]
        barrier=Barrier(2)

        def register(client):
            email=f'test-{uuid4().hex}@test.invalid'
            challenge=self.start_otp(client,email)
            barrier.wait(timeout=10)
            self.good(self.verify(client,challenge,self.sent['email',email],self.password))
            return self.info(client)['id']

        with ThreadPoolExecutor(max_workers=2) as executor:
            ids=list(executor.map(register,learners,timeout=20))
        details=[self.good(admin.get(f'/api/account/admin/users/{identity}')) for identity in ids]
        numbers=[row['user_number'] for row in details]
        self.assertEqual(len(set(numbers)),2)
        self.assertTrue(all(number>0 for number in numbers))
        for identity,number in zip(ids,numbers):
            page=self.good(admin.get('/api/account/admin/users',params={'q':f'{number:04d}'}))
            matched=[item for item in page['items'] if item['user_number']==number]
            self.assertEqual([item['id'] for item in matched],[identity])
            self.assertIsNone(matched[0]['pro_activation'])
        owner=learners[0]
        prepared=self.good(self.call(owner,'/deletion/prepare'))
        self.confirm(owner)
        self.good(self.call(owner,'/deletion/confirm',{**prepared,'phrase':'ВИДАЛИТИ'}))
        deleted=self.good(admin.get(f'/api/account/admin/users/{ids[0]}'))
        self.assertEqual((deleted['status'],deleted['user_number']),('deleted',numbers[0]))
        self.register(self.owner)
        next_id=self.info(self.owner)['id']
        current=self.good(admin.get(f'/api/account/admin/users/{next_id}'))
        self.assertGreater(current['user_number'],max(numbers))

    def test_school_code_registration_redeems_only_after_email_and_allows_basic_after_race(self):
        admin=self.admin()
        issued=self.issue(admin,full_name='Покупець для тесту реєстрації')
        school_code=issued['code']
        challenger=self.client()
        email=f'test-{uuid4().hex}@test.invalid'
        second_email=f'test-{uuid4().hex}@test.invalid'
        payload={'purpose':'register','channel':'email','destination':email,'school_code':school_code,
                 'terms_version':self.config.terms_version}
        bad=self.call(self.owner,'/challenge',{**payload,'school_code':'ABC12345'})
        self.assertEqual(bad.status_code,422)
        self.assertNotIn(('email',email),self.sent)
        first=self.good(self.call(self.owner,'/challenge',payload))['id']
        second=self.good(self.call(challenger,'/challenge',{**payload,'destination':second_email}))['id']
        otp=self.sent['email',email]
        wrong_otp='00000001' if otp=='00000000' else '00000000'
        self.assertEqual(self.verify(self.owner,first,wrong_otp,self.password).status_code,401)
        with connect() as conn:
            row=conn.execute('SELECT redeemed_by FROM school_activation_code WHERE student_number=%s',
                             (issued['number'],)).fetchone()
            self.assertIsNone(row['redeemed_by'])
        self.assertFalse(self.info(self.owner)['authenticated'])
        answer={'id':first,'code':otp,'password':self.password,'first_name':'Марія','last_name':'Коваль',
                'middle_name':'Олегівна','terms_version':self.config.terms_version}
        self.good(self.call(self.owner,'/challenge/verify',answer))
        account=self.info(self.owner)
        self.assertTrue(account['school_access'])
        self.assertEqual(account['middle_name'],'Олегівна')
        self.assertEqual(account['leaderboard_mode'],'nickname')
        retry={**answer,'id':second,'code':self.sent['email',second_email],'middle_name':''}
        conflict=self.call(challenger,'/challenge/verify',retry)
        self.assertEqual(conflict.status_code,409)
        self.assertEqual(conflict.json()['detail']['code'],'school_code_unavailable')
        self.assertFalse(self.info(challenger)['authenticated'])
        self.good(self.call(challenger,'/challenge/verify',{**retry,'register_without_school_code':True}))
        self.assertFalse(self.info(challenger)['school_access'])
        self.assertEqual(self.info(challenger)['middle_name'],'')
        rejected=self.call(self.client(),'/challenge',{**payload,'destination':f'test-{uuid4().hex}@test.invalid'})
        self.assertEqual(rejected.status_code,422)
        with connect() as conn:
            rows=conn.execute("""SELECT target_id,actor_email,created_at FROM account_audit
                WHERE action='code_redeemed' AND student_number=%s""",(issued['number'],)).fetchall()
            self.assertEqual(len(rows),1)
            self.assertEqual(str(rows[0]['target_id']),account['id'])
            self.assertEqual(rows[0]['actor_email'],email)
            self.assertIsNotNone(rows[0]['created_at'])

    def login(self, client, email, password=None):
        return self.call(client,'/login',{'login':email,'password':password or self.password})

    def test_password_lock_survives_restart_slides_and_resets_on_success(self):
        email=self.register(self.owner)
        owner=self.info(self.owner)['id']
        client=self.client()
        now=datetime.now(timezone.utc)
        rejected={'detail':password_login_limit.REJECTED_MESSAGE}
        blocked={'detail':password_login_limit.LOCK_MESSAGE}

        def expect(count,status,payload):
            for _ in range(count):
                response=self.login(client,email,'Synthetic wrong password 9')
                self.assertEqual((response.status_code,response.json()),(status,payload))

        def deadline():
            with connect() as conn:
                return conn.execute('SELECT login_retry_at FROM learner_account WHERE id=%s',(owner,)).fetchone()['login_retry_at']

        with patch.object(password_login_limit,'login_now',side_effect=lambda:now):
            expect(4,401,rejected)
            self.assertIsNone(deadline())
            expect(1,429,blocked)
            self.assertEqual(deadline(),now+timedelta(minutes=20))
            now+=timedelta(minutes=10)
            with patch('backend.app.account_routes.check_password') as check:
                result=self.login(client,email)
                self.assertEqual((result.status_code,result.json()),(429,blocked))
                check.assert_not_called()
            self.assertEqual(deadline(),now+timedelta(minutes=20))
            now+=timedelta(minutes=15)
            with TestClient(create_app(self.config),client=(str(uuid4()),50000)) as restarted:
                self.assertEqual(self.login(restarted,email).status_code,429)
            self.assertEqual(deadline(),now+timedelta(minutes=20))
            now+=timedelta(minutes=20)
            expect(2,401,rejected)
            expect(1,429,blocked)
            self.assertEqual(deadline(),now+timedelta(minutes=20))
            now+=timedelta(minutes=20)
            expect(2,401,rejected)
            self.good(self.login(client,email))
            self.assertIsNone(deadline())
            self.good(self.call(client,'/logout'))
            expect(4,401,rejected)
            expect(1,429,blocked)

    def test_parallel_password_failures_share_account_lock_and_admin_can_clear_it(self):
        email=self.register(self.owner)
        owner=self.info(self.owner)['id']
        # A verified phone is a second credential for the same account row.
        phone='+38050'+str(1000000+uuid4().int%9000000)
        self.confirm(self.owner)
        challenge=self.good(self.call(self.owner,'/challenge',{'channel':'phone','purpose':'link','destination':phone}))['id']
        self.good(self.verify(self.owner,challenge,self.sent['phone',phone]))
        client=self.client()
        for _ in range(2):
            self.assertEqual(self.login(client,email,'Wrong password 9').status_code,401)
        barrier=Barrier(4)
        def attempt(login):
            isolated=self.client()
            headers=self.csrf(isolated)
            barrier.wait(timeout=15)
            return isolated.post('/api/account/login',json={'login':login,'password':'Wrong password 9'},headers=headers).status_code
        with ThreadPoolExecutor(max_workers=4) as workers:
            statuses=sorted(workers.map(attempt,[email,phone,email,phone]))
        self.assertEqual(statuses,[401,401,429,429])
        with patch('backend.app.account_routes.check_password') as check:
            self.assertEqual(self.login(client,phone).status_code,429)
            check.assert_not_called()
        operation={'action':'unlock_password','reason':'Isolated lock test'}
        route=f'/admin/users/{owner}/status'
        self.assertEqual(self.call(self.owner,route,operation).status_code,403)
        admin=self.admin()
        self.confirm(admin)
        self.assertTrue(self.good(admin.get('/api/account/admin/users/'+owner))['login_locked'])
        self.assertFalse(self.good(self.call(admin,route,operation))['login_locked'])
        self.good(self.login(client,phone))
        with connect() as conn:
            self.assertIsNotNone(conn.execute('''SELECT 1 FROM account_audit WHERE target_id=%s
                AND action='account_unlock_password' ''',(owner,)).fetchone())

    def test_unknown_password_attempts_have_same_feedback_and_use_ip_budget(self):
        email=self.register(self.owner)
        unknown=f'{uuid4().hex}@test.invalid'
        client=self.client()
        now=datetime(2026,11,25,12,tzinfo=timezone.utc)
        with (patch.object(password_login_limit,'login_now',return_value=now),
              patch('backend.app.account_routes.check_password',return_value=False) as check):
            for index in range(40):
                address=unknown if index<5 else f'{uuid4().hex}@test.invalid'
                headers={**self.csrf(client),'X-Forwarded-For':f'203.0.113.{index+1}'}
                response=client.post('/api/account/login',json={'login':address,'password':'Wrong password 9'},headers=headers)
                self.assertEqual(response.status_code,429 if index==4 else 401)
            result=self.login(client,email)
            self.assertEqual((result.status_code,result.json()),(429,{'detail':password_login_limit.LOCK_MESSAGE}))
            self.assertEqual(check.call_count,40)
        self.good(self.login(self.client(),email))

    def info(self, client):
        return self.good(client.get('/api/account'))

    def admin(self):
        client = self.client()
        email = self.register(client)
        identity = self.info(client)['id']
        with connect(write=True) as conn:
            self.assertTrue(update_role(conn,identity,'admin'))
        self.good(self.login(client,email))
        return client

    def confirm(self, client):
        self.good(self.call(client,'/confirm/password',{'password':self.password}))

    def issue(self, admin, **fields):
        return self.good(self.call(admin,'/admin/codes',fields))['items'][0]

    def preview_devices(self, admin, action, selection, device=None):
        operation={'action':action,'selection':selection,'device_id':device}
        data=self.good(self.call(admin,'/admin/device-actions/preview',operation))
        return data,{**operation,'token':data['token'],'phrase':data['phrase'],'reason':'Isolated account check'}

    def device_operation(self, admin, action, selection, device=None):
        _,operation=self.preview_devices(admin,action,selection,device)
        self.confirm(admin)
        return self.good(self.call(admin,'/admin/device-actions/execute',operation))

    def test_email_otp_is_session_bound_limited_and_single_use(self):
        email = f'test-{uuid4().hex}@test.invalid'
        other = self.client()
        identity = self.start_otp(self.owner,email)
        code = self.sent['email',email]
        self.assertEqual(self.verify(other,identity,code,self.password).status_code,401)

        bad_code = f'{(int(code)+1)%100000000:08d}'
        for _ in range(5):
            self.assertEqual(self.verify(self.owner,identity,bad_code,self.password).status_code,401)
        self.assertEqual(self.verify(self.owner,identity,code,self.password).status_code,401)
        identity = self.start_otp(other,email)
        code = self.sent['email',email]
        self.assertEqual(self.verify(other,identity,code,self.password).status_code,200)
        self.assertEqual(self.verify(other,identity,code,self.password).status_code,401)
        self.assertNotEqual(self.info(other)['id'],None)
        with connect() as conn:
            self.assertNotEqual(conn.execute('SELECT proof FROM account_challenge WHERE id=%s',(identity,)).fetchone()['proof'],code)

    def test_new_password_policy_and_retry_with_the_same_confirmation_code(self):
        email = f'{uuid4().hex}@test.invalid'
        identity = self.start_otp(self.owner,email)
        code = self.sent['email',email]
        for invalid in ('Short1','Length without a digit'):
            self.assertEqual(self.verify(self.owner,identity,code,invalid).status_code,422)
            self.assertFalse(self.info(self.owner)['authenticated'])
        self.password = '🔒'*7+'1'
        self.good(self.verify(self.owner,identity,code,self.password))
        second,third=self.client(),self.client()
        for client in (second,third):
            self.good(self.login(client,email))
        self.confirm(self.owner)
        self.assertEqual(self.call(self.owner,'/password',{'password':'Length without a digit'}).status_code,422)
        self.good(self.call(self.owner,'/password',{'password':'Replacement password 2'}))
        self.assertEqual(second.get('/api/me/preferences').status_code,401)
        self.assertEqual(self.login(self.client(),email,'Replacement password 2').status_code,409)
        self.good(self.login(second,email,'Replacement password 2'))

    def test_concurrent_login_limit_third_device_notice_and_revocation(self):
        email = self.register(self.owner)
        identity = self.info(self.owner)['id']
        barrier = Barrier(4)
        def enter(_):
            client = self.client()
            self.csrf(client)
            barrier.wait(timeout=15)
            return self.login(client,email).status_code,client
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(enter,range(4)))
        self.assertEqual(sorted(status for status,_ in results),[200,200,409,409])
        admin = self.admin()
        device_list='/api/account/admin/students/account/'+identity
        def devices(): return self.good(admin.get(device_list))['devices']
        self.assertEqual(len(devices()),3)
        self.assertEqual(self.owner.get('/api/account/devices').status_code,404)
        self.assertEqual(self.owner.get(device_list).status_code,403)
        def events():
            with connect() as conn:
                return conn.execute('''SELECT e.* FROM account_admin_event e JOIN account_device d
                    ON d.id=e.device_id WHERE d.account_id=%s ORDER BY e.id''',(identity,)).fetchall()
        self.assertEqual(len(events()),1)
        self.assertEqual(self.owner.get('/api/account/admin/three-devices').status_code,403)
        rows=self.good(admin.get('/api/account/admin/three-devices',params={'q':email}))['items']
        self.assertEqual([(x['account_id'],x['device_count']) for x in rows],[(identity,3)])
        self.assertIsNotNone(rows[0]['connected_at'])
        third = str(events()[0]['device_id'])
        with connect(write=True) as conn:
            conn.execute("UPDATE account_admin_event SET retry_after=now()-interval '100 years' WHERE device_id=%s",(third,))
        with patch('backend.app.account_maintenance.send_email') as smtp:
            self.assertTrue(send_pending_notice(self.app.state.learning.pool,
                self.config.model_copy(update={'admin_alert_email':'operator@test.invalid'})))
            smtp.assert_called_once()
            self.assertIn(identity,smtp.call_args.args[3])
        self.assertIsNotNone(events()[0]['notified_at'])
        with connect() as conn:
            third_key=conn.execute('SELECT device_sha256 FROM account_device WHERE id=%s',(third,)).fetchone()['device_sha256']
        client = next(client for status,client in results if status==200 and digest(client.cookies['pdr_device'])==third_key)
        selection={'kind':'students','value':identity}
        operation={'action':'unbind_devices','selection':selection,'device_id':third}
        self.confirm(self.owner)
        self.assertEqual(self.call(self.owner,'/devices/'+third,method='DELETE').status_code,404)
        self.assertEqual(self.call(self.owner,'/admin/device-actions/preview',operation).status_code,403)
        self.assertEqual(self.call(admin,'/admin/accounts/'+identity+'/devices/'+third,method='DELETE').status_code,404)
        replacement = next(c for status,c in results if status==409)
        self.good(self.call(client,'/logout'))
        self.assertFalse(self.info(client)['authenticated'])
        self.assertEqual(self.login(replacement,email).status_code,409)
        self.good(self.login(client,email))
        self.assertEqual(len(events()),1)
        self.device_operation(admin,'end_sessions',selection)
        self.assertEqual(len(devices()),3)
        self.assertFalse(any(d['signed_in'] for d in devices()))
        self.assertEqual(self.login(replacement,email).status_code,409)
        self.device_operation(admin,'unbind_devices',selection,third)
        self.assertEqual(len(devices()),2)
        self.good(self.login(replacement,email))
        self.assertEqual(len(events()),2)
        self.assertEqual(len(devices()),3)

    def test_admin_user_sessions_keep_trusted_slots_and_audit_exact_targets(self):
        email=self.register(self.owner)
        identity=self.info(self.owner)['id']
        admin=self.admin()
        admin_id=self.info(admin)['id']
        path=f'/admin/users/{identity}/devices'
        end=path+'/end-sessions'
        overview=lambda:self.good(admin.get('/api/account'+path))
        active=lambda:[session['id'] for device in overview()['devices'] for session in device['sessions']]
        self.assertEqual(overview()['device_count'],1)
        original,=active()
        self.assertEqual(self.owner.get('/api/account'+path).status_code,403)
        self.assertEqual(self.call(self.owner,end,{'session_ids':[original]}).status_code,403)
        self.assertEqual(admin.post('/api/account'+end,json={'session_ids':[original]}).status_code,403)

        second=self.client()
        self.good(self.login(second,email))
        self.assertEqual(sorted(len(d['sessions']) for d in overview()['devices']),[1,1])
        another=self.client()
        another.cookies.set('pdr_device',self.owner.cookies['pdr_device'],path='/api')
        self.good(self.login(another,email))
        rows=overview()['devices']
        self.assertEqual([len(d['sessions']) for d in rows],[2,1])
        self.assertNotIn('session_sha256',str(rows))
        self.assertNotIn(self.owner.cookies['pdr_account'],str(rows))
        extra=next(session['id'] for session in rows[0]['sessions'] if session['id']!=original)
        self.good(self.call(another,'/refresh'))
        self.assertIn(extra,active())
        self.assertEqual(self.call(admin,end,{'session_ids':[original],'all_sessions':True}).status_code,409)
        saved=self.good(self.call(admin,end,{'session_ids':[original]}))
        self.assertEqual((saved['device_count'],saved['ended_count']),(2,1))
        self.assertFalse(self.info(self.owner)['authenticated'])
        self.assertTrue(self.info(another)['authenticated'])
        self.assertEqual(self.call(admin,end,{'session_ids':[original]}).status_code,409)
        self.good(self.login(self.owner,email))
        selected=[extra,rows[1]['sessions'][0]['id']]
        self.assertEqual(self.good(self.call(admin,end,{'session_ids':selected}))['ended_count'],2)
        self.assertTrue(self.info(self.owner)['authenticated'])
        self.assertFalse(self.info(second)['authenticated'])
        self.assertFalse(self.info(another)['authenticated'])

        third=self.client()
        self.good(self.login(third,email))
        fourth=self.client()
        all_ids=active()
        self.assertEqual(self.good(self.call(admin,end,{'session_ids':all_ids,'all_sessions':True}))['device_count'],3)
        self.assertFalse(active())
        self.assertEqual(self.login(fourth,email).status_code,409)
        self.good(self.login(self.owner,email))
        self.good(self.login(another,email))
        live_device=overview()['devices'][0]
        self.assertEqual(len(live_device['sessions']),2)
        self.device_operation(admin,'unbind_devices',{'kind':'students','value':identity},live_device['id'])
        self.assertFalse(self.info(self.owner)['authenticated'])
        self.assertFalse(self.info(another)['authenticated'])
        count=overview()['device_count']
        self.assertEqual(count,2)
        self.assertEqual(self.good(admin.get('/api/account/admin/users/'+identity))['device_count'],count)
        self.assertEqual(self.good(admin.get('/api/account/admin/students/account/'+identity))['device_count'],count)
        self.good(self.login(fourth,email))

        own_path=f'/admin/users/{admin_id}/devices'
        current=self.good(admin.get('/api/account'+own_path))['devices'][0]['sessions'][0]
        self.assertTrue(current['current'])
        self.assertEqual(self.call(admin,own_path+'/end-sessions',{'session_ids':[current['id']]}).status_code,403)
        self.assertEqual(self.call(admin,end,{'session_ids':[current['id']]}).status_code,403)
        self.assertTrue(self.info(admin)['authenticated'])
        with connect() as conn:
            audit=conn.execute("""SELECT action,details,actor_id FROM account_audit
                WHERE target_id=%s AND action IN ('admin_end_sessions','admin_unbind_devices') ORDER BY id""",(identity,)).fetchall()
        self.assertEqual([set(row['details']['session_ids']) for row in audit],[
            {original},set(selected),set(all_ids),{session['id'] for session in live_device['sessions']},
        ])
        self.assertEqual({str(row['actor_id']) for row in audit},{admin_id})

    def test_code_race_paywall_exam_and_access_reversal(self):
        self.register(self.owner)
        other = self.client()
        self.register(other)
        admin = self.admin()
        self.assertEqual(self.call(admin,'/admin/codes',{}).status_code,200)
        self.confirm(admin)
        code = self.issue(admin)
        self.assertRegex(code['code'],r'^\d{8}$')
        for client in (self.owner,other):
            self.assertEqual(client.get('/api/theory/videos').status_code,403)
            self.assertEqual(client.get('/api/theory/videos/10?start=3904').status_code,403)
            section = self.good(client.get('/api/theory/sections/1'))['section']
            self.assertEqual(section['videos'],[])
            self.assertTrue(section['blocks'])
            self.assertEqual(client.get('/api/account/review?categories=B').status_code,403)
            self.assertEqual(client.get('/api/difficult-questions').status_code,200)
            self.assertEqual(client.get('/api/editorial-questions').status_code,200)
        self.assertEqual(self.owner.post('/api/account/activate',json={'code':code['code']}).status_code,403)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda c: self.call(c,'/activate',{'code':code['code']}),[self.owner,other]))
        self.assertEqual(sorted(r.status_code for r in results),[200,422])
        paid, free = (self.owner,other) if results[0].status_code==200 else (other,self.owner)
        paid_id = self.info(paid)['id']
        listed = self.good(admin.get('/api/account/admin/codes?status=activated'))['items']
        self.assertTrue(any(c['number']==code['number'] and c['email']==self.info(paid)['login'] for c in listed))
        self.assertNotIn(code['code'],str(listed))
        self.assertIsNone(self.info(paid)['school_until'])
        self.assertEqual(len(self.good(paid.get('/api/theory/videos'))),13)
        run = self.practice(paid,1004)
        path = f"/api/runs/{run['id']}/questions/1004/explanation"
        self.assertEqual(paid.get(path).status_code,403)
        note_run=self.practice(paid, self.question_id('4:14'))
        note_id=note_run['questions'][0]['id']
        self.answer(paid,note_run,note_id)
        note_path=f"/api/runs/{note_run['id']}/questions/{note_id}/explanation"
        self.assertTrue(self.good(paid.get(note_path))['author_note']['text'])
        self.answer(paid,run,1004)
        self.assertEqual(self.good(paid.get(path))['videos'][0]['start_seconds'],3904)
        self.assertEqual(paid.get('/api/account/review?categories=B').status_code,403)
        self.assertEqual(self.good(admin.get('/api/account/review?categories=B'))['blocks'],[])
        self.assertTrue(self.good(admin.get('/api/account/review/demo?categories=B'))['blocks'])
        free_run = self.practice(free,1004)
        self.answer(free,free_run,1004)
        self.assertEqual(free.get(f"/api/runs/{free_run['id']}/questions/1004/explanation").status_code,403)
        exam = self.good(paid.post('/api/exams',headers=self.csrf(paid),
                         json={'request_id':str(uuid4()),'category':'B'}))
        self.assertEqual(paid.get(path).status_code,403)
        self.assertEqual(paid.get(note_path).status_code,403)
        self.assertEqual(paid.get('/api/account/review?categories=B').status_code,403)
        self.assertEqual(paid.post('/api/exams/'+exam['id']+'/finish',headers=self.csrf(paid)).status_code,200)
        with connect() as conn:
            stored=conn.execute('SELECT digest FROM school_activation_code WHERE student_number=%s',(code['number'],)).fetchone()['digest']
            self.assertEqual(len(stored),64)
            self.assertNotEqual(stored,digest(code['code']))
        self.good(self.call(admin,f"/admin/students/{code['number']}/revoke"))
        self.assertEqual(paid.get(path).status_code,403)
        replacement=self.issue(admin)
        self.good(self.call(paid,'/activate',{'code':replacement['code']}))
        self.assertEqual(self.good(admin.get('/api/account/admin/students/account/'+paid_id))['number'],code['number'])
        self.assertEqual(paid.get(path).status_code,200)

    @staticmethod
    def question_id(key):
        with connect() as conn:
            return conn.execute('SELECT id FROM practice_question WHERE source_key=%s',(key,)).fetchone()['id']

    def test_manual_code_revocation_expiration_and_attempt_limit(self):
        self.register(self.owner)
        admin=self.admin()
        self.confirm(admin)
        status=lambda code: self.call(self.owner,'/activate',{'code':code}).status_code
        manual=f'0{uuid4().int%10000000:07d}'
        issued=self.issue(admin,code=manual)
        self.assertEqual(issued['code'],manual)
        self.assertEqual(self.call(admin,'/admin/codes',{'code':manual}).status_code,409)
        revoked=self.issue(admin)
        rows=self.good(admin.get('/api/account/admin/codes?status=available'))['items']
        code_id=next(c['id'] for c in rows if c['number']==revoked['number'])
        self.good(self.call(admin,'/admin/codes/'+code_id,method='DELETE'))
        self.assertEqual(status(revoked['code']),422)
        expired=self.issue(admin)
        with connect(write=True) as conn:
            conn.execute('UPDATE school_activation_code SET legacy_expired=true WHERE student_number=%s',(expired['number'],))
        for _ in range(4):
            self.assertEqual(status(expired['code']),422)
        self.assertEqual(status(manual),429)
        other=self.client()
        self.register(other)
        access=self.good(self.call(other,'/activate',{'code':manual}))
        self.assertTrue(access['school_access'])
        self.assertIsNone(access['school_until'])
        another=self.issue(admin)
        self.assertEqual(self.call(other,'/activate',{'code':another['code']}).status_code,409)
        self.assertTrue(any(entry['number']==another['number']
            for entry in self.good(admin.get('/api/account/admin/codes?status=available'))['items']))

    def test_encrypted_inventory_reveal_assign_and_activate(self):
        admin=self.admin();self.confirm(admin)
        batch=self.good(self.call(admin,'/admin/codes',{'count':10}))['items']
        self.assertEqual(len({item['code'] for item in batch}),10)
        number=batch[0]['number']
        rows=self.good(admin.get('/api/account/admin/codes?status=free&sort=number&direction=desc'))['items']
        row=next(r for r in rows if r['number']==number)
        reveal='/admin/codes/'+row['id']+'/reveal'
        self.assertTrue(row['recoverable'])
        self.assertNotIn('code',row);self.assertNotIn('encrypted_code',row)
        with connect(write=True) as conn:
            conn.execute("UPDATE school_activation_code SET issued_at=issued_at-interval '7 days' WHERE id=%s",(row['id'],))
        self.assertEqual(self.good(self.call(admin,reveal))['items'][0]['code'],batch[0]['code'])
        self.good(self.call(admin,f'/admin/students/{number}',{'full_name':'Іван Коваль','purchased_on':'2026-11-01'},'PATCH'))
        pending=self.good(admin.get('/api/account/admin/codes',params={'status':'pending','q':str(number)}))['items']
        self.assertTrue(any(r['number']==number for r in pending))
        email=self.register(self.owner)
        self.assertEqual(self.call(self.owner,reveal).status_code,403)
        self.good(self.call(self.owner,'/activate',{'code':batch[0]['code']}))
        self.assertEqual(self.call(admin,reveal).status_code,409)
        self.good(self.call(admin,f'/admin/students/{number}',{'full_name':'Іван Петренко','purchased_on':'2026-11-02'},'PATCH'))
        detail=self.good(admin.get(f'/api/account/admin/students/{number}'))
        self.assertEqual(detail['email'],email)
        self.assertEqual(detail['account_id'],self.info(self.owner)['id'])
        self.assertEqual(detail['purchased_on'],'2026-11-02')
        with connect(write=True) as conn:
            conn.execute('''UPDATE account_device_session SET reauthenticated_until=NULL
                WHERE device_id IN (SELECT id FROM account_device WHERE account_id=%s)''',(self.info(admin)['id'],))
        self.assertEqual(self.call(admin,'/admin/codes/'+next(r['id'] for r in rows if r['number']==batch[1]['number'])+'/reveal').status_code,403)
        journal=self.good(admin.get('/api/account/admin/audit'))['items']
        self.assertTrue(any(r['action']=='code_viewed' and r['number']==number for r in journal))

    def test_unified_accesses_without_repeated_password_or_duplicates(self):
        admin=self.admin()
        self.assertFalse(self.info(admin)['recent_confirmation'])
        batch=self.good(self.call(admin,'/admin/codes',{'count':3}))['items']
        number=batch[0]['number']
        path='/api/account/admin/accesses'
        def listing():
            response=admin.get(path,params={'q':str(number)})
            self.assertEqual(response.headers['cache-control'],'no-store')
            return [r for r in self.good(response)['items'] if r['number']==number]
        records=listing();self.assertEqual(len(records),1)
        self.assertEqual(records[0]['code'],batch[0]['code'])
        self.assertIsNone(records[0]['purchased_on'])
        self.assertEqual(records[0]['status'],'free')
        self.assertNotIn('digest',records[0]);self.assertNotIn('encrypted_code',records[0])
        self.good(self.call(admin,f'/admin/students/{number}',{'full_name':'Олена'},'PATCH'))
        self.assertIsNotNone(listing()[0]['purchased_on'])
        email=self.register(self.owner)
        self.assertEqual(self.owner.get(path).status_code,403)
        guest=self.client();self.assertEqual(guest.get(path).status_code,401)
        self.good(self.call(self.owner,'/activate',{'code':batch[0]['code']}))
        records=listing();self.assertEqual(records[0]['email'],email)
        self.assertEqual(records[0]['device_count'],1)
        self.assertEqual(records[0]['status'],'active')
        self.assertEqual(records[0]['code'],batch[0]['code'])
        self.good(self.call(admin,f'/admin/students/{number}',{'full_name':'Олена Коваль'},'PATCH'))
        self.assertEqual(len(listing()),1)

    def access_preview(self,admin,action,numbers):
        data={'action':action,'numbers':numbers}
        info=self.good(self.call(admin,'/admin/access-actions/preview',data))
        return info,{**data,'token':info['token'],'phrase':info['phrase']}

    def test_record_numbers_never_reused_after_archive_delete_restore(self):
        admin=self.admin()
        batch=self.good(self.call(admin,'/admin/codes',{'count':4}))['items']
        numbers=[item['number'] for item in batch]
        self.assertEqual(numbers,list(range(numbers[0],numbers[0]+4)))
        archived,deleted=numbers[-2:]
        _,archive=self.access_preview(admin,'archive',str(archived));self.confirm(admin)
        self.good(self.call(admin,'/admin/access-actions/execute',archive))
        _,deletion=self.access_preview(admin,'delete',str(deleted));self.confirm(admin)
        self.good(self.call(admin,'/admin/access-actions/execute',deletion))
        next_record=self.issue(admin)
        self.assertGreater(next_record['number'],max(numbers))
        restored=self.good(self.call(admin,f'/admin/students/{archived}/lifecycle',{'action':'restore'}))
        self.assertEqual(restored['number'],archived)
        self.assertIsNone(restored['archived_at'])
        self.assertGreater(self.issue(admin)['number'],next_record['number'])
        with connect() as conn:
            self.assertEqual(conn.execute("SELECT identity_generation FROM information_schema.columns WHERE table_name='school_student' AND column_name='number'").fetchone()['identity_generation'],'ALWAYS')
            self.assertIsNotNone(conn.execute('SELECT deleted_at FROM school_student WHERE number=%s',(deleted,)).fetchone()['deleted_at'])

    def test_access_search_pagination_ranges_gaps_and_real_login_date(self):
        from backend.app.school_record_search import number_filter
        with connect() as conn:
            for query,expected in [('000',[1,5,7]),('0005',[5]),('0001-0005',[1,5]),('0002, 0005, 0007-0010',[5,7,10])]:
                where,args=number_filter(query)
                found=conn.execute('SELECT number FROM (VALUES (1),(5),(7),(10),(100)) r(number) WHERE '+where+' ORDER BY number',args).fetchall()
                self.assertEqual([r['number'] for r in found],expected)
        admin=self.admin();prefix='inventory-'+uuid4().hex
        batch=self.good(self.call(admin,'/admin/codes',{'count':105,'full_name':prefix}))['items']
        path='/api/account/admin/accesses'
        for size,pages in [(10,11),(25,5),(50,3),(100,2)]:
            result=self.good(admin.get(path,params={'q':prefix,'page_size':size}))
            self.assertEqual((result['total'],result['pages'],len(result['items'])),(105,pages,size))
            self.assertEqual(result['page'],1)
        last=self.good(admin.get(path,params={'q':prefix,'offset':100,'page_size':10}))
        self.assertEqual((last['page'],len(last['items']),last['has_more']),(11,5,False))
        self.assertEqual(admin.get(path,params={'page_size':17}).status_code,422)
        for q in ('000','0001-0005','0002, 0005, 0007-0010'):
            self.good(admin.get(path,params={'q':q}))
        free=self.good(self.call(admin,'/admin/codes',{'count':5}))['items']
        # Delete four real free records; a range containing the resulting gaps must still succeed.
        lo,hi=free[0]['number'],free[-1]['number']
        _,deletion=self.access_preview(admin,'delete',','.join(str(c['number']) for c in free[:4]));self.confirm(admin)
        self.good(self.call(admin,'/admin/access-actions/execute',deletion))
        remaining=self.good(admin.get(path,params={'q':f'{lo:04d}-{hi:04d}'}))
        self.assertEqual([r['number'] for r in remaining['items']],[hi])
        preview=self.good(self.call(admin,'/admin/access-actions/preview',{'action':'archive','numbers':f'{lo}-{hi}','archived':False}))
        self.assertEqual(preview['count'],1)
        self.assertEqual(self.good(self.call(admin,'/admin/access-actions/preview',{'action':'archive','numbers':f'{lo}-{hi}','archived':True}))['count'],0)
        self.register(self.owner)
        self.good(self.call(self.owner,'/activate',{'code':free[-1]['code']}))
        identity=self.info(self.owner)['id']
        with connect(write=True) as conn:
            conn.execute("UPDATE account_audit SET created_at='2020-02-03T04:05:06Z' WHERE target_id=%s AND action='sign_in'",(identity,))
            conn.execute("UPDATE account_device SET last_seen_at='2030-01-01T00:00:00Z' WHERE account_id=%s",(identity,))
            conn.execute("UPDATE school_activation_code SET issued_at='2021-02-03T04:05:06Z' WHERE student_number=%s",(hi,))
        item=self.good(admin.get(path,params={'q':str(hi)}))['items'][0]
        self.assertTrue(item['last_login_at'].startswith('2020-02-03'))
        self.assertTrue(item['created_at'].startswith('2021-02-03'))
        self.assertNotEqual(item['last_login_at'],item['activated_at'])
        blocked=self.good(self.call(admin,'/admin/access-actions/preview',{'action':'delete','numbers':str(hi)}))
        self.assertEqual(blocked['blocked_count'],1)
        self.assertIn('активація',blocked['items'][0]['reason'])

    def test_bulk_access_preview_revoke_archive_delete_and_purchase_protection(self):
        admin=self.admin()
        batch=self.good(self.call(admin,'/admin/codes',{'count':5}))['items']
        nums=[c['number'] for c in batch]
        selection=f'{nums[0]:04d}, {nums[1]:04d}-{nums[2]:04d}'
        info,action=self.access_preview(admin,'delete',selection)
        self.assertEqual(info['count'],3)
        self.assertEqual(self.call(admin,'/admin/access-actions/execute',action).status_code,403)
        self.confirm(admin)
        wrong={**action,'phrase':'wrong'}
        self.assertEqual(self.call(admin,'/admin/access-actions/execute',wrong).status_code,422)
        self.assertEqual(self.good(self.call(admin,'/admin/access-actions/execute',action))['affected_records'],3)
        self.assertEqual(self.call(admin,'/admin/access-actions/execute',action).status_code,409)
        for number in nums[:3]:self.assertEqual(admin.get(f'/api/account/admin/students/{number}').status_code,404)
        self.register(self.owner)
        self.assertEqual(self.call(self.owner,'/activate',{'code':batch[0]['code']}).status_code,422)
        path=f'/admin/students/{nums[3]}'
        self.good(self.call(admin,path,{'full_name':'Покупець','first_assignment':True},'PATCH'))
        self.assertEqual(self.call(admin,path,{'full_name':'Інший','first_assignment':True},'PATCH').status_code,409)
        self.good(self.call(admin,path,{'full_name':'','purchased_on':None},'PATCH'))
        self.assertEqual(self.good(self.call(admin,'/admin/access-actions/preview',{'action':'delete','numbers':str(nums[3])}))['blocked_count'],1)
        self.assertEqual(self.call(admin,path+'/lifecycle',{'action':'delete'}).status_code,409)
        self.good(self.call(self.owner,'/activate',{'code':batch[3]['code']}))
        self.assertEqual(self.call(self.owner,'/admin/access-actions/preview',{'action':'archive','numbers':str(nums[3])}).status_code,403)
        self.assertEqual(self.call(self.owner,'/admin/access-actions/execute',action).status_code,403)
        self.assertEqual(self.good(self.call(admin,'/admin/access-actions/preview',{'action':'delete','numbers':str(nums[3])}))['blocked_count'],1)
        _,revoke=self.access_preview(admin,'revoke',str(nums[3]));self.confirm(admin)
        self.good(self.call(admin,'/admin/access-actions/execute',revoke))
        self.assertFalse(self.info(self.owner)['school_access'])
        _,archive=self.access_preview(admin,'archive',f'{nums[3]},{nums[4]}');self.confirm(admin)
        self.assertEqual(self.good(self.call(admin,'/admin/access-actions/execute',archive))['affected_records'],2)
        with connect() as conn:
            self.assertIsNotNone(conn.execute('SELECT archived_at FROM school_student WHERE number=%s',(nums[4],)).fetchone()['archived_at'])
        self.assertTrue(self.info(self.owner)['authenticated'])
        self.assertEqual(self.call(admin,'/admin/access-actions/preview',{'action':'delete','numbers':'9223372036854775808'}).status_code,422)
        self.assertEqual(self.call(admin,'/admin/access-actions/preview',{'action':'delete','numbers':'9-2'}).status_code,422)
        journal=self.good(admin.get('/api/account/admin/audit'))['items']
        self.assertTrue(any(r['action']=='bulk_access_archive' and r['affected_accounts']==1 for r in journal))

    def test_bulk_access_stale_preview_and_atomic_failure(self):
        admin=self.admin();codes=self.good(self.call(admin,'/admin/codes',{'count':2}))['items']
        nums=','.join(str(c['number']) for c in codes)
        _,action=self.access_preview(admin,'delete',nums)
        self.good(self.call(admin,f"/admin/students/{codes[1]['number']}",{'full_name':'Покупець'},'PATCH'))
        self.confirm(admin)
        self.assertEqual(self.call(admin,'/admin/access-actions/execute',action).status_code,409)
        for code in codes:self.good(admin.get(f"/api/account/admin/students/{code['number']}"))
        _,archive=self.access_preview(admin,'archive',nums);self.confirm(admin)
        bad={**archive,'token':archive['token'][:-1]+('a' if archive['token'][-1]!='a' else 'b')}
        self.assertEqual(self.call(admin,'/admin/access-actions/execute',bad).status_code,409)
        for code in codes:
            self.assertIsNone(self.good(admin.get(f"/api/account/admin/students/{code['number']}"))['archived_at'])

    def test_lost_code_replacement_preserves_student_and_keeps_secrets_private(self):
        admin=self.admin()
        self.confirm(admin)
        original=self.issue(admin,full_name='Олена Тестова',purchased_on='2020-02-03')
        number=original['number']
        path=f'/admin/students/{number}'
        before=self.good(admin.get('/api/account'+path))
        self.register(self.owner)
        self.assertEqual(self.call(self.owner,path+'/replace-code').status_code,403)
        response=self.call(admin,path+'/replace-code')
        self.assertEqual(response.headers['cache-control'],'no-store')
        replacement=self.good(response)['items'][0]
        self.assertEqual(replacement['number'],number)
        self.assertEqual(replacement['full_name'],'Олена Тестова')
        self.assertRegex(replacement['code'],r'^[0-9]{8}$')
        self.assertNotEqual(replacement['code'],original['code'])
        self.assertEqual(self.good(admin.get('/api/account'+path)),before)
        listing=self.good(admin.get('/api/account/admin/codes'))
        self.assertTrue(all('code' not in item and 'digest' not in item for item in listing['items']))
        with connect() as conn:
            codes=conn.execute('SELECT to_jsonb(c)::text AS data FROM school_activation_code c WHERE student_number=%s',(number,)).fetchall()
            self.assertEqual(len(codes),2)
            for row in codes:
                self.assertNotIn(replacement['code'],row['data'])
                self.assertNotIn(original['code'],row['data'])
        journal=self.good(admin.get('/api/account/admin/audit'))
        self.assertNotIn(replacement['code'],str(journal))
        self.assertEqual(self.call(self.owner,'/activate',{'code':original['code']}).status_code,422)
        self.good(self.call(self.owner,'/activate',{'code':replacement['code']}))
        activated=self.good(admin.get('/api/account'+path))
        self.assertEqual(activated['account_id'],self.info(self.owner)['id'])
        self.assertEqual(self.call(admin,path+'/replace-code').status_code,409)
        other=self.client()
        self.register(other)
        self.assertEqual(self.call(other,'/activate',{'code':replacement['code']}).status_code,422)

    def test_replacement_serializes_with_activation_and_duplicate_manual_code_rolls_back(self):
        admin=self.admin()
        self.confirm(admin)
        original=self.issue(admin)
        with connect() as conn:
            before=conn.execute('SELECT count(*) AS n FROM school_student').fetchone()['n']
        self.assertEqual(self.call(admin,'/admin/codes',{'code':original['code']}).status_code,409)
        with connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM school_student').fetchone()['n'],before)
        self.register(self.owner)
        path=f"/admin/students/{original['number']}/replace-code"
        with ThreadPoolExecutor(max_workers=2) as pool:
            activation=pool.submit(self.call,self.owner,'/activate',{'code':original['code']})
            replacement=pool.submit(self.call,admin,path)
            activated,replaced=activation.result(),replacement.result()
        self.assertIn((activated.status_code,replaced.status_code),[(200,409),(422,200)])
        self.assertEqual(self.info(self.owner)['school_access'],activated.status_code==200)
        if replaced.status_code==200:
            self.good(self.call(self.owner,'/activate',{'code':replaced.json()['items'][0]['code']}))

    def test_student_register_purchase_and_atomic_device_actions(self):
        admin=self.admin()
        self.confirm(admin)
        purchase='2075-06-18'
        batch=self.good(self.call(admin,'/admin/codes',{'count':3,'full_name':'Олена Їжак','purchased_on':purchase}))['items']
        self.assertEqual(len({item['code'] for item in batch}),3)
        numbers=[item['number'] for item in batch]
        self.assertEqual(numbers,list(range(numbers[0],numbers[0]+3)))
        self.assertEqual(self.call(admin,'/admin/codes',{'count':2,'code':batch[0]['code']}).status_code,422)
        pending=self.good(admin.get('/api/account/admin/students',params={'q':str(numbers[0]).zfill(4),'status':'pending'}))['items']
        self.assertEqual([(item['number'],item['email']) for item in pending],[(numbers[0],None)])
        clients=[self.owner,self.client(),self.client()]
        emails=[self.register(client) for client in clients]
        for client,entry in zip(clients,batch,strict=True):
            self.good(self.call(client,'/activate',{'code':entry['code']}))
        first=self.good(admin.get(f'/api/account/admin/students/{numbers[0]}'))
        self.assertEqual(first['email'],emails[0])
        self.assertEqual(first['account_id'],self.info(self.owner)['id'])
        self.assertIsNotNone(first['activated_at'])
        self.assertEqual(first['device_count'],1)
        self.assertEqual(self.owner.get('/api/account/admin/students').status_code,403)
        self.assertEqual(self.call(self.owner,f'/admin/students/{numbers[0]}',
                                   {'full_name':'Зміна','purchased_on':None},'PATCH').status_code,403)
        edit=self.good(self.call(admin,f'/admin/students/{numbers[0]}',
                                  {'full_name':'Ївга Коваль','purchased_on':'2075-06-19'},'PATCH'))
        self.assertEqual((edit['full_name'],edit['purchased_on']),('Ївга Коваль','2075-06-19'))
        matching_numbers=[]
        while numbers[0] not in matching_numbers:
            page=self.good(admin.get('/api/account/admin/students',
                params={'q':'ЇВГА','sort':'purchase','offset':len(matching_numbers)}))
            matching_numbers.extend(row['number'] for row in page['items'])
            if not page['has_more']:
                break
        self.assertIn(numbers[0],matching_numbers)

        self_id=self.info(admin)['id']
        selection={'kind':'students','value':f'{numbers[0]:04d}–{numbers[1]:04d}, {numbers[1]:04d}, {self_id}'}
        preview,operation=self.preview_devices(admin,'end_sessions',selection)
        self.assertEqual((preview['matched_accounts'],preview['affected_accounts'],preview['affected_devices']),(3,2,2))
        self.assertTrue(next(student for student in preview['students'] if student['account_id']==self_id)['protected'])
        self.assertEqual(self.call(admin,'/admin/device-actions/execute',operation).status_code,403)
        self.confirm(admin)
        self.assertEqual(self.call(admin,'/admin/device-actions/execute',{**operation,'phrase':'yes'}).status_code,422)
        self.assertEqual(self.call(self.owner,'/admin/device-actions/execute',operation).status_code,403)
        self.assertEqual(self.good(self.call(admin,'/admin/device-actions/execute',operation)),
                         {'affected_accounts':2,'affected_devices':2})
        self.assertEqual(self.call(admin,'/admin/device-actions/execute',operation).status_code,409)
        self.assertTrue(self.info(admin)['authenticated'])
        self.assertTrue(self.info(clients[2])['authenticated'])
        self.assertFalse(self.info(self.owner)['authenticated'])
        first=self.good(admin.get(f'/api/account/admin/students/{numbers[0]}'))
        self.assertEqual(first['device_count'],1)
        self.assertFalse(first['devices'][0]['signed_in'])
        self.assertEqual(self.call(admin,'/admin/device-actions/preview',
            {'action':'end_sessions','selection':{'kind':'students','value':'50-40'}}).status_code,422)
        self.assertEqual(self.call(admin,'/admin/device-actions/preview',
            {'action':'end_sessions','selection':{'kind':'students','value':'9223372036854775807'}}).status_code,404)

        with connect(write=True) as conn:
            conn.execute("UPDATE school_student SET created_at='2075-07-20 23:30:00+00' WHERE number=%s",(numbers[1],))
            conn.execute("UPDATE account_device SET trusted_since='2075-07-22 23:30:00+00' WHERE account_id=%s",
                         (self.info(clients[2])['id'],))
        purchase_preview,_=self.preview_devices(admin,'unbind_devices',{'kind':'date','field':'purchase','date':purchase})
        self.assertIn(numbers[1],[row['number'] for row in purchase_preview['students']])
        self.assertNotIn(numbers[0],[row['number'] for row in purchase_preview['students']])
        created,_=self.preview_devices(admin,'unbind_devices',{'kind':'date','field':'access_created','date':'2075-07-21'})
        self.assertIn(numbers[1],[row['number'] for row in created['students']])
        selector={'kind':'date','field':'device_connected','date':'2075-07-23'}
        device_preview,unbind=self.preview_devices(admin,'unbind_devices',selector)
        self.assertEqual(device_preview['phrase'],'admin')
        self.assertIn(numbers[2],[row['number'] for row in device_preview['students']])
        self.assertNotIn(numbers[1],[row['number'] for row in device_preview['students']])
        self.good(self.call(clients[2],'/logout'))
        self.good(self.login(clients[2],emails[2]))
        self.confirm(admin)
        self.assertEqual(self.call(admin,'/admin/device-actions/execute',unbind).status_code,409)
        _,unbind=self.preview_devices(admin,'unbind_devices',selector)
        self.confirm(admin)
        self.assertEqual(self.call(admin,'/admin/device-actions/execute',{**unbind,'phrase':'Admin'}).status_code,422)
        self.assertGreaterEqual(self.good(self.call(admin,'/admin/device-actions/execute',unbind))['affected_devices'],1)
        final=self.good(admin.get(f'/api/account/admin/students/{numbers[2]}'))
        self.assertEqual(final['devices'],[])
        journal=self.good(admin.get('/api/account/admin/audit'))['items']
        self.assertTrue(any(entry['action']=='admin_unbind_devices' and entry['reason']=='Isolated account check'
                            and entry['affected_devices']>=1 for entry in journal))

    def practice(self,client,question):
        return self.good(client.post('/api/runs',headers=self.csrf(client),json={
            'request_id':str(uuid4()),'categories':['B'],'size':1,'question_ids':[question]}))

    def test_student_archive_restore_delete_and_creator_history(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        admin=self.admin()
        admin_id=self.info(admin)['id']
        self.confirm(admin)
        code=self.issue(admin,full_name='Перша покупка')
        number=code['number']
        path=f'/admin/students/{number}'
        detail=lambda:self.good(admin.get('/api/account'+path))
        initial=detail()
        self.assertEqual(initial['purchased_on'],datetime.now(ZoneInfo('Europe/Kyiv')).date().isoformat())
        self.assertEqual(initial['created_by_email'],self.info(admin)['login'])
        self.good(self.call(admin,path,{'full_name':'Редакція'},'PATCH'))
        self.assertEqual(detail()['purchased_on'],initial['purchased_on'])
        self.good(self.call(admin,path,{'purchased_on':'2020-01-15'},'PATCH'))
        self.assertEqual(detail()['purchased_on'],'2020-01-15')
        email=self.register(self.owner)
        self.good(self.call(self.owner,'/activate',{'code':code['code']}))
        self.assertEqual(detail()['email'],email)
        self.assertEqual(self.call(admin,path+'/lifecycle',{'action':'delete'}).status_code,409)
        self.assertEqual(self.call(self.owner,path+'/lifecycle',{'action':'archive'}).status_code,403)
        csrf=self.csrf(self.owner)
        self.good(self.owner.put('/api/bookmarks/1004',headers=csrf))
        run=self.practice(self.owner,1004)
        self.answer(self.owner,run,1004)
        paths=['/api/me/statistics?categories=B','/api/me/history','/api/me/questions?selection_filter=saved',
               '/api/runs/'+run['id']]
        before=[self.good(self.owner.get(endpoint)) for endpoint in paths]
        archived=self.good(self.call(admin,path+'/lifecycle',{'action':'archive'}))
        self.assertIsNotNone(archived['archived_at'])
        self.assertFalse(self.info(self.owner)['school_access'])
        self.assertEqual([self.good(self.owner.get(endpoint)) for endpoint in paths],before)
        self.assertNotIn(number,[r['number'] for r in self.good(admin.get('/api/account/admin/students',params={'q':str(number)}))['items']])
        self.assertIn(number,[r['number'] for r in self.good(admin.get('/api/account/admin/students',params={'q':str(number),'archived':'true'}))['items']])
        self.assertEqual(self.call(admin,path+'/lifecycle',{'action':'archive'}).status_code,409)
        replacement=self.issue(admin)
        self.assertEqual(self.call(self.owner,'/activate',{'code':replacement['code']}).status_code,409)
        restored=self.good(self.call(admin,path+'/lifecycle',{'action':'restore'}))
        self.assertIsNone(restored['archived_at'])
        self.assertFalse(self.info(self.owner)['school_access'])
        self.assertEqual(restored['purchased_on'],'2020-01-15')
        self.good(self.call(self.owner,'/activate',{'code':replacement['code']}))
        self.assertTrue(self.info(self.owner)['school_access'])
        self.good(self.call(admin,path+'/revoke'))
        journal=self.good(admin.get('/api/account/admin/audit'))['items']
        relevant=[entry for entry in journal if entry['number']==number]
        for action in ('student_created','student_updated','code_issued','student_archive','student_restore','access_revoke'):
            entry=next(item for item in relevant if item['action']==action)
            self.assertEqual(entry['actor'],self.info(admin)['login'])
            self.assertTrue(entry['created_at'])
        edits=[entry for entry in relevant if entry['action']=='student_updated']
        self.assertTrue(any(item['details']['after']['purchased_on']=='2020-01-15' for item in edits))

        pending=self.issue(admin)
        pending_path=f"/admin/students/{pending['number']}"
        self.good(self.call(admin,pending_path+'/lifecycle',{'action':'delete'}))
        self.assertEqual(admin.get('/api/account'+pending_path).status_code,404)
        other=self.client()
        self.register(other)
        self.assertEqual(self.call(other,'/activate',{'code':pending['code']}).status_code,422)
        with connect() as conn:
            tombstone=conn.execute('SELECT deleted_at,account_id FROM school_student WHERE number=%s',
                                  (pending['number'],)).fetchone()
            self.assertIsNotNone(tombstone['deleted_at'])
            self.assertIsNone(tombstone['account_id'])
            issued=conn.execute('SELECT issued_by,revoked_at FROM school_activation_code WHERE original_student_number=%s',
                                (pending['number'],)).fetchone()
            self.assertEqual(str(issued['issued_by']),admin_id)
            self.assertIsNotNone(issued['revoked_at'])
        deleted=[entry for entry in self.good(admin.get('/api/account/admin/audit'))['items']
                 if entry['action']=='student_delete' and entry['number']==pending['number']]
        self.assertEqual(len(deleted),1)

    def test_activation_and_pending_deletion_serialize(self):
        self.register(self.owner)
        admin=self.admin()
        self.confirm(admin)
        code=self.issue(admin)
        with ThreadPoolExecutor(max_workers=2) as pool:
            active=pool.submit(self.call,self.owner,'/activate',{'code':code['code']})
            deletion=pool.submit(self.call,admin,f"/admin/students/{code['number']}/lifecycle",{'action':'delete'})
            activated,removed=active.result(),deletion.result()
        self.assertIn((activated.status_code,removed.status_code),[(200,409),(422,200)])
        self.assertEqual(self.info(self.owner)['school_access'],activated.status_code==200)
        with connect() as conn:
            record=conn.execute('''SELECT s.account_id,s.deleted_at,c.redeemed_by,c.revoked_at
                FROM school_student s JOIN school_activation_code c ON c.original_student_number=s.number
                WHERE s.number=%s''',(code['number'],)).fetchone()
        self.assertEqual(record['account_id'] is not None,activated.status_code==200)
        self.assertFalse(record['redeemed_by'] and record['deleted_at'])

    def answer(self,client,run,question):
        return self.good(client.post('/api/answers',headers=self.csrf(client),json={
            'run_id':run['id'],'attempt_id':str(uuid4()),'question_id':question,'selected_ordinal':1}))

    def test_guest_data_and_isolation_rotation_and_admin_termination(self):
        csrf = self.csrf(self.owner)
        old_guest = self.owner.cookies.get('pdr_anonymous')
        self.good(self.owner.put('/api/bookmarks/1004',headers=csrf))
        run = self.practice(self.owner,1004)
        self.answer(self.owner,run,1004)
        before = self.good(self.owner.get('/api/me/statistics?categories=B'))['overall']
        email = self.register(self.owner)
        second = self.client()
        self.good(self.login(second,email))
        items = self.good(second.get('/api/me/questions?selection_filter=saved'))['items']
        self.assertIn(1004,[q['id'] for q in items])
        self.assertEqual(self.good(second.get('/api/me/statistics?categories=B'))['overall'],before)
        self.assertEqual(len(self.good(second.get('/api/runs/'+run['id']))['answers']),1)
        visitor = self.client()
        self.csrf(visitor)
        self.assertEqual(visitor.get('/api/runs/'+run['id']).status_code,404)
        self.assertEqual(self.good(visitor.get('/api/me/history'))['total'],0)
        visitor.cookies.set('pdr_anonymous',old_guest)
        self.assertEqual(visitor.get('/api/me/preferences').status_code,401)
        previous = self.csrf(second)
        self.good(self.call(second,'/refresh'))
        self.assertNotEqual(previous,self.csrf(second))
        self.assertEqual(second.post('/api/account/logout',headers=previous).status_code,403)
        self.assertEqual(second.post('/api/account/logout',headers={**self.csrf(second),'Origin':'https://other.invalid'}).status_code,403)
        admin = self.admin()
        identity = self.info(second)['id']
        self.device_operation(admin,'end_sessions',{'kind':'students','value':identity})
        self.assertEqual(second.get('/api/me/preferences').status_code,401)
        self.assertEqual(self.owner.get('/api/me/preferences').status_code,401)

    def test_phone_and_recovery_keep_the_same_account(self):
        number = f'+38068{uuid4().int%10_000_000:07d}'
        request = self.start_otp(self.owner,number,channel='phone')
        self.good(self.verify(self.owner,request,self.sent['phone',number]))
        primary = self.info(self.owner)['id']
        second = self.client()
        request = self.start_otp(second,number,'login','phone')
        self.good(self.verify(second,request,self.sent['phone',number]))
        self.assertEqual(self.info(second)['id'],primary)
        request = self.start_otp(self.owner,'','confirm','phone')
        self.good(self.verify(self.owner,request,self.sent['phone',number]))
        keys = self.good(self.call(self.owner,'/recovery-keys'))['keys']
        recovery = self.client()
        self.good(self.call(recovery,'/recover/key',{'key':keys[0]}))
        self.assertEqual(self.info(recovery)['id'],primary)
        self.assertEqual(second.get('/api/me/preferences').status_code,401)
        self.assertEqual(self.call(self.client(),'/recover/key',{'account_id':primary,'key':keys[0]}).status_code,401)
        email = f'test-{uuid4().hex}@test.invalid'
        request = self.start_otp(recovery,email,'link')
        self.good(self.verify(recovery,request,self.sent['email',email],self.password))
        email_device = second
        self.good(self.login(email_device,email))
        self.assertEqual(self.info(email_device)['id'],primary)
        password_device = self.client()
        request = self.start_otp(password_device,email,'recover')
        other_password = self.password+' changed'
        self.assertEqual(self.verify(password_device,request,self.sent['email',email],'Length without a digit').status_code,422)
        self.assertEqual(self.verify(password_device,request,self.sent['email',email],other_password).status_code,409)
        self.assertEqual(self.call(password_device,'/recover/key',{'key':keys[1]}).status_code,409)
        password_device = self.owner
        request = self.start_otp(password_device,email,'recover')
        self.good(self.verify(password_device,request,self.sent['email',email],other_password))
        self.assertEqual(self.info(password_device)['id'],primary)
        self.assertEqual(recovery.get('/api/me/preferences').status_code,401)
        self.assertEqual(self.login(self.client(),email).status_code,401)
        self.assertEqual(self.login(self.client(),email,other_password).status_code,409)
        self.good(self.login(email_device,email,other_password))
        self.good(self.call(password_device,'/identities/phone',method='DELETE'))
        self.assertEqual(self.call(password_device,'/identities/email',method='DELETE').status_code,409)

    def test_google_nonce_pkce_and_no_implicit_email_transfer(self):
        email = self.register(self.owner)
        def state(client,purpose):
            url=self.good(self.call(client,'/google/start',{'purpose':purpose}))['url']
            data=parse_qs(urlsplit(url).query)
            self.assertEqual(data['code_challenge_method'],['S256'])
            return data
        other = self.client()
        data = state(other,'login')
        callback = '/api/account/google/callback'
        args = {'state':data['state'][0],'code':'isolated-google-response'}
        response={'sub':uuid4().hex,'email':email,'email_verified':True}
        with patch('backend.app.account_providers.exchange_google',return_value=response) as exchange:
            result=other.get(callback,params=args,follow_redirects=False)
            self.assertIn('failed',result.headers['location'])
            self.assertFalse(self.info(other)['authenticated'])
            verifier,nonce=exchange.call_args.args[2:]
            import base64, hashlib
            expected=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
            self.assertEqual(data['code_challenge'],[expected])
            self.assertEqual(data['nonce'],[nonce])
            other.get(callback,params=args,follow_redirects=False)
            exchange.assert_called_once()
            self.confirm(self.owner)
            data=state(self.owner,'link')
            self.assertEqual(self.owner.get(callback,params={**args,'state':data['state'][0]},follow_redirects=False).headers['location'],'/#parameters')
            data=state(other,'login')
            self.assertEqual(other.get(callback,params={**args,'state':data['state'][0]},follow_redirects=False).headers['location'],'/#parameters')
            self.assertEqual(self.info(other)['id'],self.info(self.owner)['id'])
            self.good(self.login(self.client(),email))
            fourth=self.client()
            self.assertIn('google=devices',fourth.get(callback,params={**args,'state':state(fourth,'login')['state'][0]},
                          follow_redirects=False).headers['location'])
            self.assertFalse(self.info(fourth)['authenticated'])


if __name__ == '__main__':
    unittest.main()
