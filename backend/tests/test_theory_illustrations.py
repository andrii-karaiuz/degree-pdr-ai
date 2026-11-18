"""Artwork permission/path guards. Synthetic test metadata always rolls back."""
import hashlib,json,os,sys,tempfile,unittest
from pathlib import Path
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.app.theory import TheoryStore,theory_router
from backend.app.theory_illustrations import TheoryImageStore,svg_dimensions,safe_source,public_illustrations
from backend.app.media import ImageUnavailable

class ImageGuards(unittest.TestCase):
    def test_svg_rejects_active_and_external_content(self):
        valid=b'<svg xmlns="http://www.w3.org/2000/svg" width="60" height="90"><title>Synthetic test only</title></svg>'
        self.assertEqual(svg_dimensions(valid),(60,90))
        styled=b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 42.5 13.7"><style>.s{fill:#fff;clip-path:url(#local)}</style><path class="s"/></svg>'
        self.assertEqual(svg_dimensions(styled),(425,137))
        for css in [b'@import "https://example.org/a";',b'.s{fill:url(https://example.org/a)}',b'.s{fill:url(data:image/png;base64,AAAA)}',b'.s{width:expression(alert(1))}',b'@\\69mport "a";']:
            with self.assertRaises(ImageUnavailable):svg_dimensions(styled.replace(b'.s{fill:#fff;clip-path:url(#local)}',css))
        for fragment in [b'<script/>',b'<foreignObject/>',b'<image href="https://example.org/pixel"/>',b'<path onclick="alert(1)"/>',b'<use href="//example.org/a"/>',b'<path fill="url(https://example.org/pixel)"/>']:
            with self.subTest(fragment=fragment),self.assertRaises(ImageUnavailable):svg_dimensions(valid.replace(b'</svg>',fragment+b'</svg>'))
        for data in [b'<!DOCTYPE svg>'+valid,b'<svg/>',b'not svg']:
            with self.assertRaises(ImageUnavailable):svg_dimensions(data)
    def test_local_svg_status_hash_dimensions_and_path_boundaries(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()/'database/generated') as folder:
            root=Path(folder);assets=root/'assets';assets.mkdir()
            data=b'<svg xmlns="http://www.w3.org/2000/svg" width="60" height="90"/>'
            (assets/'test.svg').write_bytes(data);(root/'outside.svg').write_bytes(data)
            asset={'status':'approved','local_path':'assets/test.svg','sha256':hashlib.sha256(data).hexdigest(),'width':60,'height':90};store=TheoryImageStore(assets,root)
            self.assertEqual(store.read(asset),(data,'image/svg+xml'))
            for diff in [{'status':'needs_permission'},{'status':'unavailable'},{'sha256':'0'*64},{'height':91},{'local_path':'outside.svg'},{'local_path':'assets/../outside.svg'},{'local_path':'C:\\secret.svg'},{'local_path':'../x.svg'}]:
                with self.subTest(diff=diff),self.assertRaises(ImageUnavailable):store.read({**asset,**diff})
    def test_links_and_metadata_never_expose_local_paths_or_remote_embeds(self):
        for url in ['javascript:alert(1)','http://example.org/a','//example.org/a','https://user:secret@example.org/a','https://example.org:8000/a']:
            self.assertFalse(safe_source(url))
        self.assertTrue(safe_source('https://example.org/source'))
        row={'id':1,'block_id':2,'point_code':'1.10','title':'Synthetic','source_url':'https://example.org/a','copyright_holder':'Synthetic','usage_permission':'Not granted','status':'needs_permission','permission_url':None,'local_path':'private/file.jpg'}
        item=public_illustrations([row])[2][0];self.assertIsNone(item['url']);self.assertNotIn('local_path',item)

