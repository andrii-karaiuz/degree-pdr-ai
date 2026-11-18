"""Real local regulation reads; all segment experiments roll back completely."""
import json,os,sys,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.theory import TheoryStore
from backend.tests.test_database_api import bank_snapshot

@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires the project local DB')
class TheoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(Path.cwd()/'database/scripts'))
        from local_postgres import ProjectPostgres
        cls.db=ProjectPostgres().connect();cls.before=bank_snapshot(cls.db)
        cls.prepared=json.loads(Path('database/generated/theory/prepared.json').read_text(encoding='utf8'))
    @classmethod
    def tearDownClass(cls):
        try:assert cls.before==bank_snapshot(cls.db),'Normative/source or question bank changed'
        finally:cls.db.close()
    def setUp(self):
        self.client=TestClient(create_app(Settings(pool_size=2,analytics_origin='test')));self.client.__enter__()
        self.addCleanup(self.client.__exit__,None,None,None)
        self.headers={'X-CSRF-Token':self.client.get('/api/session').json()['csrf_token']}
    def test_exact_source_content_sections_groups_tables_and_numbering(self):
        catalogue=self.client.get('/api/theory').json()
        self.assertEqual(catalogue['revision']['edition_date'],'2026-10-14')
        self.assertEqual([s['number'] for s in catalogue['sections']],list(range(1,35)))
        total=0
        for expected in self.prepared['document']['sections']:
            section=self.client.get('/api/theory/sections/'+str(expected['number'])).json()['section']
            self.assertEqual(section['title'],expected['title']);self.assertEqual(section['groups'],expected['groups'])
            actual=[{k:b[k] for k in ['position','locator','source_anchor','number','group_code','kind','body','cells']} for b in section['blocks']]
            self.assertEqual(actual,expected['blocks']);total+=len(actual)
        self.assertEqual(total,1578)
        self.assertTrue(any(b['kind']=='table' for s in self.prepared['document']['sections'] for b in s['blocks']))
        for n,groups in [(33,7),(34,2)]:self.assertEqual(len(self.client.get(f'/api/theory/sections/{n}').json()['section']['groups']),groups)
    def test_import_replay_is_idempotent_and_source_revision_mismatch_fails(self):
        from import_theory import import_document
        self.db.execute('SET default_transaction_read_only=off')
        before=bank_snapshot(self.db)
        import_document(self.db,self.prepared['document'],self.prepared['videos']);self.assertEqual(before,bank_snapshot(self.db))
        bad={**self.prepared['document'],'source_sha256':'0'*64}
        with self.assertRaises(ValueError):import_document(self.db,bad,self.prepared['videos'])
        self.assertEqual(before,bank_snapshot(self.db))
    def test_search_pagination_literal_wildcards_and_injection(self):
        upper=self.client.get('/api/theory/search',params={'q':'ВОДІЇВ'}).json()
        lower=self.client.get('/api/theory/search',params={'q':'водіїв'}).json()
        self.assertEqual(upper['total'],lower['total']);self.assertGreater(upper['total'],0)
        first=self.client.get('/api/theory/search',params={'q':'12.4','page_size':2}).json()
        self.assertGreater(first['total'],0);self.assertEqual(len(first['items']),2)
        all_ids=set()
        for page in range(1,(first['total']+1)//2+1):
            items=self.client.get('/api/theory/search',params={'q':'12.4','page_size':2,'page':page}).json()['items']
            self.assertFalse(all_ids&{b['id'] for b in items});all_ids.update(b['id'] for b in items)
        self.assertEqual(len(all_ids),first['total'])
        for q in ['%','_',"';DROP TABLE question;--"]:
            r=self.client.get('/api/theory/search',params={'q':q});self.assertEqual(r.status_code,200)
            expected=self.db.execute('SELECT count(*) n FROM regulation_block WHERE strpos(body,%s)>0 OR strpos(coalesce(number,\'\'),%s)>0',(q,q)).fetchone()['n']
            self.assertEqual(r.json()['total'],expected)
    def test_cookie_owned_bookmarks_progress_font_reopen_and_validation(self):
        block=self.client.get('/api/theory/sections/12').json()['section']['blocks'][0]['id']
        self.assertEqual(self.client.put(f'/api/theory/bookmarks/{block}').status_code,403)
        for _ in range(2):self.assertEqual(self.client.put(f'/api/theory/bookmarks/{block}',headers=self.headers).status_code,200)
        self.assertEqual(self.client.put('/api/theory/progress',headers=self.headers,json={'block_id':block}).status_code,200)
        self.assertEqual(self.client.put('/api/theory/font',headers=self.headers,json={'font_size':24}).status_code,200)
        saved=self.client.get('/api/theory/state').json();self.assertEqual(len(saved['bookmarks']),1)
        self.assertEqual(saved['font_size'],24);self.assertEqual(saved['progress']['block_id'],block)
        with TestClient(create_app(Settings(pool_size=1))) as other:
            other.get('/api/session');self.assertEqual(other.get('/api/theory/state').json()['bookmarks'],[])
            other.cookies.update(self.client.cookies);self.assertEqual(other.get('/api/theory/state').json(),saved)
        for bad in [{'font_size':29},{'font_size':14,'profile_id':'forged'}]:self.assertEqual(self.client.put('/api/theory/font',headers=self.headers,json=bad).status_code,422)
        self.assertEqual(self.client.put('/api/theory/progress',headers=self.headers,json={'block_id':999999999}).status_code,404)
        self.assertEqual(self.client.delete(f'/api/theory/bookmarks/{block}',headers=self.headers).status_code,200)
        self.assertEqual(self.client.get('/api/theory/state').json()['bookmarks'],[])
    def test_all_thirteen_actual_videos_title_mappings_duration_and_safe_embed(self):
        videos=self.client.get('/api/theory/videos').json();self.assertEqual(len(videos),13)
        expected={v['youtube_id']:v for v in self.prepared['videos']}
        for video in videos:
            v=expected[video['youtube_id']];self.assertEqual(video['title'],v['title']);self.assertEqual(video['duration_seconds'],v['duration_seconds'])
            self.assertEqual([str(m['group_code'] or m['section_number']) for m in video['mappings']],sorted(v['mapping'],key=lambda x:[int(y) for y in x.split('.')]))
            detail=self.client.get(f'/api/theory/videos/{video["id"]}?start=10').json()
            self.assertIn('/embed/'+video['youtube_id']+'?start=10',detail['embed_url']);self.assertEqual(detail['segments'],[])
            self.assertEqual(self.client.get(f'/api/theory/videos/{video["id"]}?start=9999999').status_code,422)
        held={v['youtube_id'] for v in videos if v['mapping_status']=='needs_review'}
        self.assertEqual(held,{'jiN_gq0SJmY','S6PG8fLn7lM'})
    def test_timestamp_drafts_verified_link_and_edit_are_transactional_only(self):
        from manage_theory_segments import save_segment
        self.db.execute('SET default_transaction_read_only=off')
        class Pool:
            def connection(pool):
                from contextlib import nullcontext
                return nullcontext(self.db)
        with self.db.transaction(force_rollback=True):
            # Editorial publication grows independently of this timestamp test.
            # Choose an unused question/block pair. Other normative links may
            # exist; none should be assumed first in an unordered query.
            fixture_question=self.db.execute('''SELECT q.id,q.source_key FROM practice_question q
                WHERE NOT EXISTS (SELECT 1 FROM regulation_question r
                    JOIN regulation_block b ON b.id=r.block_id
                    JOIN regulation_section s ON s.id=b.section_id
                    JOIN regulation_revision v ON v.id=b.revision_id
                    WHERE r.question_id=q.id AND s.number=1 AND b.number='1.1' AND v.is_current)
                ORDER BY q.id LIMIT 1''').fetchone()
            self.assertIsNotNone(fixture_question)
            args=dict(youtube_id='C2BBKodAOFw',start=10,end=20,section=1,point='1.1',evidence='SYNTHETIC TEST FIXTURE; not a real content confirmation')
            draft=save_segment(self.db,**args)
            vid=self.db.execute('SELECT id FROM video_lecture WHERE youtube_id=%s',(args['youtube_id'],)).fetchone()['id']
            store=TheoryStore(Pool());self.assertEqual(store.video(vid,0)['segments'],[])
            previous_links={r['block_id'] for r in store.question_links(fixture_question['id'])}
            args.update(verified=True,segment_id=draft['segment_id'],question=fixture_question['source_key'])
            verified=save_segment(self.db,**args);self.assertEqual(verified['status'],'verified')
            self.assertEqual(store.video(vid,10)['segments'][0]['start_seconds'],10)
            links=store.question_links(fixture_question['id'])
            self.assertEqual({r['block_id'] for r in links},previous_links|{verified['block_id']})
            created=next(r for r in links if r['block_id']==verified['block_id'])
            self.assertEqual(created['segments'][0]['start_seconds'],10)
            args.pop('question');args['start']=11;args['end']=21
            self.assertEqual(save_segment(self.db,**args)['segment_id'],draft['segment_id'])
            self.assertEqual(store.video(vid,11)['segments'][0]['start_seconds'],11)
            with self.assertRaises(ValueError):save_segment(self.db,**{**args,'start':999999})
        self.assertEqual(self.db.execute('SELECT count(*) n FROM video_segment').fetchone()['n'],0)
    def test_future_transcript_candidates_require_manual_review_before_publication(self):
        import psycopg
        self.db.execute('SET default_transaction_read_only=off')
        with self.db.transaction(force_rollback=True):
            video=self.db.execute('SELECT id FROM video_lecture ORDER BY id LIMIT 1').fetchone()['id']
            block=self.db.execute('SELECT id FROM regulation_block ORDER BY id LIMIT 1').fetchone()['id']
            transcript=self.db.execute("INSERT INTO lecture_transcription(video_id,source_sha256,engine,model_name) VALUES(%s,%s,'whisper','SYNTHETIC TEST ONLY') RETURNING id",(video,'0'*64)).fetchone()['id']
            chunk=self.db.execute("INSERT INTO lecture_transcript_chunk(transcription_id,position,start_ms,end_ms,body) VALUES(%s,1,0,1000,'Synthetic fixture, not real speech') RETURNING id",(transcript,)).fetchone()['id']
            candidate=self.db.execute("INSERT INTO lecture_rule_candidate(chunk_id,block_id,evidence) VALUES(%s,%s,'{}') RETURNING id",(chunk,block)).fetchone()['id']
            with self.assertRaises(psycopg.errors.CheckViolation),self.db.transaction():
                self.db.execute("UPDATE lecture_rule_candidate SET status='approved',reviewed_at=clock_timestamp() WHERE id=%s",(candidate,))
            with self.assertRaises(psycopg.errors.RaiseException),self.db.transaction():
                self.db.execute("INSERT INTO video_segment(video_id,start_seconds,review_status) VALUES(%s,1,'verified')",(video,))
            with self.assertRaises(psycopg.errors.RaiseException),self.db.transaction():
                self.db.execute("UPDATE regulation_block SET body='Changed' WHERE id=%s",(block,))
        self.assertEqual(self.db.execute('SELECT count(*) n FROM lecture_transcription').fetchone()['n'],0)

if __name__=='__main__':unittest.main()
