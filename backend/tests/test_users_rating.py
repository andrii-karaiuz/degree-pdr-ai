"""Only synthetic accounts in the named isolated database; no source bank writes."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import os
import unittest
from uuid import uuid4
import psycopg

from backend.app.name_moderation import NICKNAME_MESSAGES, classify, review_name
from backend.tests import test_accounts as fixture
from author_notes_isolated import connect


class NameRules(unittest.TestCase):
    def test_shared_nickname_cases(self):
        cases = json.loads((Path(__file__).resolve().parents[2] / 'shared/nickname-policy-cases.json').read_text(encoding='utf-8'))
        for expected, values in cases.items():
            status = 'rejected' if expected in NICKNAME_MESSAGES else expected
            for value in values:
                with self.subTest(value=value):
                    result = review_name(value, 'nickname')
                    self.assertEqual(result.status, status)
                    self.assertEqual(result.message, NICKNAME_MESSAGES.get(expected, ''))

    def test_obvious_ua_ru_english_obfuscations_and_impersonation(self):
        for value in ('fuck','f.u.c.k','f u c k','fuсk','fυck','sh1t','ѕhit','хуй','х у й','блять','їбати','пидор','підорас','дебіл','Аdmіn','a d m i n','sup.p0rt','Адміністратор','Корпорація Автошкіл'):
            with self.subTest(value=value):self.assertEqual(classify(value)[0],'rejected')
        for value in ('Бляхар','Адміненко','Dickinson','Світлана','Сученко','Водій Марко','Олена Коваль'):
            with self.subTest(value=value):self.assertEqual(classify(value,'name')[0],'approved')
        self.assertEqual(classify('f.u.c.kdriver')[0],'rejected')
        self.assertEqual(classify('Хуй Петро','first_name')[0],'rejected')
        for value in ('<script>','private@test.invalid','+380000000000',str(uuid4())):
            self.assertEqual(classify(value)[0],'rejected')

    def test_legitimate_names_and_optional_values(self):
        for value in ('Іван','Мар’яна','Лукʼян','Анна-Марія','Jean-Luc','O’Connor','Żółć','García López',
                      'de la Cruz','Νικόλαος','李小龍','محمد','Бляхар','Адміненко','Dickinson','Сученко',
                      'Водійбвгджзклмн'):
            with self.subTest(value=value): self.assertEqual(review_name(value,'last_name').status,'approved')
        for field in ('middle_name','nickname'):
            self.assertEqual(review_name('',field).status,'approved')
        self.assertEqual(review_name('Coon','last_name').status,'pending')
        self.assertEqual(review_name('Coon','nickname').status,'rejected')

    def test_digits_repetition_controls_spam_and_ambiguity(self):
        for value in ('п1зда','6лядь','хуууyyyй','блляяять','х\u200bуй','х•у•й','п . і . д . о . р','Fuuck','Піздда',
                      'йцукен','аааааа','абвабвабв','123456','Aдмiн','директор автошколи','жінки не люди'):
            with self.subTest(value=value): self.assertEqual(review_name(value,'middle_name').status,'rejected')
        for value in ('Мaрія','Пeтрівна'):
            with self.subTest(value=value): self.assertEqual(review_name(value,'first_name').status,'pending')


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class UsersRating(unittest.TestCase):
    setUpClass=classmethod(fixture.AccountTests.setUpClass.__func__)
    for _helper in ('deliver','client','csrf','call','good','start_otp','verify','register','login','info','admin','confirm','issue'):
        locals()[_helper]=getattr(fixture.AccountTests,_helper)

    def setUp(self):
        fixture.AccountTests.setUp(self)
        self.app.exception_handlers.pop(psycopg.Error,None)
        self.app.middleware_stack=None
        self.app.state.learning.analytics_origin='learner'
        self.email=self.register(self.owner);self.identity=self.info(self.owner)['id']
        self.alias='Road'+uuid4().hex.translate(str.maketrans('0123456789abcdef','abcdefghijklmnop'))[:10]
        self.good(self.call(self.owner,'/profile',{'first_name':'Олена','last_name':'Бляхар','middle_name':'Петрівна','nickname':self.alias},method='PATCH'))
        self.operator=self.admin()

    def register(self,client):
        email=fixture.AccountTests.register(self,client)
        identity=self.info(client)['id']
        def mark_test():
            with connect(write=True) as c:c.execute('UPDATE learner_account SET is_test=true WHERE id=%s',(identity,))
        self.addCleanup(mark_test)
        return email

    def detail(self,identity=None):
        return self.good(self.operator.get('/api/account/admin/users/'+(identity or self.identity)))

    def start_practice(self,**fields):
        body={'request_id':str(uuid4()),'categories':['B'],'selection_filter':'all','size':2332,**fields}
        return self.good(self.owner.post('/api/runs',json=body,headers=self.csrf(self.owner)))

    def topic(self):
        topics=self.good(self.owner.get('/api/me/topics?categories=B'))
        return min((t for t in topics if t['question_count']>=2),key=lambda t:t['question_count'])

    def answer(self,run,index=0,correct=True,mode='practice',body=None):
        question=run['questions'][index]['id']
        with connect() as c:
            option=c.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct=%s ORDER BY ordinal LIMIT 1',(question,correct)).fetchone()['ordinal']
        payload=body or {'run_id':run['id'],'question_id':question,'attempt_id':str(uuid4()),'selected_ordinal':option}
        return self.owner.post('/api/answers?mode='+mode,json=payload,headers=self.csrf(self.owner)),payload

    def finish(self,run):return self.good(self.owner.post('/api/runs/'+run['id']+'/finish',headers=self.csrf(self.owner)))

    def complete_topic(self,correct=True,**fields):
        topic=self.topic()
        run=self.start_practice(topic_id=topic['id'],size=topic['question_count'],**fields)
        for i in range(len(run['questions'])):self.good(self.answer(run,i,correct or i!=0)[0])
        self.finish(run);return run

    def exam(self,passed=True):
        run=self.good(self.owner.post('/api/exams',headers=self.csrf(self.owner),json={'request_id':str(uuid4()),'category':'B'}))
        for i in range(20 if passed else 3):self.good(self.answer(run,i,passed,mode='exam')[0])
        result=self.good(self.owner.post('/api/exams/'+run['id']+'/finish',headers=self.csrf(self.owner)))
        self.assertEqual(result['exam']['status'],'passed' if passed else 'failed')
        return run

    def decision(self,action,source='nickname',value=None,**fields):
        self.confirm(self.operator)
        return self.call(self.operator,'/admin/users/'+self.identity+'/moderation',{
            'action':action,'source':source,'value':self.alias if value is None else value,'reason':'Ізольована перевірка рішення',**fields})

    def test_one_point_wrong_first_answer_retries_parallel_and_other_modes(self):
        run=self.start_practice(size=2)
        response,body=self.answer(run,correct=False);self.good(response)
        self.assertEqual(self.detail()['points'],1)
        with ThreadPoolExecutor(max_workers=3) as workers:
            results=list(workers.map(lambda _:self.owner.post('/api/answers',json=body,headers=self.csrf(self.owner)),range(3)))
        self.assertTrue(all(r.status_code==200 for r in results))
        self.good(self.answer(run,1)[0]);self.finish(run)
        other=self.start_practice(question_ids=[q['id'] for q in run['questions']],size=2)
        self.good(self.answer(other)[0]);self.finish(other)
        self.assertEqual(self.detail()['points'],2)
        random=self.start_practice(run_type='random',size=1)
        self.good(self.answer(random)[0]);self.finish(random)
        self.assertIn(self.detail()['points'],(2,3))

    def test_public_name_needs_both_names_and_never_accepts_private_contact_projection(self):
        run=self.start_practice(size=1);self.good(self.answer(run)[0]);self.finish(run)
        self.good(self.call(self.owner,'/leaderboard-mode',{'leaderboard_mode':'name'},method='PATCH'))
        self.good(self.call(self.owner,'/profile',{'first_name':'Олена','last_name':''},method='PATCH'))
        self.assertIsNone(self.detail()['position'])
        self.assertEqual(self.detail()['points'],1)
        with connect(write=True) as c:
            # Simulate a legacy value; an admin cannot approve its private contact content.
            c.execute("UPDATE learner_account SET nickname='private@test.invalid',leaderboard_name_source='nickname' WHERE id=%s",(self.identity,))
            from backend.app.name_moderation import sync_names
            sync_names(c,self.identity)
        self.assertEqual(self.decision('approve',value='private@test.invalid').status_code,422)
        self.assertIsNone(self.detail()['position'])

    def test_full_perfect_topic_once_partial_errors_and_random_do_not_earn_bonus(self):
        topic=self.topic()
        partial=self.start_practice(topic_id=topic['id'],size=topic['question_count'])
        self.good(self.answer(partial)[0]);self.finish(partial)
        self.assertEqual(self.detail()['perfect_topics'],0)
        failed=self.complete_topic(False)
        self.assertEqual(self.detail()['perfect_topics'],0)
        # Correcting a wrong answer in the same run is rejected and cannot repair its bonus.
        self.assertEqual(self.answer(failed,0,True)[0].status_code,409)
        perfect=self.complete_topic()
        first=self.detail()
        self.assertEqual(first['perfect_topics'],1)
        self.assertEqual(first['points'],len(perfect['questions'])+5)
        with ThreadPoolExecutor(max_workers=3) as workers:
            replies=list(workers.map(lambda _:self.owner.post('/api/runs/'+perfect['id']+'/finish',headers=self.csrf(self.owner)),range(3)))
        self.assertTrue(all(r.status_code==200 for r in replies))
        self.complete_topic()
        arbitrary=self.start_practice(question_ids=[q['id'] for q in perfect['questions']],size=len(perfect['questions']))
        for i in range(len(arbitrary['questions'])):self.good(self.answer(arbitrary,i)[0])
        self.finish(arbitrary)
        self.assertEqual(self.detail()['points'],first['points'])
        self.assertEqual(self.detail()['perfect_topics'],1)

    def test_passed_exam_each_once_failed_and_cancelled_none(self):
        first=self.exam()
        self.assertEqual(self.detail()['passed_exams'],1)
        for _ in range(2):
            self.good(self.owner.get('/api/exams/'+first['id']))
            self.good(self.owner.post('/api/exams/'+first['id']+'/finish',headers=self.csrf(self.owner)))
        self.exam();self.exam(False)
        cancelled=self.good(self.owner.post('/api/exams',headers=self.csrf(self.owner),json={'request_id':str(uuid4()),'category':'B'}))
        self.good(self.owner.post('/api/exams/'+cancelled['id']+'/finish',headers=self.csrf(self.owner)))
        detail=self.detail()
        self.assertEqual(detail['passed_exams'],2)
        self.assertEqual(detail['points'],detail['unique_questions']+6)

    def test_full_actual_topic_set_qualifies_with_filter_but_small_selection_does_not(self):
        partial=self.start_practice(topic_id=self.topic()['id'],size=1)
        self.good(self.answer(partial)[0]);self.finish(partial)
        self.assertEqual(self.detail()['perfect_topics'],0)
        # A fresh account's "new" filter still contains its entire selected topic.
        other=self.client();self.register(other)
        previous=self.owner;self.owner=other
        topic=self.topic();run=self.complete_topic(selection_filter='new')
        self.assertEqual(len(run['questions']),topic['question_count'])
        identity=self.info(other)['id']
        self.assertEqual(self.detail(identity)['perfect_topics'],1)
        self.owner=previous

    def test_historical_recalculation_is_idempotent_and_does_not_invent_topic_proof(self):
        topic=self.complete_topic();self.exam()
        with connect(write=True) as c:
            c.execute('UPDATE learning_run SET ranking_topic_id=NULL,ranking_topic_questions=NULL WHERE id=%s',(topic['id'],))
            c.execute('DELETE FROM account_rating_event WHERE account_id=%s',(self.identity,))
            attempts=c.execute('SELECT count(*) AS n FROM learning_attempt WHERE profile_id=%s',(self.identity,)).fetchone()
            c.execute('SELECT sync_account_rating(%s)',(self.identity,))
            first=c.execute('SELECT kind,subject,points FROM account_rating_event WHERE account_id=%s ORDER BY kind,subject',(self.identity,)).fetchall()
            c.execute('SELECT sync_account_rating(%s)',(self.identity,))
            self.assertEqual(c.execute('SELECT kind,subject,points FROM account_rating_event WHERE account_id=%s ORDER BY kind,subject',(self.identity,)).fetchall(),first)
            self.assertEqual(c.execute('SELECT count(*) AS n FROM learning_attempt WHERE profile_id=%s',(self.identity,)).fetchone(),attempts)
        detail=self.detail();self.assertEqual(detail['perfect_topics'],0);self.assertEqual(detail['passed_exams'],1)

    def test_all_accounts_search_filters_pagination_and_private_public_projection(self):
        run=self.start_practice(size=1);self.good(self.answer(run)[0]);self.finish(run)
        base=self.detail()
        self.assertEqual(base['full_name'],'Бляхар Олена Петрівна')
        self.assertEqual(base['access'],'basic');self.assertIsNone(base['student_number'])
        self.good(self.call(self.owner,'/profile',{'first_name':'Олена','last_name':'Бляхар','middle_name':'Петрівна','phone':'068 195-34-88'},method='PATCH'))
        for query in ('Бляхар Олена','Олена Бляхар',self.alias,self.email,self.identity,'068 195 34 88','+380681953488'):
            result=self.good(self.operator.get('/api/account/admin/users',params={'q':query,'page_size':10}))
            self.assertIn(self.identity,[u['id'] for u in result['items']])
        for access,client in [('basic',self.owner),('admin',self.operator)]:
            result=self.good(self.operator.get('/api/account/admin/users',params={'q':self.info(client)['id'],'access':access}))
            self.assertEqual(result['total'],1)
        self.assertEqual(self.good(self.operator.get('/api/account/admin/users',params={'q':self.identity,'registered_from':'2099-01-01'}))['total'],0)
        created=base['created_at'][:10]
        self.assertEqual(self.good(self.operator.get('/api/account/admin/users',params={'q':self.identity,'registered_from':created,'registered_to':created}))['total'],1)
        issued=self.issue(self.operator,full_name='Тестовий покупець')
        self.good(self.call(self.owner,'/activate',{'code':issued['code']}))
        self.assertEqual(self.detail()['access'],'pro');self.assertTrue(self.detail()['pro_codes'])
        position=self.detail()['position'];self.assertIsNotNone(position)
        public=self.good(self.owner.get('/api/account/leaderboard?limit=100'))['items']
        row=next(r for r in public if r['display_name']==self.alias)
        self.assertEqual(set(row),{'position','display_name','points','answered_unique'})
        self.assertEqual(row['position'],position)
        self.good(self.call(self.owner,'/leaderboard-mode',{'leaderboard_mode':'hidden'},method='PATCH'))
        hidden=self.detail();self.assertIsNone(hidden['position']);self.assertEqual(hidden['points'],1)
        self.assertEqual(self.good(self.operator.get('/api/account/admin/users',params={'q':self.identity,'participation':'hidden'}))['total'],1)
        self.assertFalse(any(r['display_name']==self.alias for r in self.good(self.owner.get('/api/account/leaderboard'))['items']))
        for size in (10,25,50,100):
            data=self.good(self.operator.get('/api/account/admin/users',params={'page_size':size,'sort':'points','offset':100000}))
            self.assertLessEqual(len(data['items']),size);self.assertLess(data['offset'],max(1,data['total']))
        self.assertEqual(self.owner.get('/api/account/admin/users').status_code,403)
        self.assertEqual(self.owner.get('/api/account/admin/users/'+self.identity).status_code,403)
        self.assertNotIn('password',str(self.detail()).lower())
        with connect(write=True) as c:c.execute('UPDATE learner_account SET is_test=true WHERE id=%s',(self.identity,))
        self.good(self.call(self.owner,'/leaderboard-mode',{'leaderboard_mode':'nickname'},method='PATCH'))
        self.assertIsNone(self.detail()['position'])
        self.assertEqual(self.detail()['points'],1)

    def test_equal_scores_have_stable_ordinal_positions_in_public_and_admin(self):
        run=self.start_practice(size=1);self.good(self.answer(run)[0]);self.finish(run)
        second=self.client();self.register(second);other_id=self.info(second)['id']
        self.good(self.call(second,'/profile',{'first_name':'Леся','last_name':'Коваль','nickname':self.alias+'Next'},method='PATCH'))
        with connect(write=True) as c:
            c.execute("UPDATE learner_account SET created_at='2020-01-01' WHERE id=ANY(%s::uuid[])",([self.identity,other_id],))
        previous=self.owner;self.owner=second
        run=self.start_practice(size=1);self.good(self.answer(run)[0]);self.finish(run)
        self.owner=previous
        ordered=sorted([self.identity,other_id])
        first=self.detail(ordered[0]);last=self.detail(ordered[1])
        self.assertLess(first['position'],last['position'])
        for _ in range(2):
            public=self.good(self.owner.get('/api/account/leaderboard?limit=100'))['items']
            for record in (first,last):
                row=next(r for r in public if r['display_name']==record['nickname'])
                self.assertEqual(row['position'],record['position'])

    def test_moderation_quarantine_review_stale_decisions_and_required_change(self):
        run=self.start_practice(size=1);self.good(self.answer(run)[0]);self.finish(run)
        for bad in ('f.u.c.k','Аdmіn','блять','підорас','fυck'):
            self.assertEqual(self.call(self.owner,'/profile',{'first_name':'Олена','last_name':'Бляхар','nickname':bad},method='PATCH').status_code,422)
        self.alias='BlyatDriver'
        self.good(self.call(self.owner,'/leaderboard-nickname',{'nickname':self.alias},method='PATCH'))
        self.assertIsNone(self.detail()['position'])
        self.assertEqual(self.good(self.operator.get('/api/account/admin/users',params={'q':self.identity,'moderation':True}))['total'],1)
        self.assertEqual(self.call(self.operator,'/admin/users/'+self.identity+'/moderation',{
            'action':'approve','source':'nickname','value':self.alias,'reason':'Перевірка без підтвердження'}).status_code,403)
        self.good(self.decision('approve'))
        self.assertIsNotNone(self.detail()['position'])
        self.good(self.decision('hide'));self.assertIsNone(self.detail()['position'])
        self.good(self.decision('unhide'));self.assertIsNotNone(self.detail()['position'])
        self.good(self.decision('require_change'))
        self.assertTrue(self.info(self.owner)['nickname_change_required']);self.assertIsNone(self.detail()['position'])
        self.assertEqual(self.detail()['points'],1)
        old=self.alias;self.alias='NewRoadUser'
        self.good(self.call(self.owner,'/leaderboard-nickname',{'nickname':self.alias},method='PATCH'))
        self.assertFalse(self.info(self.owner)['nickname_change_required'])
        self.assertEqual(self.decision('approve',value=old).status_code,409)
        with connect() as c:
            self.assertGreaterEqual(c.execute("SELECT count(*) AS n FROM account_audit WHERE target_id=%s AND action LIKE 'name_%%'",(self.identity,)).fetchone()['n'],4)

    def test_fields_registration_inline_errors_and_otp_can_be_retried(self):
        newcomer=self.client()
        email=f'test-{uuid4().hex}@test.invalid'
        names={'first_name':'хуууй','last_name':'Адміністратор','middle_name':'п1зда','nickname':'f.u.c.k'}
        response=self.call(newcomer,'/challenge',{'channel':'email','purpose':'register','destination':email,'names':names,
                                                   'terms_version':self.config.terms_version})
        self.assertEqual(response.status_code,422)
        self.assertEqual(set(response.json()['fields']),set(names))
        self.assertNotIn(('email',email),self.sent)
        otp=self.start_otp(newcomer,email)
        body={'id':otp,'code':self.sent['email',email],'password':self.password,
              'terms_version':self.config.terms_version,**names}
        response=self.call(newcomer,'/challenge/verify',body)
        self.assertEqual(response.status_code,422)
        self.assertEqual(set(response.json()['fields']),set(names))
        response=self.call(newcomer,'/challenge/verify',{**body,'first_name':' ','last_name':'','middle_name':'','nickname':''})
        self.assertEqual(set(response.json()['fields']),{'first_name','last_name'})
        self.good(self.call(newcomer,'/challenge/verify',{**body,'first_name':'Мaрія','last_name':'O’Connor','middle_name':'','nickname':'AnnaMaria'}))
        info=self.info(newcomer)
        self.assertEqual(info['first_name'],'Мaрія')
        self.assertEqual(info['name_reviews'],{'first_name':{'status':'pending','message':''}})
        self.assertEqual(info['nickname'],'AnnaMaria')
        self.assertEqual(newcomer.get('/api/me/preferences').status_code,200)
        with connect(write=True) as db:
            db.execute('UPDATE learner_account SET is_test=true WHERE id=%s',(info['id'],))

    def test_field_review_rank_changes_and_exact_exception(self):
        run=self.start_practice(size=1);self.good(self.answer(run)[0]);self.finish(run)
        original={'first_name':'Олена','last_name':'Бляхар','middle_name':'Петрівна','nickname':self.alias}
        def edit(**fields):
            return self.call(self.owner,'/profile',{**original,**fields},method='PATCH')
        rejected=edit(first_name='f.u.c.k',last_name='п1зда',middle_name='йцукен',nickname='Аdmіn')
        self.assertEqual(rejected.status_code,422)
        self.assertEqual(set(rejected.json()['fields']),set(original))
        self.assertEqual(self.info(self.owner)['first_name'],original['first_name'])
        suspect='Пeтрівна'
        saved=self.good(edit(middle_name=suspect))
        self.assertEqual(saved['name_reviews']['middle_name']['status'],'pending')
        saved=self.good(self.call(self.owner,'/leaderboard-mode',{'leaderboard_mode':'name'},method='PATCH'))
        self.assertEqual(saved['public_name_status'],'pending')
        self.assertIsNone(self.detail()['position'])
        waiting=self.good(self.operator.get('/api/account/admin/users',params={'q':self.identity,'moderation':True}))['items'][0]
        item=waiting['public_names'][0]
        self.assertEqual((item['source'],item['value']),('middle_name',suspect))
        self.assertTrue(item['changed_at'])
        self.good(self.decision('false_positive','middle_name',suspect,updated_at=item['updated_at']))
        self.assertIsNotNone(self.detail()['position'])
        self.assertEqual(self.decision('reject','middle_name',suspect,updated_at=item['updated_at']).status_code,409)
        self.good(edit(middle_name='Пeтрiвна'))
        self.assertIsNone(self.detail()['position'])
        self.good(self.decision('reject','middle_name','Пeтрiвна'))
        self.assertEqual(self.info(self.owner)['name_reviews']['middle_name']['status'],'rejected')
        self.good(edit(middle_name=suspect))
        self.assertIsNotNone(self.detail()['position'])
        self.assertEqual(self.detail()['points'],1)
        with connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM account_name_exception WHERE account_id=%s',(self.identity,)).fetchone()['n'],1)
            self.assertTrue(db.execute("SELECT 1 FROM account_audit WHERE target_id=%s AND action='name_false_positive'",(self.identity,)).fetchone())

    def test_legacy_backfill_preserves_original_and_quarantines(self):
        from backend.app.name_moderation import backfill_nicknames
        run=self.start_practice(size=1);self.good(self.answer(run)[0]);self.finish(run)
        for legacy in ('СтарийВодій','ZaLuPa',' RoadUser '):
            with self.subTest(legacy=legacy), connect(write=True) as db:
                with db.transaction():
                    db.execute('UPDATE learner_account SET nickname=%s WHERE id=%s',(legacy,self.identity))
                    db.execute("UPDATE account_public_name SET value=%s,status='approved',requires_change=false "
                               "WHERE account_id=%s AND source='nickname'",(legacy,self.identity))
                    if legacy!='ZaLuPa':
                        self.assertFalse(db.execute('SELECT 1 FROM account_public_ranking WHERE id=%s',(self.identity,)).fetchone())
                    backfill_nicknames(db)
                account=self.info(self.owner)
                self.assertEqual(account['nickname'],legacy)
                self.assertTrue(account['nickname_change_required'])
                self.assertEqual(account['name_reviews']['nickname']['status'],'rejected')
                self.assertIsNone(self.detail()['position'])
                self.assertNotIn(legacy,[row['display_name'] for row in self.good(self.owner.get('/api/account/leaderboard?limit=100'))['items']])
                self.assertEqual(self.decision('approve',value=legacy).status_code,422)
                self.assertEqual(self.detail()['points'],1)
        kept=self.good(self.call(self.owner,'/profile',{'first_name':'Олена','last_name':'Коваль'},'PATCH'))
        self.assertEqual(kept['nickname'],' RoadUser ')
        self.assertEqual(self.call(self.owner,'/leaderboard-nickname',{'nickname':' RoadUser '},'PATCH').status_code,422)
        self.assertTrue(self.good(self.call(self.owner,'/leaderboard-mode',{'leaderboard_mode':'nickname'},method='PATCH'))['authenticated'])
        self.assertIsNone(self.detail()['position'])
        self.good(self.call(self.owner,'/leaderboard-nickname',{'nickname':'Scunthorpe'},'PATCH'))
        self.assertFalse(self.info(self.owner)['nickname_change_required'])
        self.assertIsNotNone(self.detail()['position'])
        self.assertEqual(self.detail()['points'],1)

    def test_block_separate_from_pro_sessions_and_fourth_device_denial(self):
        issued=self.issue(self.operator,full_name='Тестовий покупець')
        self.good(self.call(self.owner,'/activate',{'code':issued['code']}))
        second=self.client();third=self.client();fourth=self.client()
        self.good(self.login(second,self.email));self.good(self.login(third,self.email))
        self.assertEqual(self.login(fourth,self.email).status_code,409)
        self.assertTrue(self.detail()['device_denials'])
        path='/admin/users/'+self.identity+'/status'
        body={'action':'block','hours':24,'reason':'Ізольована перевірка блокування'}
        self.assertEqual(self.call(self.operator,path,body).status_code,403)
        self.confirm(self.operator)
        blocked=self.good(self.call(self.operator,path,body))
        self.assertEqual(blocked['access'],'pro');self.assertEqual(blocked['status'],'blocked')
        self.assertEqual(self.login(self.client(),self.email).status_code,403)
        self.assertEqual(second.get('/api/me/preferences').status_code,401)
        self.assertEqual(blocked['device_count'],3)
        restored=self.good(self.call(self.operator,path,{**body,'action':'unblock'}))
        self.assertEqual(restored['status'],'active');self.assertEqual(restored['access'],'pro')
        self.good(self.login(self.owner,self.email))
        self.assertEqual(self.info(self.owner)['id'],self.identity)
