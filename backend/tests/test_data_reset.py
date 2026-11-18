"""Destructive operations are exercised ONLY on server-created fresh QA profiles.

No browser cookie or pre-existing profile is reused, and no cleanup targets any
profile outside the locally verified allow-list of identities created here.
"""
import hashlib,json,os,sys,unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import UUID,uuid4
from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.identity import COOKIE
from backend.app.main import create_app
from backend.app.preferences import DEFAULTS,PreferenceStore
from backend.tests.test_database_api import bank_snapshot


@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires owned local PostgreSQL')
class ScopedResetDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(Path.cwd()/'database/scripts'))
        from local_postgres import ProjectPostgres
        cls.db=ProjectPostgres().connect()
        cls.before=bank_snapshot(cls.db)
        cls.preexisting={r['id'] for r in cls.db.execute('SELECT id FROM anonymous_profile')}
        cls.q=cls.db.execute("SELECT id FROM practice_question WHERE source_key='1:1'").fetchone()['id']
    @classmethod
    def tearDownClass(cls):
        try:assert cls.before==bank_snapshot(cls.db),'Bank, theory or mappings changed'
        finally:cls.db.close()
    def setUp(self):
        self.owned=set();self.open_clients=set();self.client=self.new_client();self.other=self.new_client()
        self.start_bodies,self.exam_body=self.seed(self.client);self.seed(self.other)
        self.other_before=self.rows(self.other)
    def tearDown(self):
        self.assertEqual(self.other_before,self.rows(self.other),'Another profile was changed')
    def new_client(self):
        # Each client owns separate read/write pools and an expiry worker.
        # Keep only the active subject and isolation-control client open.
        self.assertLess(len(self.open_clients),2,'Close the prior subject client before opening another')
        client=TestClient(create_app(Settings(pool_size=2,analytics_origin='test')))
        client.__enter__();self.open_clients.add(client);self.addCleanup(self.close_client,client)
        client.headers['X-CSRF-Token']=client.get('/api/session').json()['csrf_token']
        identity=self.identity(client)
        self.assertNotIn(identity,self.preexisting);self.owned.add(identity)
        return client
    def close_client(self,client):
        if client in self.open_clients:
            self.open_clients.remove(client);client.__exit__(None,None,None)
    def identity(self,client):
        digest=hashlib.sha256(client.cookies.get(COOKIE).encode()).hexdigest()
        return self.db.execute('SELECT id FROM anonymous_profile WHERE token_sha256=%s',(digest,)).fetchone()['id']
    def request(self,client,method,path,body=None):
        response=client.request(method,path,json=body) if body is not None else client.request(method,path)
        self.assertEqual(response.status_code,200,response.text);return response.json()
    def answer(self,client,run,correct=False,index=0):
        question=run['questions'][index]['id']
        ordinal=self.db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct=%s ORDER BY ordinal LIMIT 1',(question,correct)).fetchone()['ordinal']
        body={'run_id':run['id'],'question_id':question,'attempt_id':str(uuid4()),'selected_ordinal':ordinal}
        path='/api/answers?mode=exam' if run['mode']=='exam' else '/api/answers'
        self.request(client,'POST',path,body)
    def seed(self,client):
        self.request(client,'PATCH','/api/me/preferences',{'categories':['B','D'],'question_count':'10','auto_advance':True,'sound_enabled':True,'color_scheme':'dark','text_size':'large'})
        start_bodies=[]
        for kind in ('topic','random','search','difficult'):
            body={'request_id':str(uuid4()),'categories':['B'],'size':1}
            if kind=='random':body['run_type']='random'
            elif kind=='search':body.update(run_type='search',search_query='1:1',focus_question_id=self.q)
            else:body['question_ids']=[self.q]
            run=self.request(client,'POST','/api/runs',body)
            self.answer(client,run,correct=kind=='search')
            self.request(client,'POST',f"/api/runs/{run['id']}/finish")
            start_bodies.append(body)
        exam_body={'request_id':str(uuid4()),'category':'B'}
        exam=self.request(client,'POST','/api/exams',exam_body)
        self.answer(client,exam,True,0);self.answer(client,exam,False,1)
        self.request(client,'POST',f"/api/exams/{exam['id']}/finish")
        self.request(client,'PUT',f'/api/bookmarks/{self.q}?categories=B')
        block=self.request(client,'GET','/api/theory/sections/1')['section']['blocks'][0]['id']
        self.request(client,'PUT',f'/api/theory/bookmarks/{block}')
        self.request(client,'PUT','/api/theory/progress',{'block_id':block})
        self.request(client,'PUT','/api/theory/font',{'font_size':24})
        return start_bodies,exam_body
    def rows(self,client):
        profile=self.identity(client)
        result={}
        tables=('anonymous_profile','learning_run','learning_attempt','exam_attempt','learning_bookmark','regulation_bookmark','regulation_progress','regulation_preference','user_preference')
        for table in tables:
            column='id' if table=='anonymous_profile' else 'profile_id'
            result[table]=sorted(json.dumps(r,sort_keys=True,default=str) for r in self.db.execute('SELECT * FROM '+table+' WHERE '+column+'=%s',(profile,)))
        result['learning_run_question']=sorted(json.dumps(r,sort_keys=True,default=str) for r in self.db.execute('SELECT q.* FROM learning_run_question q JOIN learning_run r ON r.id=q.run_id WHERE r.profile_id=%s',(profile,)))
        return result
    def prepare(self,scope):
        self.assertIn(self.identity(self.client),self.owned)
        return self.request(self.client,'POST','/api/me/progress/prepare',{'scope':scope,'confirmation':'prepare'})
    def confirm(self,prepared):
        self.assertIn(self.identity(self.client),self.owned)
        return self.client.post('/api/me/progress/clear',json={'scope':prepared['scope'],'confirmation_token':prepared['confirmation_token'],'confirmation_text':'ОЧИСТИТИ'})
    def clear(self,scope):
        result=self.confirm(self.prepare(scope));self.assertEqual(result.status_code,200,result.text);return result.json()
    def assert_real_stats(self):
        profile=self.identity(self.client)
        expected=self.db.execute('''SELECT count(DISTINCT question_id) answered_unique,count(*) FILTER(WHERE is_correct) correct_answers,
            count(*) FILTER(WHERE NOT is_correct) incorrect_answers FROM learning_attempt WHERE profile_id=%s''',(profile,)).fetchone()
        stats=self.request(self.client,'GET','/api/me/statistics')['overall']
        for field,value in expected.items():self.assertEqual(stats[field],value)
        return stats
    def test_tests_reset_keeps_exam_answers_bookmarks_preferences_and_theory(self):
        before=self.rows(self.client);result=self.clear('tests')
        self.assertEqual(result['removed']['answers'],4);self.assertEqual(result['removed']['sessions'],4)
        after=self.rows(self.client)
        for table in ('anonymous_profile','exam_attempt','learning_bookmark','regulation_bookmark','regulation_progress','regulation_preference','user_preference'):self.assertEqual(before[table],after[table],table)
        self.assertEqual(len(after['learning_run']),1);self.assertEqual(len(after['learning_attempt']),2)
        self.assert_real_stats()
        # A delayed POST for any deleted practice request may not recreate it.
        for body in self.start_bodies:
            self.assertEqual(self.client.post('/api/runs',json=body).status_code,409)
    def test_bookmarks_reset_leaves_every_history_row_and_theory_bookmark_unchanged(self):
        before=self.rows(self.client);stats=self.assert_real_stats();self.clear('bookmarks');after=self.rows(self.client)
        for table in before:
            if table!='learning_bookmark':self.assertEqual(before[table],after[table],table)
        self.assertEqual(after['learning_bookmark'],[])
        now=self.assert_real_stats()
        self.assertEqual({k:v for k,v in stats.items() if k!='bookmarked'},{k:v for k,v in now.items() if k!='bookmarked'})
    def test_exams_reset_preserves_all_practice_answers_and_their_progress(self):
        before=self.rows(self.client);result=self.clear('exams');after=self.rows(self.client)
        self.assertEqual(result['removed']['answers'],2);self.assertEqual(result['removed']['exams'],1)
        self.assertEqual(after['exam_attempt'],[]);self.assertEqual(len(after['learning_attempt']),4)
        for table in ('anonymous_profile','learning_bookmark','regulation_bookmark','regulation_progress','regulation_preference','user_preference'):self.assertEqual(before[table],after[table],table)
        self.assertEqual(self.assert_real_stats()['completed_exams'],0)
        self.assertEqual(self.client.post('/api/exams',json=self.exam_body).status_code,409)
        self.assertTrue(self.request(self.client,'GET','/api/me/questions?categories=B&selection_filter=mistakes')['total'])
    def test_full_reset_returns_defaults_zero_progress_and_the_same_cookie_profile(self):
        cookie=self.client.cookies.get(COOKIE);identity=self.identity(self.client);before=self.rows(self.client)['anonymous_profile']
        result=self.clear('all');after=self.rows(self.client)
        for table in after:
            if table not in ('anonymous_profile','user_preference'):self.assertEqual(after[table],[],table)
        self.assertEqual(after['anonymous_profile'],before)
        self.assertEqual(self.client.cookies.get(COOKIE),cookie);self.assertEqual(self.identity(self.client),identity)
        for k,v in DEFAULTS.items():self.assertEqual(result['preferences'][k],v)
        self.assertTrue(result['preferences']['initialized'])
        self.assertTrue(all(v==0 for v in self.assert_real_stats().values()))
        theory=self.request(self.client,'GET','/api/theory/state');self.assertEqual(theory,{'bookmarks':[],'progress':None,'font_size':18})
        # Same cookie can still authenticate and learn; no new profile needed.
        self.assertEqual(self.client.patch('/api/me/preferences',json={'categories':['A']}).status_code,200)
    def test_cancellation_and_scope_user_csrf_expiry_protection_never_delete(self):
        before=self.rows(self.client)
        for scope in ('tests','bookmarks','exams','all'):
            prepared=self.prepare(scope)  # Cancelling the dialog does not call clear.
            self.assertEqual(before,self.rows(self.client))
            body={'scope':scope,'confirmation_token':prepared['confirmation_token'],'confirmation_text':'ОЧИСТИТИ'}
            headers={'X-CSRF-Token':'invalid'}
            self.assertEqual(self.client.post('/api/me/progress/clear',json=body,headers=headers).status_code,403)
            self.assertEqual(self.other.post('/api/me/progress/clear',json=body).status_code,403)
            self.assertEqual(self.client.post('/api/me/progress/clear',json={**body,'scope':'bookmarks' if scope!='bookmarks' else 'all'}).status_code,403)
            self.assertEqual(self.client.post('/api/me/progress/clear',json={**body,'confirmation_text':'wrong'}).status_code,422)
        prepared=self.prepare('all')
        self.db.execute('SET default_transaction_read_only=off')
        self.db.execute("UPDATE progress_clear_challenge SET expires_at=clock_timestamp()-interval '1 second' WHERE profile_id=%s AND token_sha256=%s",(self.identity(self.client),hashlib.sha256(prepared['confirmation_token'].encode()).hexdigest()))
        self.assertEqual(self.confirm(prepared).status_code,409)
        self.assertEqual(self.client.post('/api/me/progress/prepare',json={'confirmation':'prepare'}).status_code,422)
        self.assertEqual(before,self.rows(self.client))
    def test_active_sessions_block_all_scopes_at_prepare_and_confirm(self):
        prepared=self.prepare('bookmarks')
        for mode in ('practice','exam'):
            path='/api/runs' if mode=='practice' else '/api/exams'
            body={'request_id':str(uuid4()),'categories':['B'],'size':1} if mode=='practice' else {'request_id':str(uuid4()),'category':'B'}
            active=self.request(self.client,'POST',path,body)
            status=self.request(self.client,'GET','/api/me/progress/reset-status')
            self.assertEqual([s['id'] for s in status['active_sessions']],[active['id']])
            for scope in ('tests','bookmarks','exams','all'):
                self.assertEqual(self.client.post('/api/me/progress/prepare',json={'confirmation':'prepare','scope':scope}).status_code,409)
            self.assertEqual(self.confirm(prepared).status_code,409)
            self.request(self.client,'POST',f"/api/runs/{active['id']}/finish")
        self.assertEqual(self.request(self.client,'GET','/api/me/progress/reset-status')['active_sessions'],[])
    def test_changed_bookmark_or_settings_invalidates_the_prepared_fingerprint(self):
        prepared=self.prepare('bookmarks')
        self.request(self.client,'DELETE',f'/api/bookmarks/{self.q}?categories=B')
        self.assertEqual(self.confirm(prepared).status_code,409)
        prepared=self.prepare('tests');self.request(self.client,'PATCH','/api/me/preferences',{'question_count':'all'})
        self.assertEqual(self.confirm(prepared).status_code,409)
    def test_concurrent_retries_are_idempotent_and_do_not_remove_new_bookmarks(self):
        prepared=self.prepare('bookmarks')
        with ThreadPoolExecutor(max_workers=2) as pool:responses=list(pool.map(lambda _:self.confirm(prepared),range(2)))
        self.assertTrue(all(r.status_code==200 for r in responses))
        self.assertEqual(sum(bool(r.json().get('repeated')) for r in responses),1)
        self.request(self.client,'PUT',f'/api/bookmarks/{self.q}?categories=B')
        self.assertTrue(self.confirm(prepared).json()['repeated'])
        self.assertEqual(self.assert_real_stats()['bookmarked'],1)
    def test_sql_failure_rolls_back_all_deletes_defaults_and_token_consumption(self):
        before=self.rows(self.client);prepared=self.prepare('all')
        with patch.object(PreferenceStore,'read_in',side_effect=RuntimeError('Isolated simulated failure after DELETE')):
            with self.assertRaises(RuntimeError):self.confirm(prepared)
        self.assertEqual(before,self.rows(self.client))
        row=self.db.execute('SELECT used_at FROM progress_clear_challenge WHERE token_sha256=%s AND profile_id=%s',(hashlib.sha256(prepared['confirmation_token'].encode()).hexdigest(),self.identity(self.client))).fetchone()
        self.assertIsNone(row['used_at']);self.assertEqual(self.confirm(prepared).status_code,200)
    def test_all_partial_combinations_are_atomic_and_preserve_theory_and_settings(self):
        for scopes in (['tests','bookmarks'],['tests','exams'],['bookmarks','exams'],['tests','bookmarks','exams']):
            with self.subTest(scopes=scopes):
                if scopes!=['tests','bookmarks']:
                    self.close_client(self.client)
                    self.client=self.new_client();self.seed(self.client)
                before=self.rows(self.client)
                prepared=self.request(self.client,'POST','/api/me/progress/prepare',{'confirmation':'prepare','scopes':scopes})
                self.assertEqual(self.identity(self.client) in self.owned,True)
                body={'scopes':list(reversed(scopes)),'confirmation_token':prepared['confirmation_token'],'confirmation_text':'ОЧИСТИТИ'}
                result=self.request(self.client,'POST','/api/me/progress/clear',body);after=self.rows(self.client)
                self.assertEqual(result['scope'],'+'.join(scopes))
                self.assertEqual(len(after['learning_attempt']),(0 if 'tests' in scopes else 4)+(0 if 'exams' in scopes else 2))
                self.assertEqual(len(after['learning_bookmark']),0 if 'bookmarks' in scopes else 1)
                for table in ('regulation_bookmark','regulation_progress','regulation_preference','user_preference','anonymous_profile'):self.assertEqual(before[table],after[table])
                self.assert_real_stats()
    def test_combination_failure_rolls_back_and_mixed_all_selection_is_rejected(self):
        before=self.rows(self.client)
        for bad in ({'scope':'all','scopes':['tests']},{'scopes':['all']},{'scopes':[]},{'scopes':['tests','tests']}):
            self.assertEqual(self.client.post('/api/me/progress/prepare',json={'confirmation':'prepare',**bad}).status_code,422)
        prepared=self.request(self.client,'POST','/api/me/progress/prepare',{'confirmation':'prepare','scopes':['tests','bookmarks']})
        body={'scopes':['tests','bookmarks'],'confirmation_token':prepared['confirmation_token'],'confirmation_text':'ОЧИСТИТИ'}
        with patch.object(PreferenceStore,'read_in',side_effect=RuntimeError('Isolated combined rollback')):
            with self.assertRaises(RuntimeError):self.client.post('/api/me/progress/clear',json=body)
        self.assertEqual(before,self.rows(self.client))
        self.assertEqual(self.client.post('/api/me/progress/clear',json={**body,'scopes':['tests','exams']}).status_code,403)
        self.assertEqual(self.client.post('/api/me/progress/clear',json=body).status_code,200)


if __name__=='__main__':unittest.main()
