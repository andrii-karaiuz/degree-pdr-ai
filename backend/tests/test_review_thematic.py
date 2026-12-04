"""Thematic review coverage with real bank IDs and isolated account sessions."""
import json
import os
import unittest
from uuid import uuid4

from backend.app.adaptive_review import Stage
from backend.app.review_blocks import coaching_decision, compose_blocks, revise_unstarted
from backend.app.review_thematic import SOURCE_FILE, matching_questions
from backend.tests import test_accounts as accounts
from backend.tests import test_personal_review as shared


GROUPS = {
    'pneumatic-brake-air': {1980, 1981, 1996, 2151, 2152, 2153},
    'spark-and-compression': {1986, 1987, 2009, 2010, 2169, 2178},
    'engine-mechanisms': {2006, 2007, 2176, 2177},
}
TOPIC_49 = {1980, 1981, 1996, 1986, 1987, 2009, 2010, 2006, 2007}
TOPIC_53 = {2151, 2152, 2153, 2169, 2178, 2176, 2177}
EDITOR = '/review/mapping/thematic'


class ThematicMaterialPolicy(unittest.TestCase):
    def test_seed_is_exact_and_links_are_source_bound(self):
        drafts = json.loads(SOURCE_FILE.read_text(encoding='utf-8'))
        self.assertEqual({item['slug']: {entry['id'] for entry in item['content']['questions']}
                          for item in drafts}, GROUPS)
        links = [entry for item in drafts for entry in item['content']['questions']]
        self.assertEqual(len({entry['id'] for entry in links}), len(links))
        for item in drafts:
            content = item['content']
            for text in [content['title'], content['objective'], *(section['text'] for section in content['sections'])]:
                self.assertRegex(text, '[А-Яа-яІіЇїЄє]')
            self.assertTrue(all(source['url'].startswith('https://') for source in content['sources']))
            self.assertEqual({link['concept'] for link in content['questions']},
                             {section['key'] for section in content['sections']})
            self.assertEqual(matching_questions(content, {link['id']: link for link in content['questions']}),
                             GROUPS[item['slug']])
            self.assertEqual(matching_questions(content, {link['id']: {'sha256': 'changed'} for link in links}), set())

    def test_same_adaptive_policy_repartitions_thematic_material(self):
        ids = sorted(GROUPS['pneumatic-brake-air'])
        material = {'key': -1, 'title': 'Пневматична гальмівна система'}
        def planned(state):
            evidence = {'state': state, 'reason': 'test_history', 'timing_matches': 0}
            base = {'level': 'medium', 'evidence': {'repeated_errors': 0}, 'thematic_material': material}
            decision = coaching_decision(base, {'-1': evidence}, {'-1': evidence}, {})
            return compose_blocks([Stage(-1, group, group, decision) for group in (ids[:3], ids[3:])],
                                  {}, strategy='adaptive', reason='comparison')
        good = {'answered': 3, 'wrong': 0, 'repeated': 0, 'pair_error': False}
        bad = {'answered': 3, 'wrong': 3, 'repeated': 2, 'pair_error': False}
        for state, history, expected in [('difficult', [good, good], 'neutral'),
                                         ('neutral', [bad], 'difficult')]:
            with self.subTest(state=state):
                updated = revise_unstarted(planned(state), {'-1': history}, {'-1'}, {})
                self.assertEqual(sorted(key for stage in updated for key in stage.question_ids), ids)
                decision = updated[0].decision
                self.assertEqual(decision['coaching']['state'], expected)
                self.assertEqual(decision['thematic_material'], material)
                if expected == 'neutral':
                    self.assertGreater(len(updated[0].question_ids), 3)
                else:
                    self.assertEqual(decision['target'], 3)


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS') == '1', 'Named isolated PostgreSQL only')
class SavedThematicReview(unittest.TestCase):
    register=accounts.AccountTests.register_research
    setUpClass = classmethod(accounts.AccountTests.setUpClass.__func__)
    setUp = accounts.AccountTests.setUp
    for _name in ('deliver', 'client', 'csrf', 'call', 'good', 'start_otp', 'verify',
                  'login', 'info', 'admin', 'confirm'):
        locals()[_name] = getattr(accounts.AccountTests, _name)
    for _name in ('start', 'answer', 'finish', 'position'):
        locals()[_name] = getattr(shared.PersonalReview, _name)

    def before_review(self, client, ids, category='C'):
        run = self.good(client.post('/api/runs', headers=self.csrf(client), json={
            'request_id': str(uuid4()), 'categories': [category], 'size': len(ids), 'question_ids': sorted(ids)}))
        for identity in ids:
            self.answer(client, run, identity, False)
        self.finish(client, run)
        with accounts.connect(write=True) as conn:
            conn.execute("UPDATE learning_attempt SET answered_at=answered_at-interval '3 days' WHERE run_id=%s", (run['id'],))
        return run['id']

    def payload(self, material, action='approve', *, checked=True):
        return {'revision': material['revision'], 'action': action,
                'reason': 'Редакційна перевірка в ізольованій базі', 'content_checked': checked,
                **{key: material['content'][key] for key in ('title', 'objective', 'sections')}}

    def read_materials(self, admin):
        return self.good(admin.get('/api/account'+EDITOR))['materials']

    def test_draft_approval_new_mixed_lesson_and_saved_progress(self):
        email = self.register(self.owner)
        owner = self.info(self.owner)['id']
        admin = self.admin()
        self.confirm(admin)
        self.assertEqual(self.owner.get('/api/account'+EDITOR).status_code, 403)
        initial = self.read_materials(admin)
        self.assertEqual(len(initial), 3)
        self.assertEqual({row['status'] for row in initial}, {'draft'})
        self.assertTrue(all(row['current_question_ids'] and row['history'][0]['status']=='draft' for row in initial))
        self.addCleanup(self.reset_test_revisions)

        original_run = self.before_review(self.owner, {1980, 1981})
        start49 = '/review/lessons/49/start?categories=C'
        old = self.good(self.call(self.owner, start49))['id']
        old_endpoint = '/api/account/review/lessons/'+old
        original = self.good(self.owner.get(old_endpoint))['current']
        self.assertEqual(original['stage_type'], 'questions')
        self.assertNotIn('thematic_material', original)
        fallback_run = self.good(self.start(self.owner, original['plan']))
        answer = self.answer(self.owner, fallback_run, fallback_run['questions'][0]['id'], True)
        self.assertTrue(answer['is_correct'])

        first = initial[0]
        endpoint = EDITOR+'/'+first['slug']
        self.assertEqual(self.call(self.owner, endpoint, self.payload(first), 'PUT').status_code, 403)
        self.assertEqual(self.call(admin, endpoint, self.payload(first, checked=False), 'PUT').status_code, 422)
        edited = self.payload(first, 'save_draft')
        edited['objective'] += ' Зіставте функції вузлів.'
        self.good(self.call(admin, endpoint, edited, 'PUT'))
        self.assertEqual(self.call(admin, endpoint, self.payload(first), 'PUT').status_code, 409)
        for row in self.read_materials(admin):
            self.good(self.call(admin, EDITOR+'/'+row['slug'], self.payload(row), 'PUT'))
        published = self.read_materials(admin)
        self.assertEqual({row['status'] for row in published}, {'approved'})
        self.assertTrue(all(row['content']['sources'] and row['history'][0]['editor'] for row in published))
        self.assertEqual(self.good(self.owner.get(old_endpoint))['current'], {
            **original, 'plan': {**original['plan'], 'run_id': fallback_run['id'], 'first_unanswered': 1},
        })
        self.answer(self.owner, fallback_run, fallback_run['questions'][1]['id'], True)
        self.finish(self.owner, fallback_run)
        completed_old = self.good(self.owner.get(old_endpoint))

        learner = self.client()
        self.register(learner)
        mixed_seed_run = self.before_review(learner, TOPIC_49 | {2023})
        mixed = self.good(self.call(learner, start49))['id']
        path = '/api/account/review/lessons/'+mixed
        titles, selected, kinds = set(), set(), set()
        resumed = False
        completed_runs = []
        while current := self.good(learner.get(path)).get('current'):
            plan = current['plan']
            kinds.add(current['stage_type'])
            if current['stage_type'] == 'thematic':
                titles.add(current['title'])
                self.assertIsNone(current['block_id'])
                self.assertEqual(current['rule_refs'], [])
                self.assertNotIn('concepts', current['thematic_material'])
                self.assertNotIn('revision', current['thematic_material'])
                self.assertTrue(current['thematic_material']['sources'])
            else:
                self.assertTrue(current['material']['rules'])
            run = self.good(self.start(learner, plan))
            ids = [item['id'] for item in run['questions']]
            self.assertTrue(selected.isdisjoint(ids))
            selected.update(ids)
            if not resumed and len(ids) > 1:
                self.good(self.position(learner, plan, 1))
                reopened = self.good(self.start(learner, plan))
                self.assertEqual(reopened['review_position'], 1)
                self.assertEqual(self.good(learner.get(path))['current']['plan']['first_unanswered'], 0)
                resumed = True
            for identity in ids:
                self.answer(learner, run, identity, identity != 1980)
            result = self.finish(learner, run)
            completed_runs.append((run, result))
        self.assertEqual(kinds, {'theory', 'thematic'})
        self.assertEqual(len(titles), 3)
        self.assertTrue((TOPIC_49 | {2023}).issubset(selected))
        self.assertTrue(resumed)
        learner_id = self.info(learner)['id']
        rating = self.rating(learner_id)
        self.assertEqual(self.finish(learner, completed_runs[-1][0]), completed_runs[-1][1])
        self.assertEqual(self.rating(learner_id), rating)
        self.assertEqual(self.good(learner.get(path))['result']['incorrect'], 1)
        self.assertEqual(self.good(self.owner.get(old_endpoint)), completed_old)
        self.good(self.call(self.owner, '/logout'))
        self.good(self.login(self.owner, email))
        self.assertEqual(self.info(self.owner)['id'], owner)

        technical = self.client()
        self.register(technical)
        self.before_review(technical, TOPIC_53, 'D')
        start53 = '/review/lessons/53/start?categories=D'
        new = self.good(self.call(technical, start53))['id']
        technical_path = '/api/account/review/lessons/'+new
        first_technical = self.good(technical.get(technical_path))['current']
        self.assertEqual(first_technical['stage_type'], 'thematic')
        for row in published:
            self.good(self.call(admin, EDITOR+'/'+row['slug'], self.payload(row, 'return_to_draft'), 'PUT'))
        self.assertEqual(self.good(technical.get(technical_path))['current'], first_technical)
        technical_ids = set()
        while current := self.good(technical.get(technical_path)).get('current'):
            self.assertEqual(current['stage_type'], 'thematic')
            run = self.good(self.start(technical, current['plan']))
            for question in run['questions']:
                self.assertNotIn(question['id'], technical_ids)
                technical_ids.add(question['id'])
                self.answer(technical, run, question['id'], True)
            self.finish(technical, run)
        self.assertTrue(TOPIC_53.issubset(technical_ids))

        with accounts.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM learning_attempt WHERE run_id=%s',
                                          (original_run,)).fetchone()['n'], 2)
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM learning_attempt WHERE run_id=%s',
                                          (mixed_seed_run,)).fetchone()['n'], 10)
            self.assertEqual(conn.execute('SELECT step FROM review_question_schedule WHERE account_id=%s AND question_id=1980',
                                          (learner_id,)).fetchone()['step'], -1)
            self.assertEqual(conn.execute("SELECT count(*) AS n FROM account_audit WHERE actor_id=%s AND action='review_thematic_changed'",
                                          (self.info(admin)['id'],)).fetchone()['n'], 7)

    @staticmethod
    def rating(owner):
        with accounts.connect() as conn:
            return conn.execute('SELECT count(*) AS n,coalesce(sum(points),0) AS points FROM account_rating_event WHERE account_id=%s',
                                (owner,)).fetchone()

    @staticmethod
    def reset_test_revisions():
        with accounts.connect(write=True) as conn:
            assert conn.info.dbname == accounts.DATABASE
            conn.execute('DELETE FROM review_thematic_revision WHERE revision>1')
