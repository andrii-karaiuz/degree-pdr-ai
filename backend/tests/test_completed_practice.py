"""Persisted practice reviews and the corrected question projection."""
import json
import os
import unittest
from uuid import uuid4

from backend.tests import test_accounts as fixture
from audit_bank_text import corrected, inventory, load
from external_answers import parse_question_page


class BankText(unittest.TestCase):
    def test_frozen_pdf_boundaries_and_original_keys(self):
        questions,options,_=inventory()
        self.assertEqual(len(questions),2332)
        self.assertEqual(len(options),7512)
        source=next(row for row in load('source_document') if row['kind']=='questions')
        repairs=corrected(questions,options,source['sha256'])
        self.assertIn('можливість бачити',repairs[67,1]['after'])
        self.assertIn('межі елементів',repairs[67,3]['after'])
        self.assertEqual([row['ordinal'] for row in options if row['question_id']==67 and row['is_correct']],[1])

    def test_html_block_boundaries_without_splitting_inline_words(self):
        html='''<section data-question-id="x" data-correct-variant="1">
        <h1 class="test2-question-text"><b>Огляд</b>овість<br/>водія</h1>
        <button class="test2-answer-btn" data-v="1" data-id="x"><span class="test2-answer-text">Можливість<br>бачити</span></button>
        <button class="test2-answer-btn" data-v="2" data-id="x"><span class="test2-answer-text">Туман &amp; опади</span></button>
        <div class="test-help-correct-answer"><p>Перше</p><p>Друге</p></div></section>'''
        result=parse_question_page(html)
        self.assertEqual(result['body'],'Оглядовість водія')
        self.assertEqual([row['body'] for row in result['options']],['Можливість бачити','Туман & опади'])
        self.assertEqual(result['answer_explanation'].split(),['Перше','Друге'])
        self.assertEqual(result['correct_ordinal'],1)


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class CompletedPractice(unittest.TestCase):
    setUpClass=classmethod(fixture.AccountTests.setUpClass.__func__)
    setUp=fixture.AccountTests.setUp
    for _helper in ('deliver','client','csrf','call','good','start_otp','verify','register','login','info','admin'):
        locals()[_helper]=getattr(fixture.AccountTests,_helper)

    def test_owner_review_survives_login_and_does_not_write_to_history(self):
        email=self.register(self.owner)
        guest=self.client()
        self.register(guest)
        headers=self.csrf(self.owner)
        ordered=[68,67,1105]
        run=self.good(self.owner.post('/api/runs',headers=headers,json={
            'request_id':str(uuid4()),'categories':['B'],'size':3,'question_ids':ordered}))
        self.assertEqual([q['id'] for q in run['questions']],ordered)
        fixed=run['questions'][1]
        self.assertIn('можливість бачити',fixed['options'][0]['body'])
        self.assertNotIn('correct_ordinal',fixed)
        endpoint=f"/api/runs/{run['id']}/review"
        self.assertEqual(self.owner.get(endpoint).status_code,409)
        self.assertEqual(guest.get(endpoint).status_code,404)
        for identity,ordinal in [(68,1),(67,1)]:
            submission={'attempt_id':str(uuid4()),'run_id':run['id'],'question_id':identity,'selected_ordinal':ordinal}
            first=self.good(self.owner.post('/api/answers',headers=headers,json=submission))
            self.assertEqual(first['is_correct'],identity==67)
            self.assertEqual(self.good(self.owner.post('/api/answers',headers=headers,json=submission)),first)
        for _ in range(2):
            self.good(self.owner.post(f"/api/runs/{run['id']}/finish",headers=headers))

        def snapshot():
            with fixture.connect() as conn:
                return [conn.execute(query,(run['id'],)).fetchall() for query in (
                    'SELECT * FROM learning_attempt WHERE run_id=%s ORDER BY id',
                    'SELECT * FROM account_rating_event WHERE source_run=%s ORDER BY kind,subject',
                    'SELECT * FROM learning_interaction WHERE run_id=%s ORDER BY event_id',
                )]
        saved=snapshot()
        self.assertEqual(len(saved[0]),2)
        self.good(self.call(self.owner,'/logout'))
        self.good(self.login(self.owner,email))
        history=self.good(self.owner.get('/api/me/completed-runs'))
        self.assertEqual(history['items'][0]['id'],run['id'])
        detail=self.good(self.owner.get(endpoint))
        self.assertEqual(detail['question_ids'],ordered)
        self.assertEqual([q['correct_ordinal'] for q in detail['questions'][:2]],[4,1])
        self.assertEqual([a['question_id'] for a in detail['answers']],[68,67])
        self.assertTrue(detail['questions'][2]['images'])
        self.assertNotIn(run['id'],json.dumps(self.good(guest.get('/api/me/completed-runs'))))
        self.assertEqual(self.good(self.owner.get(endpoint+'?page=2'))['questions'],[])
        self.assertEqual(snapshot(),saved)

    def test_exam_review_unavailable_until_closed(self):
        admin=self.admin()
        headers=self.csrf(admin)
        exam=self.good(admin.post('/api/exams',headers=headers,json={'request_id':str(uuid4()),'category':'B'}))
        path=f"/api/runs/{exam['id']}/review"
        self.assertEqual(admin.get(path).status_code,409)
        self.good(admin.post(f"/api/exams/{exam['id']}/finish",headers=headers))
        result=self.good(admin.get(path))
        self.assertEqual(result['mode'],'exam')
        self.assertEqual(result['answers'],[])
        self.assertEqual(len(result['question_ids']),20)
        self.assertTrue(all(q['correct_ordinal'] is not None for q in result['questions']))

    def test_random_mistakes_and_bookmarks_share_the_persisted_review(self):
        self.register(self.owner)
        headers=self.csrf(self.owner)
        base={'categories':['B'],'size':1}

        def start(**settings):
            return self.good(self.owner.post('/api/runs',headers=headers,json={
                **base,**settings,'request_id':str(uuid4())}))

        def finish(run):
            return self.good(self.owner.post(f"/api/runs/{run['id']}/finish",headers=headers))

        random=start(run_type='random')
        identity=random['questions'][0]['id']
        with fixture.connect() as conn:
            keys=conn.execute('SELECT ordinal,is_correct FROM practice_answer_option WHERE question_id=%s',(identity,)).fetchall()
        wrong=next(row['ordinal'] for row in keys if not row['is_correct'])
        correct=next(row['ordinal'] for row in keys if row['is_correct'])
        self.good(self.owner.post('/api/answers',headers=headers,json={
            'run_id':random['id'],'question_id':identity,'selected_ordinal':wrong,'attempt_id':str(uuid4())}))
        finish(random)
        bookmarked=self.owner.put(f'/api/bookmarks/{identity}',params={'categories':'B'},headers=headers)
        self.assertEqual(bookmarked.status_code,200,bookmarked.text)
        for run in (random,start(study_source='mistakes',selection_filter='mistakes',question_ids=[identity]),
                    start(study_source='saved',selection_filter='saved',question_ids=[identity])):
            finish(run)
            review=self.good(self.owner.get(f"/api/runs/{run['id']}/review"))
            self.assertEqual(review['study_source'],run['study_source'])
            self.assertEqual(review['question_ids'],[identity])
            self.assertEqual(review['questions'][0]['correct_ordinal'],correct)
            self.assertEqual(len(review['answers']),int(run['id']==random['id']))