@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires owned local database')
class IllustrationDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(Path.cwd()/'database/scripts'))
        from local_postgres import ProjectPostgres
        from backend.tests.test_database_api import bank_snapshot
        cls.snapshot=staticmethod(bank_snapshot);cls.db=ProjectPostgres().connect();cls.db.execute('SET default_transaction_read_only=off');cls.before=cls.snapshot(cls.db)
    @classmethod
    def tearDownClass(cls):
        try:assert cls.before==cls.snapshot(cls.db),'Bank/source changed during illustration tests'
        finally:cls.db.close()
    def test_catalog_replay_and_bad_bindings_roll_back(self):
        import psycopg
        from import_theory_illustrations import import_catalog
        data=json.loads(Path('database/generated/theory-illustrations/section-1/catalog.json').read_text(encoding='utf8'))
        before=self.snapshot(self.db)
        with self.db.transaction(force_rollback=True):
            first=import_catalog(self.db,data);second=import_catalog(self.db,data);self.assertEqual(first,second)
            self.assertEqual(len(first),178)
            row=data['items'][0]
            for diff in [{'body_sha256':'0'*64},{'locator':'missing'},{'point_code':'2.1'},{'source_url':'javascript:alert(1)'},{'status':'approved','review_note':None}]:
                bad={**data,'items':[{**row,**diff,'code':'synthetic-invalid-test'}]}
                with self.subTest(diff=diff),self.assertRaises((ValueError,ImageUnavailable)),self.db.transaction():import_catalog(self.db,bad)
            with self.assertRaises(psycopg.errors.RaiseException),self.db.transaction():
                self.db.execute("UPDATE regulation_illustration SET point_code='2.1' WHERE id=%s",(first[0],))
            with self.assertRaises((psycopg.errors.CheckViolation,psycopg.errors.RaiseException)),self.db.transaction():
                self.db.execute("UPDATE regulation_illustration SET review_note=NULL WHERE id=%s",(first[0],))
        self.assertEqual(before,self.snapshot(self.db))
    def test_public_api_hides_restricted_bytes_and_other_sections_are_untouched(self):
        class Pool:
            def connection(pool):return nullcontext(self.db)
        store=TheoryStore(Pool());doc=store.section(1)
        images=[i for b in doc['section']['blocks'] for i in b['illustrations']]
        self.assertEqual(len(images),173);self.assertEqual(sum(bool(i['url']) for i in images),173)
        marking_catalog=json.loads(Path('database/generated/theory-illustrations/section-34/catalog.json').read_text(encoding='utf8'))
        marking_blocks=store.section(34)['section']['blocks']
        self.assertEqual(sum(len(b['illustrations']) for b in marking_blocks),sum(r['status']=='approved' for r in marking_catalog['items']))
        app=FastAPI();app.include_router(theory_router(lambda:None,lambda:None,lambda:SimpleNamespace(pool=Pool())))
        with TestClient(app) as client:
            for i in images:
                response=client.get(f'/api/theory/illustrations/{i["id"]}')
                self.assertEqual(response.status_code,200 if i['status']=='approved' else 404)
                if i['status']=='approved':
                    from PIL import Image
                    import io
                    with Image.open(io.BytesIO(response.content)) as picture:
                        self.assertEqual(picture.size,(i['width'],i['height']));picture.verify()
            self.assertEqual(client.get('/api/theory/illustrations/999999999').status_code,404)
    def test_approved_fixture_serves_only_matching_file_and_withdrawal_blocks_it(self):
        import psycopg
        from prepare_theory_illustrations import digest
        from import_theory_illustrations import import_catalog
        with tempfile.TemporaryDirectory(dir=Path.cwd()/'database/generated') as folder,self.db.transaction(force_rollback=True):
            root=Path(folder);data=b'<svg xmlns="http://www.w3.org/2000/svg" width="60" height="90"><title>SYNTHETIC TEST ONLY</title></svg>';(root/'test.svg').write_bytes(data)
            row=self.db.execute('SELECT b.*,r.edition_date,r.source_sha256 FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id JOIN regulation_revision r ON r.id=b.revision_id WHERE s.number=1 AND b.number=\'1.2\' AND r.is_current').fetchone()
            fixture={'code':'synthetic-api-fixture','point_code':'1.2','locator':row['locator'],'body_sha256':digest(row['body']),'title':'SYNTHETIC TEST ONLY','source_url':'https://example.org/fixture.svg','copyright_holder':'SYNTHETIC','usage_permission':'SYNTHETIC test evidence, not real artwork','permission_url':'https://example.org/permission','local_path':'test.svg','status':'approved','sha256':hashlib.sha256(data).hexdigest(),'width':60,'height':90,'review_note':'SYNTHETIC test only, always rolled back','reviewed_at':'2026-11-13T12:00:00+00:00'}
            catalog={'format':'degree-pdr-illustrations/1','section':1,'edition_date':str(row['edition_date']),'source_sha256':row['source_sha256'],'items':[fixture]}
            image_store=TheoryImageStore(root,root)
            class Pool:
                def connection(pool):return nullcontext(self.db)
            app=FastAPI();app.include_router(theory_router(lambda:None,lambda:None,lambda:SimpleNamespace(pool=Pool())))
            with patch('import_theory_illustrations.TheoryImageStore',return_value=image_store),patch('backend.app.theory.TheoryImageStore',return_value=image_store),patch('backend.app.theory_illustrations.TheoryImageStore',return_value=image_store):
                identity=import_catalog(self.db,catalog)[0];self.assertEqual(import_catalog(self.db,catalog),[identity])
                with TestClient(app) as client:
                    response=client.get(f'/api/theory/illustrations/{identity}');self.assertEqual(response.status_code,200);self.assertEqual(response.content,data)
                    self.assertIn('sandbox',response.headers['content-security-policy']);self.assertIn('image/svg+xml',response.headers['content-type'])
                    cached=client.get(f'/api/theory/illustrations/{identity}',headers={'If-None-Match':response.headers['etag']})
                    self.assertEqual(cached.status_code,304);self.assertEqual(cached.content,b'')
                    with self.assertRaises(psycopg.errors.RaiseException),self.db.transaction():self.db.execute("UPDATE regulation_illustration SET title='Changed' WHERE id=%s",(identity,))
                    self.db.execute("UPDATE regulation_illustration SET status='needs_permission' WHERE id=%s",(identity,))
                    self.assertEqual(client.get(f'/api/theory/illustrations/{identity}').status_code,404)
                    self.assertEqual(client.get(f'/api/theory/illustrations/{identity}',headers={'If-None-Match':response.headers['etag']}).status_code,404)
                    self.db.execute("UPDATE regulation_illustration SET status='approved' WHERE id=%s",(identity,))
                    (root/'test.svg').write_bytes(b'changed');self.assertEqual(client.get(f'/api/theory/illustrations/{identity}').status_code,404)

    def test_reviewed_permission_update_keeps_ids_and_bindings_and_rolls_back(self):
        from datetime import datetime,timezone,timedelta
        from import_theory_illustrations import import_catalog
        data=json.loads(Path('database/generated/theory-illustrations/section-1/catalog.json').read_text(encoding='utf8'))
        row=next(r for r in data['items'] if r['code'].startswith('gw-'))
        before=self.db.execute('SELECT * FROM regulation_illustration WHERE code=%s',(row['code'],)).fetchone()
        reviewed={**row,'review_note':row['review_note']+' Transactional test only.',
                  'reviewed_at':(datetime.now(timezone.utc)+timedelta(seconds=1)).isoformat(),'permission_url':None}
        update={**data,'items':[reviewed]}
        with self.db.transaction(force_rollback=True):
            with self.assertRaises(ValueError):import_catalog(self.db,update)
            self.assertEqual(import_catalog(self.db,update,update_reviewed=True),[before['id']])
            after=self.db.execute('SELECT * FROM regulation_illustration WHERE id=%s',(before['id'],)).fetchone()
            self.assertEqual(after['status'],'approved');self.assertIsNone(after['permission_url'])
            self.assertEqual(after['block_id'],before['block_id'])
            self.assertEqual(import_catalog(self.db,update),[before['id']])
            for diff in [{'source_url':'https://example.org/another.jpg'},{'point_code':'2.1'},{'body_sha256':'0'*64}]:
                with self.subTest(diff=diff),self.assertRaises(ValueError):import_catalog(self.db,{**update,'items':[{**reviewed,**diff}]},update_reviewed=True)
        self.assertEqual(before,self.db.execute('SELECT * FROM regulation_illustration WHERE id=%s',(before['id'],)).fetchone())

if __name__=='__main__':unittest.main()
