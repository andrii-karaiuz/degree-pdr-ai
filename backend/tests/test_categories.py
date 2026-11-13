"""Read-only integration of category filters against independently audited headings."""
import itertools,json,os,unittest
from pathlib import Path
from fastapi.testclient import TestClient
import psycopg
from psycopg.rows import dict_row
from backend.app.config import Settings,PROJECT_ROOT
from backend.app.main import create_app
from backend.app.categories import VehicleCategory,category_codes
from backend.app.answers import NoopHistory
from backend.tests.test_database_api import bank_snapshot


class CategoryValidationTests(unittest.TestCase):
    def test_canonical_unique_order(self):
        self.assertEqual(category_codes([VehicleCategory.B,VehicleCategory.A,VehicleCategory.B]),['A','B'])
    def test_invalid_filter_is_rejected_before_database_access(self):
        from backend.tests.test_api import FakeRepository
        with TestClient(create_app(Settings(_env_file=None),FakeRepository(None))) as client:
            for path in ['/api/topics','/api/questions?topic_id=11','/api/answers']:
                for code in ['Z','A2','b','B,B1','',"B'); DROP TABLE question;--"]:
                    r=client.post(path,params={'categories':code},json={'question_id':7,'selected_ordinal':1}) if path=='/api/answers' else client.get(path,params={'categories':code})
                    self.assertEqual(r.status_code,422)
            self.assertEqual(client.get('/api/topics',params=[('categories','A')]*29).status_code,422)


