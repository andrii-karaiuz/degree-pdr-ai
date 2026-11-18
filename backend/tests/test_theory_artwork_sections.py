"""Targeted, read-only checks after each reviewed section. No learner history writes."""
from contextlib import nullcontext
import hashlib
import io
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from backend.app.theory import TheoryStore,theory_router
from backend.app.theory_illustrations import TheoryImageStore

ROOT=Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.getenv('PDR_RUN_DB_TESTS')=='1','Requires owned local DB')
class SectionArtworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(ROOT/'database/scripts'))
        from local_postgres import ProjectPostgres
        cls.db=ProjectPostgres().connect()
        selected=os.getenv('PDR_ARTWORK_SECTION')
        cls.sections=[int(selected)] if selected else [n for n in range(2,35) if (ROOT/f'database/generated/theory-illustrations/section-{n}/catalog.json').exists()]
        cls.catalogs={n:json.loads((ROOT/f'database/generated/theory-illustrations/section-{n}/catalog.json').read_text(encoding='utf8')) for n in cls.sections}
        class Pool:
            def connection(self):return nullcontext(cls.db)
        cls.store=TheoryStore(Pool())
        app=FastAPI();app.include_router(theory_router(lambda:None,lambda:None,lambda:SimpleNamespace(pool=Pool())))
        cls.client=TestClient(app);cls.client.__enter__()
    @classmethod
    def tearDownClass(cls):cls.client.__exit__(None,None,None);cls.db.close()

    def test_exact_blocks_and_conflicts_hidden(self):
        for number,catalog in self.catalogs.items():
            with self.subTest(section=number):
                doc=self.store.section(number)
                blocks={b['locator']:b for b in doc['section']['blocks']}
                actual={image['source_url']:b for b in blocks.values() for image in b['illustrations']}
                approved=[r for r in catalog['items'] if r['status']=='approved']
                self.assertEqual(sum(len(b['illustrations']) for b in blocks.values()),len(approved))
                for row in catalog['items']:
                    if row['status']=='approved':
                        block=blocks[row['locator']]
                        self.assertIn(row['source_url'],{i['source_url'] for i in block['illustrations']})
                        self.assertEqual(hashlib.sha256(block['body'].encode()).hexdigest(),row['body_sha256'])
                    elif row['status']=='conflict':
                        self.assertFalse(any(i['source_url']==row['source_url'] for i in blocks[row['locator']]['illustrations']))
                for block in blocks.values():
                    self.assertEqual(len(block['illustrations']),len({(i['source_url'],i['title']) for i in block['illustrations']}))

    def test_all_images_decode_and_restricted_endpoints_stay_closed(self):
        for number,catalog in self.catalogs.items():
            for row in catalog['items']:
                with self.subTest(section=number,code=row['code']):
                    record=self.db.execute('SELECT id FROM regulation_illustration WHERE code=%s',(row['code'],)).fetchone()
                    response=self.client.get(f'/api/theory/illustrations/{record["id"]}')
                    self.assertEqual(response.status_code,200 if row['status']=='approved' else 404)
                    if row['status']!='approved':continue
                    self.assertEqual(hashlib.sha256(response.content).hexdigest(),row['sha256'])
                    if response.headers['content-type']!='image/svg+xml':
                        with Image.open(io.BytesIO(response.content)) as image:
                            image.load();self.assertEqual(image.size,(row['width'],row['height']))
                    cached=self.client.get(f'/api/theory/illustrations/{record["id"]}',headers={'If-None-Match':response.headers['etag']})
                    self.assertEqual(cached.status_code,304)

    def test_replay_and_cross_section_guard(self):
        from import_theory_illustrations import import_catalog
        for number,catalog in self.catalogs.items():
            with self.subTest(section=number):
                first=import_catalog(self.db,catalog);self.assertEqual(first,import_catalog(self.db,catalog))
                self.assertEqual(len(first),len(catalog['items']))
                bad={**catalog,'section':35}
                with self.assertRaises(ValueError):import_catalog(self.db,bad)
                other={**catalog,'section':1}
                with self.assertRaises(ValueError):import_catalog(self.db,other)


if __name__=='__main__':unittest.main()
