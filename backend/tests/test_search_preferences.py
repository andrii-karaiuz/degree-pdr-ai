"""Search and preferences against fresh QA profiles. Never clear real DB progress."""
import hashlib,json,os,sys,unittest
from pathlib import Path
from uuid import uuid4
from datetime import datetime,timedelta,timezone
from contextlib import contextmanager,nullcontext
from types import SimpleNamespace
from fastapi import HTTPException
from fastapi.testclient import TestClient
from backend.app.main import create_app
from backend.app.config import Settings
from backend.app.preferences import PreferenceStore,ClearConfirm,preview_fingerprint
from backend.app.search import normalize_query,patterns
from backend.app.learning import LearningConflict
from backend.app.categories import VehicleCategory
from backend.tests.test_database_api import bank_snapshot

class SearchUnitTests(unittest.TestCase):
    def test_ukrainian_folding_phrases_and_wildcards_are_literal(self):
        self.assertEqual(normalize_query('  ҐРУНТ ЇХАТИ ЄДНІСТЬ ІНТЕРВАЛ  '),'ґрунт їхати єдність інтервал')
        self.assertEqual(normalize_query('об’єкт'),'об\'єкт')
        self.assertEqual(patterns('"два слова" третє','words')[1],['два слова','третє'])
        self.assertEqual(patterns('%_\\','phrase')[2],['%\\%\\_\\\\%'])
        with self.assertRaises(HTTPException):patterns(' '.join(['a']*17),'words')

class SimulatedProgressClearTests(unittest.TestCase):
    """Only an in-memory SQL recorder; NO PostgreSQL DELETE is ever executed."""
    def make(self,*,expired=False,used=False,changed=False,fail=False,missing=False):
        profile=uuid4();token='a'*43;preview={'answers':2,'questions':1,'training_sessions':2,'last_started_at':'synthetic','last_answer_id':2,'exam_sessions':0,'active_exams':0}
        challenge={'profile_id':profile,'scope':'tests','token_sha256':hashlib.sha256(token.encode()).hexdigest(),'prepared_fingerprint':preview_fingerprint({**preview,'answers':1} if changed else preview),'expires_at':datetime.now(timezone.utc)+timedelta(minutes=-1 if expired else 5),'used_at':datetime.now(timezone.utc) if used else None,'result':{'cleared':True}}
        class Recorder:
            def __init__(self):self.calls=[];self.rolled_back=False
            @contextmanager
            def transaction(self):
                try:yield
                except Exception:self.rolled_back=True;raise
            def execute(self,sql,args=()):
                self.calls.append((sql,args))
                if fail and sql.startswith('DELETE FROM exam_attempt'):raise RuntimeError('Simulated write failure')
                if 'FROM progress_clear_challenge' in sql:return SimpleNamespace(fetchone=lambda:None if missing else challenge)
                return SimpleNamespace(fetchone=lambda:{'id':profile},rowcount=1)
        recorder=Recorder();store=PreferenceStore(SimpleNamespace(pool=SimpleNamespace(connection=lambda:nullcontext(recorder))))
        store.preview_in=lambda c,p:preview
        store.active_in=lambda c,p:[]
        store.read_in=lambda c,p:{}
        return store,recorder,profile,ClearConfirm(scope='tests',confirmation_token=token,confirmation_text='ОЧИСТИТИ')
    def test_two_stage_clear_is_scoped_preserves_bookmarks_and_consumes_token_last(self):
        store,c,profile,request=self.make();result=store.clear(profile,request);self.assertTrue(result['cleared'])
        deletes=[(sql,args) for sql,args in c.calls if sql.startswith('DELETE')];self.assertEqual(len(deletes),4)
        for sql,args in deletes:self.assertEqual(args,(profile,'practice','practice'));self.assertIn('profile_id=%s',sql)
        self.assertFalse(any('DELETE FROM learning_bookmark' in sql or 'TRUNCATE' in sql for sql,_ in c.calls))
        self.assertIn('UPDATE progress_clear_challenge',c.calls[-1][0]);self.assertFalse(c.rolled_back)
    def test_replay_expiry_changed_data_and_forgery_do_not_issue_deletes(self):
        for kwargs in [dict(expired=True),dict(changed=True),dict(missing=True),dict(used=True)]:
            store,c,profile,request=self.make(**kwargs)
            if kwargs.get('used'):self.assertTrue(store.clear(profile,request)['repeated'])
            else:
                with self.assertRaises((HTTPException,LearningConflict)):store.clear(profile,request)
            self.assertFalse(any(sql.startswith('DELETE') for sql,_ in c.calls))
    def test_simulated_failure_rolls_back_and_does_not_consume_confirmation(self):
        store,c,profile,request=self.make(fail=True)
        with self.assertRaises(RuntimeError):store.clear(profile,request)
        self.assertTrue(c.rolled_back);self.assertFalse(any(sql.startswith('UPDATE progress_clear_challenge') for sql,_ in c.calls))

