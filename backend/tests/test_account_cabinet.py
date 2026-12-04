"""Cabinet privacy and lifecycle checks use only the named isolated PostgreSQL."""
import os
import unittest
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from unittest.mock import patch

from backend.tests import test_accounts as account_fixture
from backend.app.name_moderation import normalize, review_name
from manage_account_admin import update_role, update_test_status
from author_notes_isolated import connect


class PublicNames(unittest.TestCase):
    def test_private_values_are_invalid_for_public_names_or_nicknames(self):
        self.assertEqual(normalize('  Марія  Олена  '), 'Марія Олена')
        for field in ('first_name','last_name','middle_name','nickname'):
            for value in ('person@example.test','+380000000000',str(uuid4()),'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'):
                with self.subTest(field=field):
                    self.assertEqual(review_name(value,field).status,'rejected')


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1', 'Named isolated PostgreSQL only')
class AccountCabinetTests(unittest.TestCase):
    # Reuse the existing synthetic account fixture without inheriting its test methods.
    setUpClass = classmethod(account_fixture.AccountTests.setUpClass.__func__)
    setUp = account_fixture.AccountTests.setUp
    for _helper in ('deliver','client','csrf','call','good','start_otp','verify','register','login','info','admin','confirm','issue'):
        locals()[_helper] = getattr(account_fixture.AccountTests, _helper)

    def learner(self, client):
        self.register(client)
        identity=self.info(client)['id']
        nickname='Road'+uuid4().hex.translate(str.maketrans('0123456789abcdef','abcdefghijklmnop'))[:10]
        self.good(self.call(client,'/profile',{'first_name':'Марія','last_name':'Коваль','nickname':nickname},method='PATCH'))
        # This fixture runs in a test environment. Explicitly admit just this synthetic account for public ranking assertions.
        with connect(write=True) as c:c.execute('UPDATE learner_account SET is_test=false WHERE id=%s',(identity,))
        def restore_test_marker():
            with connect(write=True) as c:c.execute('UPDATE learner_account SET is_test=true WHERE id=%s',(identity,))
        self.addCleanup(restore_test_marker)
        return identity,nickname

    def answer_questions(self, client, amount=2, source_keys=None):
        with connect() as c:
            rows=c.execute('SELECT id FROM practice_question WHERE source_key=ANY(%s) ORDER BY id LIMIT %s',
                           (source_keys or ['1:1','1:2'],amount)).fetchall()
        ids=[row['id'] for row in rows]
        headers=self.csrf(client)
        run=self.good(client.post('/api/runs',headers=headers,json={
            'request_id':str(uuid4()),'question_ids':ids,'size':len(ids),'categories':['B'],'selection_filter':'all'}))
        for question in run['questions']:
            self.good(client.post('/api/answers',headers=headers,json={
                'run_id':run['id'],'attempt_id':str(uuid4()),'question_id':question['id'],'selected_ordinal':1}))
        self.good(client.post('/api/runs/'+run['id']+'/finish',headers=headers))
        with connect(write=True) as c:c.execute("UPDATE learning_run SET analytics_origin='learner' WHERE id=%s",(run['id'],))
        with connect(write=True) as c:c.execute('SELECT sync_account_rating(%s)',(self.info(client)['id'],))

    def ranking(self):
        result=self.owner.get('/api/account/leaderboard?limit=100')
        self.assertEqual(result.headers['cache-control'],'no-store')
        data=self.good(result)
        for row in data['items']:self.assertEqual(set(row),{'position','display_name','answered_unique','points'})
        return data['items']

    def statistics(self, client):return self.good(client.get('/api/me/statistics?categories=B'))

    def test_default_visibility_immediate_opt_out_restore_and_unique_count(self):
        identity,nickname=self.learner(self.owner)
        self.assertTrue(self.info(self.owner)['leaderboard_visible'])
        self.answer_questions(self.owner)
        self.answer_questions(self.owner,1)
        before=self.statistics(self.owner)
        self.assertEqual(before['overall']['answered_unique'],2)
        own=next(row for row in self.ranking() if row['display_name']==nickname)
        self.assertEqual(own['answered_unique'],2)
        self.assertNotIn(identity,str(self.ranking()))
        self.assertNotIn(self.info(self.owner)['login'],str(self.ranking()))
        self.good(self.call(self.owner,'/leaderboard-visibility',{'leaderboard_visible':False},method='PATCH'))
        self.assertFalse(any(row['display_name']==nickname for row in self.ranking()))
        self.assertEqual(self.statistics(self.owner),before)
        other=self.client();self.good(self.login(other,self.info(self.owner)['email']))
        self.assertFalse(self.info(other)['leaderboard_visible'])
        self.answer_questions(self.owner,1,source_keys=['1:3'])
        self.good(self.call(other,'/leaderboard-visibility',{'leaderboard_visible':True},method='PATCH'))
        self.assertEqual(next(row for row in self.ranking() if row['display_name']==nickname)['answered_unique'],3)
        self.assertEqual(self.statistics(self.owner)['overall']['correct_answers']+self.statistics(self.owner)['overall']['incorrect_answers'],4)

    def test_nickname_only_ranking_creation_edit_validation_and_profile_preservation(self):
        identity,original=self.learner(self.owner);self.answer_questions(self.owner)
        before=self.statistics(self.owner)
        with connect(write=True) as c:c.execute("UPDATE learner_account SET nickname='' WHERE id=%s",(identity,))
        self.assertFalse(any(row['display_name'] in (original,'Марія Коваль',self.info(self.owner)['email']) for row in self.ranking()))
        self.assertEqual(self.good(self.call(self.owner,'/leaderboard-nickname',{'nickname':''},method='PATCH')),{'nickname':''})
        for invalid in ('ab','Abc','Abcdefghijklmnopqrstu','  ','RoadUser1','Rоad','Ro_ad','Fuuck','Zallupa',
                        'Admin','Аdmіn','Адміністратор','Автошкола','Корпорація Автошкіл','auto-school','<script>alert(1)</script>','name@example.test','+380501234567',str(uuid4())):
            response=self.call(self.owner,'/leaderboard-nickname',{'nickname':invalid},method='PATCH')
            self.assertEqual(response.status_code,422,(invalid,response.text))
            self.assertIn('nickname',response.json()['fields'])
        self.good(self.call(self.owner,'/leaderboard-nickname',{'nickname':original},method='PATCH'))
        self.assertTrue(any(row['display_name']==original for row in self.ranking()))
        replacement='Abcdefghijklmnopqrst'
        self.good(self.call(self.owner,'/leaderboard-nickname',{'nickname':replacement},method='PATCH'))
        self.assertFalse(any(row['display_name']==original for row in self.ranking()))
        self.assertTrue(any(row['display_name']==replacement for row in self.ranking()))
        self.good(self.call(self.owner,'/profile',{'first_name':'Олена','last_name':'Бондар'},method='PATCH'))
        self.assertEqual(self.info(self.owner)['nickname'],replacement)
        self.assertEqual(self.statistics(self.owner),before)
        self.assertEqual(self.owner.patch('/api/account/leaderboard-nickname',json={'nickname':'RoadUser'}).status_code,403)
        self.assertEqual(self.call(self.client(),'/leaderboard-nickname',{'nickname':'RoadUser'},method='PATCH').status_code,401)

    def test_explicit_public_name_hidden_and_missing_nickname(self):
        _,nickname=self.learner(self.owner);self.answer_questions(self.owner)
        original=self.statistics(self.owner)
        unique_name='Леся'+uuid4().hex.translate(str.maketrans('0123456789abcdef','абвгдеєжзиіїйклм'))[:10]
        profile={'first_name':unique_name,'last_name':'Коваль','middle_name':'Олегівна'}
        display=f'{unique_name} Коваль'
        self.good(self.call(self.owner,'/profile',profile,method='PATCH'))
        for mode,expected in [('nickname',nickname),('name',display),('hidden',None)]:
            self.good(self.call(self.owner,'/leaderboard-mode',{'leaderboard_mode':mode},method='PATCH'))
            self.assertEqual(self.info(self.owner)['leaderboard_mode'],mode)
            names={row['display_name'] for row in self.ranking()}
            self.assertEqual(names.intersection({nickname,display}),{expected} if expected else set())
            self.assertNotIn('Олегівна',str(self.ranking()))
        self.good(self.call(self.owner,'/profile',{**profile,'nickname':''},method='PATCH'))
        self.good(self.call(self.owner,'/leaderboard-mode',{'leaderboard_mode':'nickname'},method='PATCH'))
        self.assertFalse(any(r['display_name'] in (nickname,display) for r in self.ranking()))
        self.assertEqual(self.statistics(self.owner),original)
        self.assertEqual(self.call(self.owner,'/leaderboard-mode',{'leaderboard_mode':'invalid'},method='PATCH').status_code,422)

    def test_admin_test_and_unauthenticated_accounts_cannot_join_or_forge_settings(self):
        identity,nickname=self.learner(self.owner);self.answer_questions(self.owner)
        with connect(write=True) as c:
            self.assertTrue(update_test_status(c,identity,True))
            self.assertFalse(update_test_status(c,identity,True))
        self.assertFalse(any(row['display_name']==nickname for row in self.ranking()))
        self.good(self.call(self.owner,'/leaderboard-visibility',{'leaderboard_visible':True},method='PATCH'))
        self.assertFalse(any(row['display_name']==nickname for row in self.ranking()))
        with connect(write=True) as c:
            c.execute('UPDATE learner_account SET is_test=false WHERE id=%s',(identity,))
            update_role(c,identity,'admin')
        self.assertFalse(any(row['display_name']==nickname for row in self.ranking()))
        guest=self.client()
        self.assertEqual(self.call(guest,'/leaderboard-visibility',{'leaderboard_visible':True},method='PATCH').status_code,401)
        self.assertEqual(self.owner.patch('/api/account/leaderboard-visibility',json={'leaderboard_visible':False}).status_code,401)

    def test_strict_csrf_owner_only_profile_and_visibility(self):
        self.learner(self.owner)
        for value in ('true',1,None):
            self.assertEqual(self.call(self.owner,'/leaderboard-visibility',{'leaderboard_visible':value},method='PATCH').status_code,422)
        self.assertEqual(self.call(self.owner,'/leaderboard-visibility',{'leaderboard_visible':True,'is_test':False},method='PATCH').status_code,422)
        self.assertEqual(self.owner.patch('/api/account/leaderboard-visibility',json={'leaderboard_visible':False}).status_code,403)
        self.assertEqual(self.call(self.owner,'/profile',{'first_name':'Іван','last_name':'Коваль','role':'admin'},method='PATCH').status_code,422)
        self.assertEqual(self.call(self.owner,'/profile',{'first_name':'Іван','last_name':'Коваль','nickname':'private@example.test'},method='PATCH').status_code,422)

    def test_profile_edits_preserve_progress_pro_code_and_manual_buyer_name(self):
        identity,_=self.learner(self.owner);self.answer_questions(self.owner)
        admin=self.admin();issued=self.issue(admin,full_name='Покупець з журналу')
        self.good(self.call(self.owner,'/activate',{'code':issued['code']}))
        before=self.statistics(self.owner)
        data=self.good(self.call(self.owner,'/profile',{'first_name':'Іван','last_name':'Бондар','middle_name':'Олегович'},method='PATCH'))
        self.assertEqual((data['first_name'],data['last_name']),('Іван','Бондар'))
        self.assertTrue(data['school_access']);self.assertEqual(self.statistics(self.owner),before)
        with connect() as c:
            self.assertEqual(c.execute('SELECT full_name FROM school_student WHERE account_id=%s',(identity,)).fetchone()['full_name'],'Покупець з журналу')
            self.assertEqual(str(c.execute('SELECT redeemed_by FROM school_activation_code WHERE student_number=%s',(issued['number'],)).fetchone()['redeemed_by']),identity)

    def test_contact_changes_cannot_bypass_verification(self):
        self.learner(self.owner)
        change={'first_name':'Іван','last_name':'Бондар','phone':f'+38050{uuid4().int%10_000_000:07d}'}
        saved=self.good(self.call(self.owner,'/profile',change,method='PATCH'))
        self.assertFalse(saved['phone_verified']);self.assertEqual(saved['phone'],change['phone'])
        self.confirm(self.owner)
        target=f'+38067{uuid4().int%10_000_000:07d}';challenge=self.start_otp(self.owner,target,'link','phone')
        self.assertFalse(self.info(self.owner)['phone_verified'])
        self.good(self.verify(self.owner,challenge,self.sent['phone',target]))
        self.assertTrue(self.info(self.owner)['phone_verified']);self.assertEqual(self.info(self.owner)['phone'],target)
        self.assertEqual(self.call(self.owner,'/profile',change,method='PATCH').status_code,409)

    def test_deletion_needs_confirmation_after_prepare_revokes_sessions_and_retains_audit(self):
        identity,_=self.learner(self.owner);self.answer_questions(self.owner)
        admin=self.admin();issued=self.issue(admin,full_name='Покупець для обліку')
        self.good(self.call(self.owner,'/activate',{'code':issued['code']}))
        email=self.info(self.owner)['email'];other=self.client();self.good(self.login(other,email))
        self.confirm(self.owner)
        prepared=self.good(self.call(self.owner,'/deletion/prepare'))
        body={**prepared,'phrase':'ВИДАЛИТИ'}
        self.assertEqual(self.call(self.owner,'/deletion/confirm',body).status_code,403)
        self.confirm(self.owner)
        self.assertEqual(self.call(other,'/deletion/confirm',body).status_code,403)
        self.good(self.call(self.owner,'/deletion/confirm',body))
        self.assertEqual(other.get('/api/me/preferences').status_code,401)
        with connect() as c:
            account=c.execute('SELECT * FROM learner_account WHERE id=%s',(identity,)).fetchone()
            self.assertIsNotNone(account['deleted_at']);self.assertFalse(account['school_access']);self.assertFalse(account['leaderboard_visible'])
            for table in ('learning_attempt','learning_run','learning_bookmark'):
                self.assertEqual(c.execute('SELECT count(*) n FROM '+table+' WHERE profile_id=%s',(identity,)).fetchone()['n'],0)
            self.assertGreater(c.execute("SELECT count(*) n FROM account_audit WHERE target_id=%s AND action='account_deleted'",(identity,)).fetchone()['n'],0)
            code=c.execute('SELECT revoked_at,redeemed_by FROM school_activation_code WHERE student_number=%s',(issued['number'],)).fetchone()
            self.assertIsNotNone(code['revoked_at']);self.assertEqual(str(code['redeemed_by']),identity)
            self.assertEqual(c.execute('SELECT full_name FROM school_student WHERE number=%s',(issued['number'],)).fetchone()['full_name'],'Покупець для обліку')
        self.assertEqual(self.login(self.client(),email).status_code,401)

    def test_google_signup_requires_names_but_existing_members_can_sign_in_without_them(self):
        def begin(client, **fields):
            url=self.good(self.call(client,'/google/start',{'purpose':'login',**fields}))['url']
            return parse_qs(urlsplit(url).query)['state'][0]
        def callback(client, state):
            return client.get('/api/account/google/callback',params={'state':state,'code':'synthetic'},follow_redirects=False)
        self.answer_questions(self.owner)
        before=self.statistics(self.owner)
        claims={'sub':uuid4().hex,'email':uuid4().hex+'@gmail.com','email_verified':True}
        with patch('backend.app.account_providers.exchange_google',return_value=claims):
            response=callback(self.owner,begin(self.owner))
            self.assertEqual(response.headers['location'],'/#parameters?google=register')
            self.assertFalse(self.info(self.owner)['authenticated'])
            self.assertEqual(self.statistics(self.owner),before)
            self.assertEqual(self.call(self.owner,'/google/start',{'purpose':'login',
                'first_name':'Марія','last_name':'Коваль'}).status_code,422)
            response=callback(self.owner,begin(self.owner,first_name=' Марія ',last_name=' Коваль ',
                                                terms_version=self.config.terms_version))
            self.assertEqual(response.headers['location'],'/#parameters')
            account=self.info(self.owner)
            self.assertEqual((account['first_name'],account['last_name']),('Марія','Коваль'))
            self.assertEqual(self.statistics(self.owner),before)
            with connect() as c:
                self.assertTrue(c.execute('SELECT is_test FROM learner_account WHERE id=%s',(account['id'],)).fetchone()['is_test'])
                record=c.execute('SELECT terms_version,accepted_at FROM account_terms_acceptance WHERE account_id=%s',
                                 (account['id'],)).fetchone()
                self.assertEqual(record['terms_version'],self.config.terms_version)
                self.assertIsNotNone(record['accepted_at'])
            other=self.client()
            self.assertEqual(callback(other,begin(other)).headers['location'],'/#parameters')
            self.assertEqual(self.info(other)['id'],account['id'])

    def test_only_administrator_cannot_be_deleted(self):
        admin=self.admin()
        # A rolled-back transaction would not be visible to the API. Temporarily demote only synthetic fixture admins.
        with connect(write=True) as c:
            others=c.execute("UPDATE learner_account SET role='learner' WHERE role='admin' AND id<>%s RETURNING id",(self.info(admin)['id'],)).fetchall()
        try:
            prepared=self.good(self.call(admin,'/deletion/prepare'));self.confirm(admin)
            self.assertEqual(self.call(admin,'/deletion/confirm',{**prepared,'phrase':'ВИДАЛИТИ'}).status_code,409)
            self.assertTrue(self.info(admin)['authenticated'])
        finally:
            with connect(write=True) as c:
                for row in others:c.execute("UPDATE learner_account SET role='admin' WHERE id=%s",(row['id'],))
