"""Provider adapters use real cryptographic verification without live credentials."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import HTTPException
from fastapi.testclient import TestClient
from google.auth import crypt, jwt
from pydantic import SecretStr

from backend.app.account_providers import deliver, exchange_google
from backend.app.config import Settings
from backend.app.main import create_app


class ProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_key = key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption())
        now = datetime.now(timezone.utc)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'isolated provider verifier')])
        certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                       .serial_number(1).not_valid_before(now-timedelta(hours=1)).not_valid_after(now+timedelta(hours=1))
                       .sign(key,hashes.SHA256()))
        cls.signer = crypt.RSASigner.from_string(private_key,key_id='isolated')
        cls.other_signer = crypt.RSASigner(rsa.generate_private_key(public_exponent=65537,key_size=2048),'isolated')
        cls.certs = {'isolated':certificate.public_bytes(serialization.Encoding.PEM).decode('ascii')}

    def setUp(self):
        self.settings = Settings(_env_file=None,google_client_id='verified-client',google_client_secret=SecretStr('synthetic'),
                                 smtp_host='smtp.test.invalid',smtp_from='sender@test.invalid',smtp_user='mailer',
                                 smtp_password=SecretStr('synthetic'),sms_sid='AC'+'b'*32,sms_token=SecretStr('test-sms-token'),
                                 sms_from='+12025550199')

    def test_signed_google_token_audience_issuer_nonce_and_expiration(self):
        now = int(datetime.now(timezone.utc).timestamp())
        claims = {'aud':'verified-client','iss':'https://accounts.google.com','iat':now-5,
                  'exp':now+60,'sub':'verified-subject','nonce':'verified-nonce'}

        @contextmanager
        def serve_token(fields,signer=None):
            token = jwt.encode(signer or self.signer,{**claims,**fields}).decode('ascii')
            exchange = BytesIO(json.dumps({'id_token':token}).encode())
            certs = SimpleNamespace(status=200,data=json.dumps(self.certs).encode())
            with patch('backend.app.account_providers.urlopen',return_value=exchange) as remote, \
                 patch('google.auth.transport.requests.Request',return_value=lambda *args,**kwargs:certs):
                yield remote

        with serve_token({}) as remote:
            payload = exchange_google(self.settings,'authorization-code','proof','verified-nonce')
            self.assertEqual(payload['sub'],'verified-subject')
            request = remote.call_args.args[0]
            self.assertEqual(request.full_url,'https://oauth2.googleapis.com/token')
            self.assertEqual(parse_qs(request.data.decode())['code_verifier'],['proof'])
        invalid = ({'aud':'other-client'},{'iss':'https://other.invalid'}, {'exp':now-1},{'nonce':'other-nonce'})
        for fields in invalid:
            with self.subTest(fields=fields), serve_token(fields), self.assertRaises(HTTPException) as error:
                exchange_google(self.settings,'authorization-code','proof','verified-nonce')
            self.assertEqual(error.exception.status_code,401)
        with serve_token({},self.other_signer), self.assertRaises(HTTPException) as error:
            exchange_google(self.settings,'authorization-code','proof','verified-nonce')
        self.assertEqual(error.exception.status_code,401)

    def test_email_uses_starttls_before_credentials(self):
        with patch('backend.app.account_providers.smtplib.SMTP') as smtp:
            deliver(self.settings,'email','learner@test.invalid','12345678')
        calls = [item[0] for item in smtp.return_value.method_calls]
        self.assertLess(calls.index('starttls'),calls.index('login'))
        message = smtp.return_value.send_message.call_args.args[0]
        self.assertEqual(message['To'],'learner@test.invalid')
        self.assertIn('12345678',message.get_content())

    def test_loopback_smtp_is_opt_in_without_tls_or_credentials(self):
        settings = self.settings.model_copy(update={
            'accounts_enabled':True,'smtp_local_test':True,'smtp_host':'127.0.0.1','smtp_port':1025,
            'smtp_user':'','smtp_password':None,
        })
        with patch('backend.app.account_providers.smtplib.SMTP') as smtp:
            deliver(settings,'email','learner@test.invalid','12345678')
        smtp.assert_called_once_with('127.0.0.1',1025,timeout=8)
        smtp.return_value.starttls.assert_not_called()
        smtp.return_value.login.assert_not_called()
        smtp.return_value.send_message.assert_called_once()
        for update in ({'public_mode':True},{'smtp_host':'mail.test.invalid'}, {'smtp_user':'mailer'},
                       {'allowed_origins':['https://pdr.test.invalid']}, {'public_origin':'https://pdr.test.invalid'}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                create_app(settings.model_copy(update=update))

        app = create_app(settings,repository=object())
        with TestClient(app,base_url='http://127.0.0.1:8000',client=('192.0.2.1',48000)) as client:
            self.assertEqual(client.get('/api/account/methods').status_code,403)

    def test_sms_uses_configured_service_and_requires_created_response(self):
        with patch('backend.app.account_providers.urlopen') as urlopen:
            urlopen.return_value.__enter__.return_value.status=201
            deliver(self.settings,'phone','+12025550198','12345678')
            request=urlopen.call_args.args[0]
            self.assertEqual(request.full_url,f'https://api.twilio.com/2010-04-01/Accounts/{self.settings.sms_sid}/Messages.json')
            self.assertEqual(parse_qs(request.data.decode())['To'],['+12025550198'])
            self.assertTrue(request.get_header('Authorization').startswith('Basic '))
            urlopen.return_value.__enter__.return_value.status=500
            with self.assertRaises(HTTPException) as error:
                deliver(self.settings,'phone','+12025550198','12345678')
            self.assertEqual(error.exception.status_code,503)

    def test_public_mode_requires_https_secure_cookies_and_independent_secrets(self):
        good = {'public_mode':True,'accounts_enabled':True,'cookie_secure':True,
                'public_origin':'https://pdr.test.invalid','allowed_origins':['https://pdr.test.invalid'],
                'auth_secret':SecretStr('a'*40),'school_code_secret':SecretStr('b'*40)}
        self.assertIsNotNone(create_app(self.settings.model_copy(update=good)))
        for update in ({'accounts_enabled':False},{'cookie_secure':False},{'public_origin':'http://pdr.test.invalid'},
                       {'auth_secret':SecretStr('b'*40)}, {'allowed_origins':[]},
                       {'allowed_origins':['https://pdr.test.invalid','http://localhost:5173']}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                create_app(self.settings.model_copy(update={**good,**update}))

    def test_public_mode_hides_schema_requires_https_and_checks_host(self):
        settings=self.settings.model_copy(update={
            'public_mode':True,'accounts_enabled':True,'cookie_secure':True,
            'public_origin':'https://pdr.test.invalid','allowed_origins':['https://pdr.test.invalid'],
            'auth_secret':SecretStr('a'*40),'school_code_secret':SecretStr('b'*40),
        })
        app=create_app(settings,repository=SimpleNamespace(health=lambda:None))
        with TestClient(app,base_url='https://pdr.test.invalid') as client:
            for path in ('/docs','/redoc','/openapi.json'):
                self.assertEqual(client.get(path).status_code,404)
            self.assertEqual(client.get('/api/health').json(),{'status':'ok','database':'ok'})
            self.assertEqual(client.get('http://pdr.test.invalid/api/session').status_code,400)
            self.assertEqual(client.get('http://pdr.test.invalid/api/health').status_code,200)
            self.assertEqual(client.get('https://other.test.invalid/api/health').status_code,400)