@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires owned local database')
class SearchPreferenceDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(Path.cwd()/'database/scripts'))
        from local_postgres import ProjectPostgres
        cls.db=ProjectPostgres().connect();cls.before=bank_snapshot(cls.db)
    @classmethod
    def tearDownClass(cls):
        try:assert cls.before==bank_snapshot(cls.db),'Immutable bank or theory changed'
        finally:cls.db.close()
    def setUp(self):
        self.client=TestClient(create_app(Settings(pool_size=2,analytics_origin='test')));self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.headers={'X-CSRF-Token':self.client.get('/api/session').json()['csrf_token']}
    def search(self,**params):
        params.setdefault('categories',[c.value for c in VehicleCategory])
        r=self.client.get('/api/search/questions',params=params);self.assertEqual(r.status_code,200,r.text);return r.json()
    def all_categories(self):return [('categories',c.value) for c in VehicleCategory]
    def start(self,**kwargs):
        payload={'request_id':str(uuid4()),'categories':['B'],'run_type':'search','search_query':'','size':20,**kwargs}
        r=self.client.post('/api/runs',headers=self.headers,json=payload);self.assertEqual(r.status_code,200,r.text);return r.json(),payload
    def test_all_2332_no_answer_leaks_and_paginated_original_identifiers(self):
        first=self.search();self.assertEqual(first['total'],2332);self.assertEqual(len(first['items']),20)
        second=self.search(page=2);self.assertFalse({x['id'] for x in first['items']}&{x['id'] for x in second['items']})
        for key in ['correct_ordinal','is_correct','correct_answer','answer_evidence','local_path','option_texts','body_folded']:self.assertNotIn(key,json.dumps(first))
        exact=self.search(q='33:111',categories='B');self.assertEqual([x['source_key'] for x in exact['items']],['33:111'])
        number=self.search(q='111',categories='B');self.assertTrue(number['items'][0]['source_key'].endswith(':111'))
        self.assertEqual(self.search(q='53:39',categories='D')['total'],1);self.assertEqual(self.search(q='54:24',categories='D')['total'],1)
    def test_words_phrase_option_text_case_and_punctuation(self):
        for text in ['ПІШОХІД','ҐРУНТ','ЇХАТИ','ОБ’ЄКТ']:
            self.assertEqual(self.search(q=text)['total'],self.search(q=text.casefold())['total'])
        option=self.db.execute('''SELECT o.question_id,o.body FROM practice_answer_option o JOIN practice_question q ON q.id=o.question_id
            WHERE length(o.body)>40 AND position(pdr_search_fold(left(o.body,40)) IN pdr_search_fold(q.body))=0 ORDER BY o.question_id,o.ordinal LIMIT 1''').fetchone()
        result=self.search(q=option['body'][:40],match='phrase',page_size=50)
        self.assertIn(option['question_id'],{x['id'] for x in result['items']})
        self.assertTrue(next(x for x in result['items'] if x['id']==option['question_id'])['matched_in_options'])
        for query in ['%', '_',"';DROP TABLE question;--",'\\']:
            self.assertEqual(self.client.get('/api/search/questions',params={'q':query}).status_code,200)
        self.assertEqual(self.client.get('/api/search/questions?match=forged').status_code,422)
        self.assertEqual(self.client.get('/api/search/questions?page_size=2332').status_code,422)
    def test_all_14_categories_counts_match_existing_topics_and_union_has_no_duplicates(self):
        for category in VehicleCategory:
            result=self.search(categories=category.value)
            topics=self.client.get('/api/me/topics',params={'categories':category.value}).json()
            self.assertEqual(result['total'],sum(t['question_count'] for t in topics),category.value)
            self.assertEqual(len({i['id'] for i in result['items']}),len(result['items']))
        union=self.client.get('/api/search/questions',params=[('categories','B'),('categories','D'),('categories','B'),('page_size',50)]).json()
        self.assertEqual(len(union['items']),len({i['id'] for i in union['items']}))
        self.assertGreaterEqual(union['total'],self.search(categories='B')['total'])
        self.assertEqual(self.client.get('/api/search/questions?categories=Z').status_code,422)
    def test_search_run_freezes_all_ids_but_loads_only_a_page_and_is_idempotent(self):
        run,body=self.start(categories=[c.value for c in VehicleCategory],size=2332)
        self.assertEqual(run['session_type'],'search');self.assertEqual(run['question_count'],2332)
        self.assertEqual(len(run['question_ids']),len(set(run['question_ids'])));self.assertEqual(len(run['questions']),20)
        self.assertEqual(run['answers'],[]);self.assertNotIn('correct_ordinal',json.dumps(run['questions']))
        replay=self.client.post('/api/runs',headers=self.headers,json=body).json();self.assertEqual(replay['id'],run['id']);self.assertEqual(replay['question_ids'],run['question_ids'])
        page2=self.client.get('/api/runs/'+run['id'],params={'page':2}).json();self.assertEqual([q['id'] for q in page2['questions']],run['question_ids'][20:40])
        self.assertEqual(page2['question_ids'],run['question_ids'])
        self.assertEqual(self.client.post('/api/runs/'+run['id']+'/finish',headers=self.headers).status_code,200)
    def test_history_filters_bookmarks_statistics_and_duplicate_http_answers(self):
        q=self.db.execute("SELECT id FROM practice_question WHERE source_key='1:1'").fetchone()['id']
        ordinals=self.db.execute('SELECT ordinal,is_correct FROM practice_answer_option WHERE question_id=%s',(q,)).fetchall()
        for correctness in [False,True]:
            run,_=self.start(size=1,focus_question_id=q,search_query='1:1')
            ordinal=next(o['ordinal'] for o in ordinals if o['is_correct']==correctness)
            answer={'run_id':run['id'],'attempt_id':str(uuid4()),'question_id':q,'selected_ordinal':ordinal}
            first=self.client.post('/api/answers',headers=self.headers,json=answer);self.assertEqual(first.status_code,200)
            self.assertEqual(self.client.post('/api/answers',headers=self.headers,json=answer).json(),first.json())
            self.client.post('/api/runs/'+run['id']+'/finish',headers=self.headers)
        self.client.put(f'/api/bookmarks/{q}?categories=B',headers=self.headers)
        for selection,expected in [('all',1),('new',0),('mistakes',1),('correct',1),('saved',1)]:self.assertEqual(self.search(q='1:1',selection_filter=selection)['total'],expected)
        stats=self.client.get('/api/me/statistics?categories=B').json();self.assertEqual(stats['overall'],{'answered_unique':1,'correct_unique':1,'correct_answers':1,'incorrect_answers':1,'bookmarked':1,'completed_exams':0})
        self.assertEqual(stats['selected']['answered_unique'],1)
        history=self.client.get('/api/me/history?categories=B').json();self.assertEqual(history['total'],2);self.assertTrue(all(x['run_type']=='search' for x in history['items']))
        run,_=self.start(size=1,focus_question_id=q,search_query='1:1',selection_filter='saved');self.assertEqual(run['questions'][0]['id'],q)
    def test_persistent_preferences_validation_csrf_revisions_and_profile_isolation(self):
        initial=self.client.get('/api/me/preferences').json();self.assertEqual(initial['question_count'],'20');self.assertFalse(initial['initialized']);self.assertFalse(initial['auto_advance'])
        body={'categories':['D','B','B'],'question_count':'10','auto_advance':True,'sound_enabled':True,'color_scheme':'dark','text_size':'large','expected_revision':0}
        self.assertEqual(self.client.patch('/api/me/preferences',json=body).status_code,403)
        result=self.client.patch('/api/me/preferences',headers=self.headers,json=body);self.assertEqual(result.status_code,200);self.assertEqual(result.json()['categories'],['B','D'])
        self.assertEqual(self.client.patch('/api/me/preferences',headers=self.headers,json=body).status_code,409)
        with TestClient(create_app(Settings(pool_size=1,analytics_origin='test')),cookies=dict(self.client.cookies)) as same:self.assertEqual(same.get('/api/me/preferences').json(),result.json())
        with TestClient(create_app(Settings(pool_size=1,analytics_origin='test'))) as other:
            other.get('/api/session');self.assertEqual(other.get('/api/me/preferences').json()['categories'],[])
        for bad in [{'auto_advance':'true'},{'categories':['Z']},{'color_scheme':'purple'},{'profile_id':str(uuid4()),'text_size':'large'},{'categories':None},{}]:self.assertEqual(self.client.patch('/api/me/preferences',headers=self.headers,json=bad).status_code,422)
        reset=self.client.post('/api/me/preferences/reset',headers=self.headers);self.assertEqual(reset.status_code,200);self.assertEqual(reset.json()['categories'],[]);self.assertEqual(reset.json()['question_count'],'20');self.assertFalse(reset.json()['auto_advance'])
    def test_clear_prepare_and_invalid_confirmations_never_delete_any_rows(self):
        before=bank_snapshot(self.db)
        self.assertEqual(self.client.post('/api/me/progress/prepare',json={'confirmation':'prepare','scope':'tests'}).status_code,403)
        prepared=self.client.post('/api/me/progress/prepare',headers=self.headers,json={'confirmation':'prepare','scope':'tests'});self.assertEqual(prepared.status_code,200)
        token=prepared.json()['confirmation_token'];self.assertEqual(len(token),43)
        self.assertEqual(self.client.post('/api/me/progress/clear',headers=self.headers,json={'scope':'tests','confirmation_token':token,'confirmation_text':'wrong'}).status_code,422)
        with TestClient(create_app(Settings(pool_size=1,analytics_origin='test'))) as other:
            csrf=other.get('/api/session').json()['csrf_token']
            r=other.post('/api/me/progress/clear',headers={'X-CSRF-Token':csrf},json={'scope':'tests','confirmation_token':token,'confirmation_text':'ОЧИСТИТИ'});self.assertEqual(r.status_code,403)
        self.assertEqual(self.client.post('/api/me/progress/clear',headers=self.headers,json={'scope':'tests','confirmation_token':'z'*43,'confirmation_text':'ОЧИСТИТИ'}).status_code,403)
        self.assertEqual(before,bank_snapshot(self.db))
    def test_search_index_exists_and_normalization_matches_python(self):
        for text in ['ҐРУНТ ЇХАТИ ЄДНІСТЬ ІНТЕРВАЛ','об’єкт','  ПІШОХІД\nВЕЛОСИПЕД ']:self.assertEqual(self.db.execute('SELECT pdr_search_fold(%s) n',(text,)).fetchone()['n'],normalize_query(text))
        names={r['indexname'] for r in self.db.execute("SELECT indexname FROM pg_indexes WHERE tablename='question_search_document'")}
        self.assertTrue({'question_search_body','question_search_options','question_search_source'}<=names)

if __name__=='__main__':unittest.main()
