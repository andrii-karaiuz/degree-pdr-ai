"""Category-scoped public search. Keys and explanations require an answered practice question."""
import hashlib,json,os,random,sys,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app.main import create_app
from backend.app.search import question_identifier
from backend.app.question_review import content_fingerprint,audit_catalog

KEYS={'33:293':(1359,5,5),'43:34':(1815,3,2),'51:35':(2070,2,3),
      '55:4':(2227,2,4),'55:24':(2247,2,3),'56:17':(2270,1,1)}


class SourceIdentifierTests(unittest.TestCase):
    def test_dotted_questions_and_subsections_have_unambiguous_last_separator(self):
        for query in ('53:37','53.37','53 37','53: 37','53. 37'):
            self.assertEqual(question_identifier(query),'53:37')
        for section in ('8.1','8.2','16.1','16.2'):
            self.assertIsNone(question_identifier(section))
            for query in (section+':23',section+'.23',section+' 23',section+': 23',section+'. 23'):
                self.assertEqual(question_identifier(query),section+':23')
        for query in ('16..1.23','53.37 текст','53:37.','53. 37.1','16.1.2:3.4'):
            self.assertIsNone(question_identifier(query))
    def test_exact_source_identifiers_and_spaces(self):
        for value in ('33:293','33 293','33: 293',' 33 : 293 '):self.assertEqual(question_identifier(value),'33:293')
        self.assertEqual(question_identifier('16.2 1'),'16.2:1')
        for value in ('293','який знак','33:293 знак','33:293:2','33 293 4',"33:293' OR true"):
            self.assertIsNone(question_identifier(value))

    def test_audit_fingerprint_includes_options_and_original_images(self):
        options=[{'ordinal':1,'body':'a'},{'ordinal':2,'body':'b'}];images=[{'ordinal':1,'sha256':'a'*64}]
        first=content_fingerprint('body',options,images)
        self.assertNotEqual(first,content_fingerprint('body',list(reversed(options)),images))
        self.assertNotEqual(first,content_fingerprint('changed',options,images))
        self.assertNotEqual(first,content_fingerprint('body',options,[{'ordinal':1,'sha256':'b'*64}]))