@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Set PDR_RUN_DB_TESTS=1 for the existing local DB')
class CategoryDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings=Settings();cls.db=psycopg.connect(**cls.settings.connection_kwargs(),autocommit=True,row_factory=dict_row)
        assert (cls.db.info.host,cls.db.info.port,cls.db.info.dbname)==('127.0.0.1',55432,'degree_pdr_ai')
        cls.before=bank_snapshot(cls.db)
        mapping=json.loads((PROJECT_ROOT/'database/generated/category-mapping-v1/mapping.json').read_text(encoding='utf-8'))
        cls.mapping=mapping['topics'];cls.codes=[c.value for c in VehicleCategory]
        cls.rows=cls.db.execute('SELECT q.id,q.source_key,q.topic_id,t.code FROM practice_question q JOIN topic t ON t.id=q.topic_id').fetchall()
        cls.by_code={t['topic_code']:t for t in cls.mapping}
        cls.client=TestClient(create_app(cls.settings,history=NoopHistory()));cls.client.__enter__()
    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None,None,None)
        try:assert cls.before==bank_snapshot(cls.db),'Category API/tests changed bank tables'
        finally:cls.db.close()
    def expected(self,codes):
        return {r['id'] for r in self.rows if self.by_code[r['code']]['scope']=='common' or set(codes)&set(self.by_code[r['code']]['categories'])}
    def params(self,codes):return [('categories',c) for c in codes]
    def test_mapping_covers_65_topics_and_only_explicit_categories(self):
        self.assertEqual(len(self.mapping),65)
        self.assertEqual(sum(t['scope']=='common' for t in self.mapping),41)
        self.assertEqual(sum(t['scope']=='specific' for t in self.mapping),24)
        self.assertTrue(all(t['visual_review']=='verified' for t in self.mapping))
        self.assertEqual(len(self.rows),2332)
        self.assertEqual({r['code'] for r in self.db.execute('SELECT code FROM vehicle_category')},set(self.codes))
        self.assertFalse(self.db.execute("SELECT 1 FROM topic_category_scope WHERE scope='needs_review'").fetchone())
    def test_no_selection_is_common_only(self):
        r=self.client.get('/api/topics');self.assertEqual(r.status_code,200)
        self.assertEqual(len(r.json()),41);self.assertEqual(sum(t['question_count'] for t in r.json()),1697)
        topic=self.db.execute("SELECT id FROM topic WHERE code='44'").fetchone()['id']
        self.assertEqual(self.client.get('/api/questions',params={'topic_id':topic}).json()['total'],0)
        q=next(r for r in self.rows if r['code']=='44')
        answer=self.client.post('/api/answers',json={'question_id':q['id'],'selected_ordinal':1})
        self.assertEqual(answer.status_code,404);self.assertNotIn('correct',answer.text)
    def test_category_summary_matches_each_filtered_topic_count(self):
        summary=self.client.get('/api/categories').json();self.assertEqual([s['code'] for s in summary],self.codes)
        for category in summary:
            with self.subTest(category=category['code']):
                topics=self.client.get('/api/topics',params={'categories':category['code']}).json()
                self.assertEqual(len(topics),category['topic_count']);self.assertEqual(len(topics),45)
                self.assertEqual(sum(t['question_count'] for t in topics),category['question_count'])
                self.assertEqual(category['question_count'],len(self.expected([category['code']])))
    def test_all_14_categories_full_pagination_and_exact_membership(self):
        for code in self.codes:
            seen=set();params=self.params([code])
            for topic in self.client.get('/api/topics',params=params).json():
                found=[];page=1
                while True:
                    r=self.client.get('/api/questions',params=params+[('topic_id',topic['id']),('page',page),('page_size',100)])
                    self.assertEqual(r.status_code,200);payload=r.json()
                    self.assertEqual(payload['total'],topic['question_count'])
                    self.assertEqual(payload['total_pages'],(payload['total']+99)//100)
                    self.assertNotIn('correct_ordinal',r.text);self.assertNotIn('is_correct',r.text)
                    found.extend(q['id'] for q in payload['items'])
                    if page>=payload['total_pages']:break
                    page+=1
                self.assertEqual(len(found),len(set(found)));self.assertEqual(len(found),topic['question_count'])
                self.assertFalse(seen&set(found));seen.update(found)
                empty=self.client.get('/api/questions',params=params+[('topic_id',topic['id']),('page',page+1),('page_size',100)]).json()
                self.assertEqual(empty['items'],[]);self.assertEqual(empty['total'],topic['question_count'])
            self.assertEqual(seen,self.expected([code]),code)
    def test_every_pair_and_all_categories_union_without_duplicates(self):
        for codes in [*itertools.combinations(self.codes,2),tuple(self.codes),('A','A1','B','BE'),('D','D1','DE','D1E')]:
            topics=self.client.get('/api/topics',params=self.params(codes)).json()
            self.assertEqual(len({t['id'] for t in topics}),len(topics))
            self.assertEqual(sum(t['question_count'] for t in topics),len(self.expected(codes)),codes)
            actual={r['id'] for r in self.db.execute('SELECT q.id FROM practice_question q WHERE question_matches_categories(q.id,%s::text[])',(list(codes),))}
            self.assertEqual(actual,set().union(*(self.expected([code]) for code in codes)))
        self.assertEqual(len(self.expected(self.codes)),2332)
        self.assertEqual(self.client.get('/api/topics',params=self.params(['B','B'])).json(),self.client.get('/api/topics',params=self.params(['B'])).json())
        self.assertEqual(self.expected(['A']),self.expected(['A1']))
        self.assertNotEqual(self.expected(['B']),self.expected(['BE']))
    def test_filtered_answers_allow_selected_and_refuse_unselected(self):
        question=next(q for q in self.rows if q['code']=='44')
        ordinal=self.db.execute('SELECT ordinal FROM answer_option WHERE question_id=%s AND is_correct',(question['id'],)).fetchone()['ordinal']
        for codes,expected in [(['B'],200),(['B1'],200),(['A','B'],200),(['BE'],404),(['A'],404)]:
            r=self.client.post('/api/answers',params=self.params(codes),json={'question_id':question['id'],'selected_ordinal':ordinal})
            self.assertEqual(r.status_code,expected)
            if expected==200:self.assertTrue(r.json()['is_correct'])
            else:self.assertNotIn('correct',r.text)
    def test_external_questions_never_activated(self):
        for r in self.db.execute("SELECT source_key,payload->>'status' AS status,ready_for_use,question_id FROM bank_record_review WHERE source_key IN ('53:39','54:24')"):
            self.assertEqual(r['status'],'confirmed_external');self.assertFalse(r['ready_for_use']);self.assertIsNone(r['question_id'])
        self.assertFalse(self.db.execute("SELECT 1 FROM active_question WHERE source_key IN ('53:39','54:24')").fetchone())


if __name__=='__main__':unittest.main()
