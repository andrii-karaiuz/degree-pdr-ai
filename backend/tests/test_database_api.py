"""Opt-in API tests against the existing local database. All SQL is read-only."""
import hashlib,json,os,unittest
from collections import Counter
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from psycopg import sql
from fastapi.testclient import TestClient
from backend.app.main import create_app
from backend.app.config import Settings
from backend.app.answers import NoopHistory
from backend.app.categories import VehicleCategory


def snapshot(conn):
    result={}
    for row in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"):
        name=row['tablename'];rows=conn.execute(sql.SQL('SELECT * FROM {}').format(sql.Identifier(name))).fetchall()
        encoded=sorted(json.dumps(r,sort_keys=True,ensure_ascii=False,default=str) for r in rows)
        result[name]=(len(rows),hashlib.sha256('\n'.join(encoded).encode()).hexdigest())
    return result


def bank_snapshot(conn):
    mutable={'anonymous_profile','learning_run','learning_run_question','learning_attempt','learning_bookmark','exam_attempt','regulation_bookmark','regulation_progress','regulation_preference','user_preference','progress_clear_challenge','cleared_run_request'}
    return {k:v for k,v in snapshot(conn).items() if k not in mutable}


@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Set PDR_RUN_DB_TESTS=1 to test the existing local PostgreSQL')
class DatabaseAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings=Settings();cls.db=psycopg.connect(**cls.settings.connection_kwargs(),row_factory=dict_row,autocommit=True)
        assert cls.db.info.dbname=='degree_pdr_ai' and cls.db.info.host=='127.0.0.1' and cls.db.info.port==55432
        cls.before=bank_snapshot(cls.db);cls.client=TestClient(create_app(cls.settings,history=NoopHistory()));cls.client.__enter__()
    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None,None,None)
        try:assert cls.before==bank_snapshot(cls.db),'API or tests changed bank data'
        finally:cls.db.close()
    def test_health_real_db_and_readonly_session(self):
        self.assertEqual(self.client.get('/api/health').status_code,200)
        self.assertEqual(self.db.execute('SHOW default_transaction_read_only').fetchone()['default_transaction_read_only'],'on')
    def test_all_active_questions_pagination_and_no_answer_leaks(self):
        filters=[('categories',c.value) for c in VehicleCategory]+[('mode','exam')]
        topics=self.client.get('/api/topics',params=filters).json();self.assertEqual(len(topics),72);self.assertEqual(sum(t['question_count'] for t in topics),2330)
        seen=set();images=set()
        for topic in topics:
            found=0;page=1
            while True:
                r=self.client.get('/api/questions',params=filters+[('topic_id',topic['id']),('page',page),('page_size',100)]);self.assertEqual(r.status_code,200)
                for field in ['is_correct','correct_ordinal','answer_evidence','local_path','source_json','sha256']:self.assertNotIn(field,r.text)
                payload=r.json();self.assertEqual(payload['total'],topic['question_count'])
                for q in payload['items']:
                    self.assertNotIn(q['id'],seen);seen.add(q['id']);found+=1
                    self.assertNotIn(q['source_key'],{'53:39','54:24'})
                    self.assertEqual([o['ordinal'] for o in q['options']],list(range(1,len(q['options'])+1)))
                    images.update(i['url'] for i in q['images'])
                if page>=payload['total_pages']:break
                page+=1
            self.assertEqual(found,topic['question_count'])
        self.assertEqual(len(seen),2330);self.assertEqual(len(images),1166)
    def test_valid_wrong_and_invalid_answers_against_actual_key(self):
        q=self.db.execute('SELECT id FROM active_question ORDER BY id LIMIT 1').fetchone()['id']
        rows=self.db.execute('SELECT ordinal,body,is_correct FROM answer_option WHERE question_id=%s ORDER BY ordinal',(q,)).fetchall()
        correct=next(o for o in rows if o['is_correct']);wrong=next(o for o in rows if not o['is_correct'])
        for option,expected in [(correct,True),(wrong,False)]:
            r=self.client.post('/api/answers',json={'question_id':q,'selected_ordinal':option['ordinal'],'elapsed_ms':500})
            self.assertEqual(r.status_code,200);self.assertEqual(r.json()['is_correct'],expected)
            self.assertEqual(r.json()['correct_answer'],{'ordinal':correct['ordinal'],'body':correct['body']});self.assertFalse(r.json()['history_saved'])
        invalid=self.client.post('/api/answers',json={'question_id':q,'selected_ordinal':5});self.assertEqual(invalid.status_code,422)
    def test_external_entries_remain_unavailable(self):
        held=self.db.execute("SELECT source_key,question_id,payload->>'status' AS status,ready_for_use FROM bank_record_review WHERE source_key IN ('53:39','54:24')").fetchall()
        self.assertEqual(len(held),2)
        for row in held:self.assertIsNone(row['question_id']);self.assertFalse(row['ready_for_use']);self.assertEqual(row['status'],'confirmed_external')
        r=self.client.post('/api/answers',json={'question_id':9223372036854775807,'selected_ordinal':1});self.assertEqual(r.status_code,404)
    def test_every_registered_image_matches_database_hash(self):
        rows=self.db.execute('SELECT id,sha256 FROM media_asset ORDER BY id').fetchall();self.assertEqual(len(rows),1166)
        for row in rows:
            r=self.client.get('/api/images/'+str(row['id']));self.assertEqual(r.status_code,200)
            self.assertEqual(hashlib.sha256(r.content).hexdigest(),row['sha256']);self.assertTrue(r.headers['content-type'].startswith('image/'))


if __name__=='__main__':unittest.main()
