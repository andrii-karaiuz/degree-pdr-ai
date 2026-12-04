"""Shared UA phone cases and real account routes in the named isolated database."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from pydantic import ValidationError

from backend.app.account_profile import ProfileWrite
from backend.app.phone import normalize_phone
from backend.tests import test_accounts as fixture
from backend.tests import test_account_cabinet as cabinet_fixture
from author_notes_isolated import connect

CASES = json.loads((Path(__file__).resolve().parents[2]/'shared/ukrainian-phone-cases.json').read_text(encoding='utf-8'))


class PhoneRules(unittest.TestCase):
    def test_shared_formats_normalize_before_profile_length_validation(self):
        for raw, expected in CASES['valid']:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_phone(raw),expected)
                self.assertEqual(ProfileWrite(first_name='',last_name='',phone=raw).phone,expected)

    def test_shared_invalid_numbers_and_optional_empty(self):
        for raw in CASES['invalid']:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):normalize_phone(raw)
                with self.assertRaises(ValidationError):ProfileWrite(first_name='',last_name='',phone=raw)
        self.assertEqual(normalize_phone('  ',optional=True),'')
        with self.assertRaises(ValueError):normalize_phone('')


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class PhoneAccounts(unittest.TestCase):
    setUpClass=classmethod(fixture.AccountTests.setUpClass.__func__)
    setUp=fixture.AccountTests.setUp
    for _helper in ('deliver','client','csrf','call','good','start_otp','verify','register','login','info','admin','confirm','issue'):
        locals()[_helper]=getattr(fixture.AccountTests,_helper)
    answer_questions=cabinet_fixture.AccountCabinetTests.answer_questions
    statistics=cabinet_fixture.AccountCabinetTests.statistics

    def number(self):return f'+38068{uuid4().int%10_000_000:07d}'

    def link(self,client,number):
        self.confirm(client)
        challenge=self.start_otp(client,number,'link','phone')
        self.good(self.verify(client,challenge,self.sent['phone',number]))

    def devices(self,identity):
        with connect() as c:
            return c.execute('SELECT id,device_sha256,slot,trusted_since FROM account_device WHERE account_id=%s ORDER BY id',
                             (identity,)).fetchall()

    def test_profile_normalization_specific_errors_and_unavailable_sms(self):
        self.register(self.owner)
        for raw,expected in CASES['valid']:
            saved=self.good(self.call(self.owner,'/profile',{'first_name':'Марія','last_name':'Коваль','phone':raw},method='PATCH'))
            self.assertEqual(saved['phone'],expected)
            self.assertFalse(saved['phone_verified'])
        for raw in CASES['invalid']:
            response=self.call(self.owner,'/profile',{'first_name':'Марія','last_name':'Коваль','phone':raw},method='PATCH')
            self.assertEqual(response.status_code,422,response.text)
            self.assertIn('phone',response.json()['fields'])
            self.assertNotIn('Перевірте формат введених даних',response.text)
        other_field=self.call(self.owner,'/profile',{'first_name':'Марія','last_name':'Коваль','phone':'+380681953488','nickname':'ab'},method='PATCH')
        self.assertEqual(other_field.status_code,422)
        self.assertIn('nickname',other_field.json()['fields'])
        self.assertNotIn('phone',other_field.json()['fields'])
        self.confirm(self.owner)
        number=self.number()
        with patch('backend.app.account_providers.configured',return_value=False):
            response=self.call(self.owner,'/challenge',{'purpose':'link','channel':'phone','destination':number})
        self.assertEqual(response.status_code,503)
        self.assertNotIn(('phone',number),self.sent)
        self.assertFalse(self.info(self.owner)['phone_verified'])
        self.assertEqual(self.login(self.client(),number).status_code,401)

    def test_sms_replace_phone_password_login_preserves_account_progress_pro_and_devices(self):
        email=self.register(self.owner)
        identity=self.info(self.owner)['id']
        admin=self.admin();issued=self.issue(admin,full_name='Ізольована перевірка телефону')
        self.good(self.call(self.owner,'/activate',{'code':issued['code']}))
        self.answer_questions(self.owner)
        before=self.statistics(self.owner)
        access={key:self.info(self.owner)[key] for key in ('id','school_access','school_until')}
        second=self.client()
        self.good(self.login(second,email))
        trusted=self.devices(identity)
        self.assertEqual(len(trusted),2)
        old=self.number();new=self.number()
        self.confirm(self.owner)
        request=self.start_otp(self.owner,old,'link','phone')
        self.assertFalse(self.info(self.owner)['phone_verified'])
        wrong=f'{(int(self.sent["phone",old])+1)%100000000:08d}'
        self.assertEqual(self.verify(self.owner,request,wrong).status_code,401)
        self.assertFalse(self.info(self.owner)['phone_verified'])
        self.good(self.verify(self.owner,request,self.sent['phone',old]))
        self.assertTrue(self.info(self.owner)['phone_verified'])
        self.assertEqual(self.devices(identity),trusted)
        # Contact replacement retains trusted slots; existing session revocation still applies.
        self.assertEqual(second.get('/api/me/preferences').status_code,401)
        self.good(self.login(second,old[3:]))
        self.assertEqual(self.info(second)['id'],identity)
        self.assertEqual(self.devices(identity),trusted)
        self.good(self.call(self.owner,'/logout'))
        self.good(self.login(self.owner,old[3:]))  # local 0XXXXXXXXX
        self.assertEqual(self.info(self.owner)['id'],identity)
        self.confirm(self.owner)
        request=self.start_otp(self.owner,new,'link','phone')
        self.assertEqual(self.info(self.owner)['phone'],old)
        self.assertEqual(self.login(self.client(),new).status_code,401)
        self.good(self.call(self.owner,'/logout'))
        self.good(self.login(self.owner,old[1:]))
        # Re-login rotates session proof: the old challenge cannot be reused.
        self.assertEqual(self.verify(self.owner,request,self.sent['phone',new]).status_code,401)
        self.confirm(self.owner)
        request=self.start_otp(self.owner,new,'link','phone')
        self.good(self.verify(self.owner,request,self.sent['phone',new]))
        self.assertEqual(self.info(self.owner)['phone'],new)
        self.assertEqual(self.login(self.client(),old).status_code,401)
        self.good(self.call(self.owner,'/logout'))
        self.good(self.login(self.owner,new))
        self.good(self.call(self.owner,'/logout'))
        self.good(self.login(self.owner,email))
        self.assertEqual(self.statistics(self.owner),before)
        self.assertEqual({key:self.info(self.owner)[key] for key in access},access)
        self.assertEqual(self.devices(identity),trusted)

    def test_duplicate_verified_number_cannot_move_between_accounts_even_after_code_sent(self):
        self.register(self.owner);other=self.client();self.register(other)
        number=self.number()
        self.confirm(other)
        pending=self.start_otp(other,number,'link','phone')
        pending_code=self.sent['phone',number]
        self.link(self.owner,number)
        rejected=self.verify(other,pending,pending_code)
        self.assertEqual(rejected.status_code,409,rejected.text)
        self.assertIn('іншому акаунті',rejected.json()['detail'])
        self.assertFalse(self.info(other)['phone_verified'])
        self.assertEqual(self.info(self.owner)['phone'],number)
        response=self.call(other,'/challenge',{'purpose':'link','channel':'phone','destination':number})
        self.assertEqual(response.status_code,409)
        with connect() as c:
            self.assertEqual(c.execute("SELECT count(*) AS n FROM account_identity WHERE provider='phone' AND subject=%s",(number,)).fetchone()['n'],1)

    def test_verified_phone_password_login_works_without_sms_provider(self):
        self.register(self.owner)
        identity=self.info(self.owner)['id'];number=self.number()
        self.link(self.owner,number)
        self.good(self.call(self.owner,'/logout'))
        with patch('backend.app.account_providers.configured',return_value=False):
            self.good(self.login(self.owner,number[3:]))
        self.assertEqual(self.info(self.owner)['id'],identity)
