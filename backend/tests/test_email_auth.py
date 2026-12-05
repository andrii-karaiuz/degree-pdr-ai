"""Email-auth regression checks with synthetic accounts and no outbound mail."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from datetime import datetime, timedelta, timezone
import io
import json
import os
from threading import Barrier
import unicodedata
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.app import auth_mail
from backend.app.account_admin import issue_secret
from backend.app.accounts import SESSION_COOKIE, digest
from backend.app.email_auth import NEUTRAL, REGISTRATION_COOKIE
from backend.app.main import create_app
from backend.tests import test_accounts as accounts


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS') == '1', 'Named isolated PostgreSQL only')
class EmailAccountTests(unittest.TestCase):
    call = accounts.AccountTests.call
    csrf = accounts.AccountTests.csrf
    good = accounts.AccountTests.good
    login = accounts.AccountTests.login
    info = accounts.AccountTests.info
    practice = accounts.AccountTests.practice
    answer = accounts.AccountTests.answer

    @classmethod
    def setUpClass(cls):
        with accounts.connect(write=True) as conn:
            accounts.apply_migrations(conn)
            accounts.apply_migrations(conn)

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.email = f'email-flow-{uuid4().hex}@test.invalid'
        self.password = 'Синтетичний пароль із літерою ї та пробілами 1'
        self.sent = []
        self.config = accounts.settings().model_copy(update={
            'accounts_enabled': True,
            'auth_secret': SecretStr('email-auth-isolated-'*3),
            'school_code_secret': SecretStr('email-auth-school-isolated-'*3),
            'school_code_encryption_key':SecretStr('cHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHA='),
            'email_auth_mode': 'public',
            'terms_controller': 'Технічне середовище',
            'terms_privacy_contact': 'privacy@test.invalid',
            'terms_retention': 'Тестові записи видаляються після перевірки.',
            'resend_tracking_disabled': True,
            'resend_from_email': 'noreply@karaiuz.app',
            'resend_api_key': SecretStr('mocked-key'),
            'public_origin': 'https://127.0.0.1:5191',
            'public_base_url': 'https://127.0.0.1:5191',
        })
        self.mail = self.stack.enter_context(patch('backend.app.auth_mail.send', side_effect=self.capture))
        # Production quota buckets are exercised in test_quota without sharing
        # a day's budget across repeated runs of these synthetic tests.
        self.quota = self.stack.enter_context(patch('backend.app.auth_mail.reserve_mail'))
        self.app = create_app(self.config)
        self.owner = self.stack.enter_context(self.client())

    def client(self):
        return TestClient(self.app, base_url=self.config.public_origin, client=(str(uuid4()), 50000))

    def capture(self, settings, address, kind, identifier, token=None):
        self.sent.append((address, kind, token))

    def signup(self, client=None, **overrides):
        return self.call(client or self.owner, '/email/register', {
            'email':self.email, 'password':unicodedata.normalize('NFD', self.password), 'confirmation':self.password,
            'first_name':'Тестовий', 'last_name':'Учень', 'phone':'+380631000099',
            'terms_version':self.config.terms_version, **overrides,
        })

    def confirm(self, client, token, **options):
        return self.call(client,'/email/confirm', {'token':token, **options})

    def saved_link(self, purpose):
        with accounts.connect() as conn:
            return conn.execute('''SELECT token_sha256,payload,expires_at-sent_at AS lifetime,consumed_at,profile_id
                FROM account_email_link WHERE address=%s AND purpose=%s''',(self.email,purpose)).fetchone()

    def set_age(self, purpose, expired=False):
        with accounts.connect(write=True) as conn:
            conn.execute('''UPDATE account_email_link SET sent_at=now()-interval '61 seconds',
                expires_at=CASE WHEN %s THEN now()-interval '1 second' ELSE expires_at END
                WHERE address=%s AND purpose=%s''',(expired,self.email,purpose))

    def test_public_registration_accepts_addresses_without_an_allowlist(self):
        for domain in ('gmail.com','nure.ua','example.org'):
            with self.subTest(domain=domain),self.client() as client:
                address=f'pdr-mail-test-{uuid4().hex}@{domain}'
                self.assertTrue(client.get('/api/account/methods').json()['email_registration_open'])
                self.assertEqual(self.good(self.signup(client,email=address)),{'status':'requested'})
                recipient,kind,token=self.sent[-1]
                self.assertEqual((recipient,kind),(address,'verify'))
                self.assertEqual(self.good(self.confirm(client,token)),{'status':'signed_in'})
                self.assertEqual(self.info(client)['email'],address)

    def test_missing_service_terms_only_blocks_registration(self):
        self.assertEqual(self.good(self.signup()),{'status':'requested'})
        token=self.sent[-1][2]
        for field in ('terms_controller','terms_privacy_contact','terms_retention'):
            with self.subTest(field=field),patch.object(self.config,field,' '):
                self.assertFalse(self.owner.get('/api/account/methods').json()['email_registration_open'])
                self.assertEqual(self.signup().status_code,503)
                self.assertEqual(self.confirm(self.owner,token).status_code,503)
                request=self.call(self.owner,'/email/recover',{'email':self.email})
                self.assertEqual(self.good(request),{'status':'requested','message':NEUTRAL})
        self.assertEqual(self.good(self.confirm(self.owner,token)),{'status':'signed_in'})

    def test_public_site_creates_ordinary_accounts_independently_of_analytics_origin(self):
        self.assertEqual(self.app.state.learning.analytics_origin,'test')
        with patch.object(self.config,'public_mode',True):
            self.assertEqual(self.good(self.signup()),{'status':'requested'})
            self.assertEqual(self.good(self.confirm(self.owner,self.sent[-1][2])),{'status':'signed_in'})
        with accounts.connect() as conn:
            owner=self.info(self.owner)['id']
            self.assertFalse(conn.execute('SELECT is_test FROM learner_account WHERE id=%s',(owner,)).fetchone()['is_test'])

    def test_confirmation_signs_in_the_original_browser_without_a_password(self):
        self.good(self.owner.put('/api/bookmarks/1004',headers=self.csrf(self.owner)))
        run=self.practice(self.owner,1004)
        self.answer(self.owner,run,1004)
        request=self.signup()
        self.assertEqual(self.good(request), {'status':'requested'})
        cookie=request.headers['set-cookie'].lower()
        for attribute in ('httponly','secure','samesite=strict','max-age=86400'):
            self.assertIn(attribute,cookie)
        _, _, token = self.sent[-1]
        pending = self.saved_link('register')
        self.assertEqual(pending['token_sha256'], digest(token))
        self.assertEqual(pending['lifetime'].total_seconds(), 86400)
        self.assertNotIn(self.password, str(pending['payload']))
        proof=self.owner.cookies.get(REGISTRATION_COOKIE)
        self.assertEqual(pending['payload']['browser_sha256'],digest(proof))
        with closing(self.client()) as other:
            self.assertEqual(self.login(other,self.email).status_code, 401)
            self.assertEqual(other.get('/api/account/email/confirm').status_code,405)
            self.assertEqual(self.good(self.confirm(other,token)), {'status':'original_browser_required'})
            self.assertEqual(self.good(self.confirm(other,token,password=self.password)), {'status':'original_browser_required'})
            self.assertIsNone(self.saved_link('register')['consumed_at'])
        csrf=self.csrf(self.owner)
        self.assertEqual(self.owner.post('/api/account/email/confirm',json={'token':token},
            headers={**csrf,'Origin':'https://another.test.invalid'}).status_code,403)
        self.assertEqual(self.owner.post('/api/account/email/confirm',json={'token':token}).status_code,403)
        self.assertEqual(self.good(self.confirm(self.owner,token)), {'status':'signed_in'})
        self.assertIsNotNone(self.owner.cookies.get(SESSION_COOKIE))
        self.assertIsNone(self.owner.cookies.get(REGISTRATION_COOKIE))
        self.assertNotEqual(csrf,self.csrf(self.owner))
        self.assertEqual(str(pending['profile_id']), self.info(self.owner)['id'])
        items=self.good(self.owner.get('/api/me/questions?selection_filter=saved'))['items']
        self.assertIn(1004,[item['id'] for item in items])
        self.assertEqual(len(self.good(self.owner.get('/api/runs/'+run['id']))['answers']),1)
        self.assertEqual(self.good(self.confirm(self.owner,token)), {'status':'invalid'})
        self.assertEqual([kind for _,kind,_ in self.sent], ['verify','welcome'])
        self.assertEqual(self.saved_link('register')['payload'], {})
        with closing(self.client()) as duplicate:
            self.good(self.signup(duplicate))
        self.assertEqual(len(self.sent),2)

    def test_parallel_registration_and_resend_replace_only_one_pending_link(self):
        boundary = Barrier(2)
        clients=[self.stack.enter_context(self.client()) for _ in range(2)]

        def register(client):
            boundary.wait()
            return self.signup(client).status_code

        with ThreadPoolExecutor(2) as workers:
            self.assertEqual(list(workers.map(register, clients)), [200,200])
        self.assertEqual(len(self.sent),1)
        original, = [client for client in clients if client.cookies.get(REGISTRATION_COOKIE)]
        first = self.sent[-1][2]
        self.good(self.call(original,'/email/resend',{'email':self.email}))
        self.assertEqual(len(self.sent),1)
        self.set_age('register')
        self.good(self.call(self.owner,'/email/resend',{'email':self.email}))
        self.assertEqual(len(self.sent),1)
        self.good(self.call(original,'/email/resend',{'email':self.email}))
        second = self.sent[-1][2]
        self.assertNotEqual(first,second)
        self.assertEqual(self.good(self.confirm(original,first)), {'status':'invalid'})
        self.set_age('register',expired=True)
        self.assertEqual(self.good(self.confirm(original,second)), {'status':'expired'})

    def test_missing_browser_cookie_or_an_active_account_never_finishes_registration(self):
        self.good(self.signup())
        token=self.sent[-1][2]
        with closing(self.client()) as guest:
            guest.cookies.update(self.owner.cookies)
            for cookie in list(guest.cookies.jar):
                if cookie.name==REGISTRATION_COOKIE:
                    guest.cookies.delete(cookie.name,cookie.domain,cookie.path)
            self.assertEqual(self.good(self.confirm(guest,token)),{'status':'original_browser_required'})
        with closing(self.client()) as signed_in:
            email=f'other-{uuid4().hex}@test.invalid'
            self.good(self.signup(signed_in,email=email))
            self.good(self.confirm(signed_in,self.sent[-1][2]))
            account=self.info(signed_in)['id']
            self.assertEqual(self.good(self.confirm(signed_in,token)),{'status':'account_open'})
            self.assertEqual(self.info(signed_in)['id'],account)
        self.assertIsNone(self.saved_link('register')['consumed_at'])
        self.assertEqual(self.good(self.confirm(self.owner,token)),{'status':'signed_in'})

    def test_recovery_is_neutral_and_revokes_web_and_android_sessions(self):
        self.good(self.signup(phone=''))
        self.good(self.confirm(self.owner,self.sent[-1][2]))
        web=self.owner
        with closing(self.client()) as android, closing(self.client()) as recovery:
            android.headers['User-Agent'] = 'Mozilla/5.0 (Linux; Android 15) Chrome/140.0 Mobile'
            self.good(self.login(android,self.email))
            old_owner = self.info(web)['id']
            expected = {'status':'requested','message':NEUTRAL}
            self.assertEqual(self.good(self.call(recovery,'/email/recover',{'email':'nobody@test.invalid'})),expected)
            self.assertEqual(len(self.sent),2)
            self.assertEqual(self.good(self.call(recovery,'/email/recover',{'email':self.email})),expected)
            token = self.sent[-1][2]
            self.assertEqual(self.saved_link('recover')['lifetime'].total_seconds(),1800)
            changed = 'password1'
            body = {'token':token, 'password':changed,'confirmation':changed}
            self.assertEqual(self.good(self.call(recovery,'/email/reset',body)),{'status':'changed'})
            self.assertEqual(self.good(self.call(recovery,'/email/reset',body)),{'status':'invalid'})
            self.assertFalse(self.info(web)['authenticated'])
            self.assertFalse(self.info(android)['authenticated'])
            self.assertEqual(self.login(recovery,self.email).status_code,401)
            self.good(self.login(recovery,self.email,changed))
            self.assertEqual(self.info(recovery)['id'],old_owner)
        self.assertEqual([kind for _,kind,_ in self.sent], ['verify','welcome','recover','changed'])

    def test_recovery_excludes_legacy_unproven_and_profile_keeps_phone_only(self):
        self.good(self.signup())
        self.good(self.confirm(self.owner,self.sent[-1][2]))
        with accounts.connect(write=True) as conn:
            conn.execute('DELETE FROM account_email_proof WHERE address=%s',(self.email,))
        with closing(self.client()) as recovery:
            self.good(self.call(recovery,'/email/recover',{'email':self.email}))
        self.assertEqual(len(self.sent),2)
        self.assertEqual(self.good(self.owner.get('/api/account/email/legacy')),{'eligible':True,'verified':False})
        self.assertEqual(self.call(self.owner,'/email/change-password').status_code,403)
        self.assertEqual(len(self.sent),2)
        self.assertEqual(self.call(self.owner,'/email/legacy').status_code,403)
        self.good(self.call(self.owner,'/confirm/password',{'password':self.password}))
        self.assertEqual(self.good(self.call(self.owner,'/email/legacy')),{'status':'accepted'})
        with closing(self.client()) as recipient:
            token=self.sent[-1][2]
            self.assertEqual(self.good(self.confirm(recipient,token)),{'status':'legacy_confirmation_required'})
            self.assertEqual(self.good(self.confirm(recipient,token,confirm_legacy=True)),{'status':'verified'})
        self.assertEqual(self.call(self.owner,'/profile',{'first_name':'Інше'},method='PATCH').status_code,403)
        self.assertEqual(self.call(self.owner,'/profile',{'email':'other@test.invalid'},method='PATCH').status_code,422)
        self.good(self.call(self.owner,'/profile',{'phone':'+380631000098'},method='PATCH'))
        self.assertEqual(self.info(self.owner)['phone'],'+380631000098')

    def test_signed_in_password_change_reuses_recovery_proof_and_limits(self):
        path='/email/change-password'
        with closing(self.client()) as guest:
            self.assertEqual(self.call(guest,path).status_code,401)
        self.good(self.signup())
        self.good(self.confirm(self.owner,self.sent[-1][2]))
        with closing(self.client()) as other:
            self.good(self.login(other,self.email))
            self.assertEqual(self.owner.post('/api/account'+path).status_code,403)
            before=self.info(self.owner)
            self.assertFalse(before['recent_confirmation'])
            result=self.good(self.call(self.owner,path,{'email':'another@test.invalid'}))
            self.assertEqual(result,{'status':'accepted','resend_after':60})
            self.assertEqual(self.sent[-1][:2],(self.email,'recover'))
            first_token=self.sent[-1][2]
            self.assertEqual(self.call(self.owner,path).status_code,429)
            self.set_age('recover')
            self.good(self.call(self.owner,path))
            new_token=self.sent[-1][2]
            self.assertNotEqual(first_token,new_token)
            self.assertEqual(self.saved_link('recover')['lifetime'].total_seconds(),1800)
            self.assertEqual(self.info(self.owner)['id'],before['id'])
            self.assertTrue(self.info(other)['authenticated'])
            changed='new-password1'
            fields={'password':changed,'confirmation':changed}
            self.assertEqual(self.good(self.call(self.owner,'/email/reset',{'token':first_token,**fields})),{'status':'invalid'})
            self.assertEqual(self.good(self.call(self.owner,'/email/reset',{'token':new_token,**fields})),{'status':'changed'})
            self.assertFalse(self.info(self.owner)['authenticated'])
            self.assertFalse(self.info(other)['authenticated'])
            self.assertEqual(self.good(self.call(self.owner,'/email/reset',{'token':new_token,**fields})),{'status':'invalid'})
            self.good(self.login(self.owner,self.email,changed))
            self.assertEqual(self.info(self.owner)['id'],before['id'])

    def test_provider_outage_and_quota_never_report_delivery(self):
        self.mail.side_effect = auth_mail.MailUnavailable
        self.assertEqual(self.good(self.signup()),{'status':'requested'})
        self.assertIsNotNone(self.saved_link('register'))
        self.set_age('register')
        self.quota.side_effect = auth_mail.MailQuotaExceeded
        self.good(self.call(self.owner,'/email/resend',{'email':self.email}))
        self.assertEqual(self.mail.call_count,1)
        self.assertEqual(self.good(self.signup()),{'status':'requested'})
        self.assertEqual(self.mail.call_count,1)

    def test_validation_requires_current_terms_and_a_digit(self):
        self.assertEqual(self.signup(terms_version='outdated').status_code,422)
        self.assertEqual(self.signup(password='short',confirmation='short').status_code,422)
        self.assertEqual(self.signup(password='без цифр',confirmation='без цифр').status_code,422)
        self.assertEqual(self.sent,[])

    def test_password_length_boundaries_for_registration_and_reset(self):
        minimum='12345678'
        self.assertEqual(self.signup(password=minimum[:7],confirmation=minimum[:7]).status_code,422)
        self.assertEqual(self.signup(password='Ї'*128+'1',confirmation='Ї'*128+'1').status_code,422)
        self.good(self.signup(password=minimum,confirmation=minimum))
        self.good(self.confirm(self.owner,self.sent[-1][2]))
        self.good(self.call(self.owner,'/logout'))
        self.good(self.call(self.owner,'/email/recover',{'email':self.email}))
        token=self.sent[-1][2]
        for invalid in ('ї'*6+'1','ї'*128+'1','ї'*8,' '*8):
            self.assertEqual(self.call(self.owner,'/email/reset',{'token':token,'password':invalid,
                                                                 'confirmation':invalid}).status_code,422)
        maximum='Ї'*126+' 1'
        self.assertEqual(self.good(self.call(self.owner,'/email/reset',{'token':token,'password':maximum,
                                                                        'confirmation':maximum})),{'status':'changed'})
        self.good(self.login(self.owner,self.email,maximum))

    def test_school_code_survives_expiry_resend_and_competing_confirmations(self):
        with closing(self.client()) as operator:
            actor_email=f'issuer-{uuid4().hex}@test.invalid'
            self.good(self.signup(operator,email=actor_email))
            self.good(self.confirm(operator,self.sent[-1][2]))
            actor=self.info(operator)['id']
        with accounts.connect(write=True) as conn,conn.transaction():
            number=conn.execute('INSERT INTO school_student(created_by) VALUES(%s) RETURNING number',(actor,)).fetchone()['number']
            code=issue_secret(conn,self.config,actor,number,'')['code']

        self.good(self.signup(school_code=code))
        self.set_age('register',expired=True)
        self.assertEqual(self.good(self.confirm(self.owner,self.sent[-1][2])),{'status':'expired'})
        self.good(self.call(self.owner,'/email/resend',{'email':self.email}))
        self.assertEqual(self.sent[-1][:2],(self.email,'verify'))
        self.good(self.signup(school_code=code))
        previous=self.sent[-1][2]
        self.set_age('register')
        self.good(self.call(self.owner,'/email/resend',{'email':self.email}))
        current=self.sent[-1][2]
        self.assertNotEqual(previous,current)
        rival_email=f'rival-{uuid4().hex}@test.invalid'
        with closing(self.client()) as rival:
            self.good(self.signup(rival,email=rival_email,school_code=code))
            rival_token=self.sent[-1][2]
            with accounts.connect() as conn:
                self.assertIsNone(conn.execute('SELECT redeemed_by FROM school_activation_code WHERE student_number=%s',
                                               (number,)).fetchone()['redeemed_by'])
            boundary=Barrier(2)

            def confirm(pair):
                client,token=pair
                boundary.wait()
                return self.confirm(client,token)

            clients=((self.owner,current),(rival,rival_token))
            emails=(self.email,rival_email)
            with ThreadPoolExecutor(2) as pool:
                results=list(pool.map(confirm,clients))
            self.assertEqual(sorted(result.status_code for result in results),[200,409])
            for (client,token),email,response in zip(clients,emails,results):
                won=response.status_code==200
                if not won:
                    self.assertEqual(response.json()['detail']['code'],'school_code_unavailable')
                    self.assertFalse(self.info(client)['authenticated'])
                    self.assertEqual(self.good(self.confirm(client,token,without_school_code=True)),{'status':'signed_in'})
                self.assertEqual(self.info(client)['email'],email)
                self.assertEqual(self.info(client)['school_access'],won)
        with closing(self.client()) as other:
            unavailable=self.signup(other,email=f'used-{uuid4().hex}@test.invalid',school_code=code)
            self.assertEqual(unavailable.status_code,422)
            self.assertEqual(unavailable.json()['fields']['school_code'],unavailable.json()['detail'])


class ResendTransportTests(unittest.TestCase):
    def test_verify_and_recovery_reminders_are_separate_messages_with_the_action_first(self):
        for kind in ('verify','recover'):
            issued=datetime(2026,12,4,12,14,tzinfo=timezone.utc)
            first=auth_mail.render('https://pdr.karaiuz.app',kind,'sample',requested_at=issued)
            reminder=auth_mail.render('https://pdr.karaiuz.app',kind,'sample',requested_at=issued+timedelta(minutes=1))
            self.assertNotEqual(first['subject'],reminder['subject'])
            self.assertIn('/email/link?email-link=1#email-',first['text'])
            self.assertLess(first['html'].index('href='),first['html'].index('Час запиту'))

    def test_four_templates_and_retry_use_valid_utf8_and_stable_idempotency_key(self):
        config = accounts.settings().model_copy(update={
            'resend_from_email':'noreply@karaiuz.app', 'resend_api_key':SecretStr('mock-key'),
            'public_base_url':'https://pdr.karaiuz.app',
        })
        for kind,(subject,*_) in auth_mail.COPY.items():
            with self.subTest(kind=kind), patch('backend.app.auth_mail.urlopen', side_effect=[
                HTTPError('https://api.resend.com/emails',503,'unavailable',{},None),
                io.BytesIO(json.dumps({'id':str(uuid4())}).encode('ascii')),
            ]) as send:
                payload = auth_mail.render(config.public_base_url,kind,'sample')
                payload['subject'] = '[Перевірка] '+subject
                auth_mail.send_message(config,'control@test.invalid',kind,'same-id',payload)
                first, retry = [call.args[0] for call in send.call_args_list]
                self.assertEqual(first.get_header('Idempotency-key'),retry.get_header('Idempotency-key'))
                self.assertEqual(first.data,retry.data)
                self.assertIn('charset=utf-8',first.get_header('Content-type'))
                self.assertTrue(first.data.isascii())
                data = json.loads(first.data.decode('utf-8',errors='strict'))
                self.assertEqual(data['from'],'Тести ПДР України <noreply@karaiuz.app>')
                self.assertEqual(data['subject'],'[Перевірка] '+subject)
                self.assertIn(subject,data['html'])
                self.assertIn(subject,data['text'])