@unittest.skipUnless(os.environ.get('PDR_RUN_SEARCH_REVIEW_TESTS')=='1','Requires dedicated question-search disposable DB')
class QuestionReviewDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'database/scripts'))
        from question_search_isolated import prepare,settings,isolation
        prepare();cls.settings=settings();cls.connect=staticmethod(isolation.connect)

    def setUp(self):
        self.client=TestClient(create_app(self.settings));self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.csrf={'X-CSRF-Token':self.client.get('/api/session').json()['csrf_token']}

    def snapshot(self):
        from question_search_isolated import isolation
        from psycopg import sql
        with self.connect() as c,c.transaction():
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            return {table:c.execute(sql.SQL("SELECT md5(coalesce(string_agg(to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text),'')) h FROM {} t").format(sql.Identifier(table))).fetchone()['h']
                for table in sorted(isolation.PERSONAL|{'question','answer_option','question_explanation','regulation_block','media_asset'})}

    def search(self,q,**params):
        response=self.client.get('/api/search/questions',params={'q':q,'categories':'B',**params})
        self.assertEqual(response.status_code,200,response.text);return response.json()

    def test_six_ids_three_formats_respect_categories_and_do_not_reveal_keys(self):
        before=self.snapshot()
        categories={'33:293':'B','43:34':'A','51:35':'C','55:4':'D','55:24':'D','56:17':'BE'}
        for key,(qid,saved,proposed) in KEYS.items():
            for query in (key,key.replace(':',' '),key.replace(':',': '),key.replace(':','.'),key.replace(':','. ')):
                own=self.search(query,categories=categories[key])
                self.assertEqual([(q['id'],q['source_key']) for q in own['items']],[(qid,key)])
                public=self.search(query)
                if categories[key]!='B':
                    self.assertEqual(public['items'],[]);self.assertEqual(public['excluded_by'],'category')
                    self.assertNotIn('exact_match',public)
                for field in ('correct_ordinal','is_correct','proposed_ordinal','local_path','sha256','audit'):
                    self.assertNotIn(field,json.dumps(public))
            self.assertEqual(self.client.get('/api/question-review/'+key).status_code,404)
        self.assertEqual(before,self.snapshot())

    def test_subsection_number_is_not_a_question_and_dots_lookup_exact_real_ids(self):
        before=self.snapshot()
        for section in ('8.1','8.2','16.1','16.2'):
            page=self.search(section)
            self.assertGreater(page['total'],0)
            self.assertTrue(all(q['source_key'].startswith(section+':') for q in page['items']))
            sample=page['items'][0]
            for query in (sample['source_key'],sample['source_key'].replace(':','.'),sample['source_key'].replace(':','. ')):
                exact=self.search(query);self.assertEqual([q['id'] for q in exact['items']],[sample['id']])
        for query in ('53:37','53.37','53 37','53: 37','53. 37'):
            page=self.search(query,categories='D');self.assertEqual([q['id'] for q in page['items']],[2181])
            restricted=self.search(query,categories='B');self.assertEqual(restricted['items'],[])
            self.assertEqual(restricted['excluded_by'],'category')
        self.assertGreater(self.search('забороняє зупинку')['total'],0)
        self.assertEqual(before,self.snapshot())

    def test_no_categories_and_history_filter_are_not_automatically_expanded(self):
        before=self.snapshot()
        empty=self.client.get('/api/search/questions',params={'q':'33:293'}).json()
        self.assertEqual(empty['items'],[]);self.assertTrue(empty['category_required'])
        saved=self.search('33:293',selection_filter='saved')
        self.assertEqual(saved['items'],[]);self.assertEqual(saved['excluded_by'],'history')
        self.assertEqual(len(self.search('33:293')['items']),1)
        self.assertEqual(before,self.snapshot())

    def test_key_and_explanation_are_available_only_after_answering_normal_test(self):
        from uuid import uuid4
        response=self.client.post('/api/runs',headers=self.csrf,json={'request_id':str(uuid4()),'categories':['B'],
            'run_type':'search','search_query':'33: 293','focus_question_id':1359,'size':1})
        self.assertEqual(response.status_code,200,response.text);run=response.json()
        self.assertEqual(run['questions'][0]['source_key'],'33:293')
        for field in ('correct_ordinal','is_correct','audit','proposed_ordinal'):self.assertNotIn(field,json.dumps(run))
        path=f'/api/runs/{run["id"]}/questions/1359/explanation'
        self.assertEqual(self.client.get(path).status_code,403)
        answered=self.client.post('/api/answers?categories=B',headers=self.csrf,json={'run_id':run['id'],
            'attempt_id':str(uuid4()),'question_id':1359,'selected_ordinal':5})
        self.assertEqual(answered.status_code,200,answered.text);self.assertEqual(answered.json()['correct_ordinal'],5)
        self.assertEqual(self.client.get(path).status_code,200)
        denied=self.client.post('/api/runs',headers=self.csrf,json={'request_id':str(uuid4()),'categories':['B'],
            'run_type':'search','search_query':'43:34','focus_question_id':1815,'size':1})
        self.assertEqual(denied.status_code,409)

    def test_active_exam_blocks_practice_answers_explanations_and_key_review(self):
        from uuid import uuid4
        run=self.client.post('/api/runs',headers=self.csrf,json={'request_id':str(uuid4()),'categories':['B'],
            'run_type':'search','search_query':'33:293','size':1}).json()
        exam=self.client.post('/api/exams',headers=self.csrf,json={'request_id':str(uuid4()),'category':'B'})
        self.assertEqual(exam.status_code,200,exam.text)
        try:
            for key in KEYS:
                self.assertNotIn('correct_ordinal',json.dumps(self.search(key)))
                self.assertEqual(self.client.get('/api/question-review/'+key).status_code,404)
            start=self.client.post('/api/runs',headers=self.csrf,json={'request_id':str(uuid4()),'categories':['B'],
                'run_type':'search','search_query':'33:293','size':1});self.assertEqual(start.status_code,409)
            answer=self.client.post('/api/answers?categories=B',headers=self.csrf,json={'run_id':run['id'],
                'attempt_id':str(uuid4()),'question_id':1359,'selected_ordinal':5});self.assertEqual(answer.status_code,409)
            self.assertNotIn('correct_ordinal',answer.text)
            self.assertEqual(self.client.get(f'/api/runs/{run["id"]}/questions/1359/explanation').status_code,403)
        finally:self.client.post('/api/exams/'+exam.json()['id']+'/finish',headers=self.csrf)

    def test_random_ids_text_search_unknown_ids_and_explicit_all_categories(self):
        from backend.app.categories import VehicleCategory
        with self.connect() as c:rows=c.execute('SELECT id,source_key FROM practice_question ORDER BY id').fetchall()
        for row in random.Random(20261116).sample(rows,20):
            page=self.search(row['source_key'],categories=[c.value for c in VehicleCategory])
            self.assertEqual(page['items'][0]['id'],row['id'])
        text=self.search('забороняє зупинку');self.assertGreater(text['total'],0)
        self.assertTrue(any(q['source_key']=='33:293' for q in text['items']))
        self.assertEqual(self.search('',categories=[c.value for c in VehicleCategory])['total'],2332)
        self.assertIsNone(self.search('999:999')['excluded_by'])
