"""Reading-position checks confined to a NEW restore database, never live users."""
import os
import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.main import create_app


@unittest.skipUnless(os.environ.get('PDR_EXPERT_RESTORE_DB'), 'Requires an isolated restored DB')
class IsolatedReadingProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg.rows import dict_row
        sys.path.insert(0, str(Path.cwd()/'database/scripts'))
        from local_postgres import ProjectPostgres
        from verify_full_backup import restore_name
        from question_rule_backup import digest
        cls.digest = staticmethod(digest)
        project = ProjectPostgres(); project.identity()
        name = restore_name(os.environ['PDR_EXPERT_RESTORE_DB'])
        args = {**project.connection_args(admin=True), 'dbname': name}
        cls.c = psycopg.connect(**args, autocommit=True, row_factory=dict_row)
        assert cls.c.execute('SELECT current_database() AS db').fetchone()['db'] == name
        cls.settings = Settings(_env_file=None, database_url=None, host=args['host'], port=args['port'],
            database=name, user=args['user'], password=args['password'], passfile=None,
            pool_size=1, analytics_origin='test')
        cls.previous = {r['profile_id']: r for r in cls.c.execute('SELECT * FROM regulation_progress')}
        cls.blocks = [r['id'] for r in cls.c.execute('''SELECT b.id FROM regulation_block b
            JOIN regulation_revision r ON r.id=b.revision_id WHERE r.is_current ORDER BY b.id LIMIT 2''')]

    @classmethod
    def tearDownClass(cls):
        try:
            now = {r['profile_id']: r for r in cls.c.execute('SELECT * FROM regulation_progress')}
            assert all(now.get(k) == v for k,v in cls.previous.items()), 'A preexisting reading position changed'
        finally: cls.c.close()

    def test_get_requests_and_rejected_writes_do_not_change_any_position(self):
        before = self.digest(self.c.execute('SELECT * FROM regulation_progress').fetchall())
        with TestClient(create_app(self.settings)) as client:
            csrf = client.get('/api/session').json()['csrf_token']
            for path in ['/api/theory','/api/theory/state','/api/theory/sections/1', '/api/theory/videos', '/api/theory/search?q=1.1']:
                self.assertEqual(client.get(path).status_code, 200)
            self.assertEqual(client.put('/api/theory/progress', json={'block_id': self.blocks[0]}).status_code, 403)
            self.assertEqual(client.put('/api/theory/progress', headers={'X-CSRF-Token':csrf},
                json={'block_id':self.blocks[0], 'profile_id':str(next(iter(self.previous)))}).status_code, 422)
            self.assertEqual(client.put('/api/theory/progress', headers={'X-CSRF-Token':csrf}, json={'block_id':999999999}).status_code, 404)
        self.assertEqual(self.digest(self.c.execute('SELECT * FROM regulation_progress').fetchall()), before)

    def test_explicit_updates_are_cookie_owned_and_survive_reopen(self):
        with TestClient(create_app(self.settings)) as one, TestClient(create_app(self.settings)) as two:
            h1 = {'X-CSRF-Token':one.get('/api/session').json()['csrf_token']}
            h2 = {'X-CSRF-Token':two.get('/api/session').json()['csrf_token']}
            self.assertIsNone(one.get('/api/theory/state').json()['progress'])
            self.assertIsNone(two.get('/api/theory/state').json()['progress'])
            for b in self.blocks:
                self.assertEqual(one.put('/api/theory/progress',headers=h1,json={'block_id':b}).status_code,200)
            saved = one.get('/api/theory/state').json()['progress']
            self.assertEqual(saved['block_id'],self.blocks[-1])
            self.assertIsNone(two.get('/api/theory/state').json()['progress'])
            self.assertEqual(two.put('/api/theory/progress',headers=h1,json={'block_id':self.blocks[0]}).status_code,403)
            self.assertEqual(two.put('/api/theory/progress',headers=h2,json={'block_id':self.blocks[0]}).status_code,200)
            self.assertEqual(one.get('/api/theory/state').json()['progress'],saved)
            with TestClient(create_app(self.settings)) as reopened:
                reopened.cookies.update(one.cookies)
                self.assertEqual(reopened.get('/api/theory/state').json()['progress'],saved)


if __name__ == '__main__': unittest.main()
