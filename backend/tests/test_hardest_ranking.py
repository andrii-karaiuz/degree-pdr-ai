"""Real SQL and API checks, only inside a disposable database + rollback."""
import hashlib,json,os,sys,unittest
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from pathlib import Path
from uuid import uuid4
from fastapi.testclient import TestClient
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'));sys.path.insert(0,str(ROOT))
from hardest_ranking_isolated import connect,settings,DATABASE
from import_hardest_ranking import apply
from backend.app.main import create_app
from backend.app.learning import LearningStore
from backend.app.repository import PostgresRepository
from backend.app.answers import NoopHistory
from backend.app.models import RunRequest,AnswerRequest
from backend.app.difficulty import DifficultyRanking

CATEGORIES=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']
class BorrowedPool:
    def __init__(self,c):self.c=c
    @contextmanager
    def connection(self):yield self.c

@unittest.skipUnless(os.environ.get('PDR_RUN_HARDEST_TESTS')=='1','Requires disposable hardest ranking DB')
class HardestRankingTests(unittest.TestCase):
    def setUp(self):
        self.c=connect();assert self.c.info.dbname==DATABASE
        self.c.execute('SET default_transaction_read_only=off')
        self.tx=self.c.transaction(force_rollback=True);self.tx.__enter__()
        self.addCleanup(self.c.close);self.addCleanup(self.tx.__exit__,None,None,None)
        self.pool=BorrowedPool(self.c);self.repo=PostgresRepository(self.pool,settings().edition)
        self.store=LearningStore(self.pool,self.repo,settings().edition,'learner')
        self.rank=DifficultyRanking(self.pool,self.repo,settings().edition)
        self.seed=self.c.execute('SELECT * FROM hardest_question_seed ORDER BY initial_rank').fetchall()
        self.qid=self.seed[0]['question_id']
    def profile(self):
        identity=uuid4();self.store.create_profile(identity,hashlib.sha256(str(identity).encode()).hexdigest(),datetime.now(timezone.utc)+timedelta(days=1));return identity
    def answer(self,qid=None,correct=False,profile=None,origin='learner',mode='practice'):
        qid=qid or self.qid;profile=profile or self.profile();old=self.store.analytics_origin;self.store.analytics_origin=origin
        run=self.store.create_run(profile,RunRequest(request_id=uuid4(),categories=CATEGORIES,size=1,question_ids=[qid],mode=mode))
        self.store.analytics_origin=old
        options=self.c.execute('SELECT ordinal,is_correct FROM practice_answer_option WHERE question_id=%s',(qid,)).fetchall()
        option=next(o['ordinal'] for o in options if o['is_correct']==correct)
        result=self.store.answer(profile,AnswerRequest(run_id=run['id'],attempt_id=uuid4(),question_id=qid,selected_ordinal=option),CATEGORIES,mode)
        return profile,result
    def row(self,qid=None):return self.c.execute('SELECT * FROM hardest_question_rating WHERE question_id=%s',(qid or self.qid,)).fetchone()
    def test_initial_data_and_repeat_import_are_exact(self):
        before=self.c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
        result=apply(self.c)
        self.assertEqual(result['seed_questions'],80);self.assertEqual(result['rated_questions'],2332)
        self.assertEqual(before,self.c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall())
        self.assertEqual((self.seed[0]['initial_score'],self.seed[-1]['initial_score']),(120,20))
        self.assertEqual(len({s['question_id'] for s in self.seed}),80)
    def test_first_answer_counts_once_repeats_cannot_inflate_rating(self):
        profile,_=self.answer();once=self.row()
        for _ in range(8):self.answer(profile=profile,correct=True)
        self.assertEqual(self.row(),once);self.assertEqual(once['real_attempts'],1);self.assertEqual(once['wrong_answers'],1)
    def test_initial_score_dominates_small_samples(self):
        self.answer(correct=True);row=self.row()
        self.assertLess(abs(float(row['current_score'])-120),3)
        self.assertLess(float(row['evidence_weight']),.025)
        self.assertEqual(row['error_rate'],0)
    def test_independent_profiles_and_bayesian_smoothing(self):
        for i in range(10):self.answer(correct=i>=7)
        r=self.row();self.assertEqual((r['real_attempts'],r['wrong_answers']),(10,7))
        self.assertAlmostEqual(float(r['error_rate']),.7)
        self.assertAlmostEqual(float(r['smoothed_error_rate']),(7+9.5)/20)
        self.assertAlmostEqual(float(r['evidence_weight']),.2)
        self.assertAlmostEqual(float(r['current_score']),.8*120+.2*(20+100*.825),places=5)
    def test_other_bank_question_enters_after_twenty_independent_attempts(self):
        other=self.c.execute('SELECT q.id FROM practice_question q LEFT JOIN hardest_question_seed s ON s.question_id=q.id WHERE s.question_id IS NULL ORDER BY q.id LIMIT 1').fetchone()['id']
        for _ in range(19):self.answer(qid=other)
        self.assertNotIn(other,[q['id'] for q in self.rank.questions(CATEGORIES)['items']])
        self.answer(qid=other)
        self.assertIn(other,[q['id'] for q in self.rank.questions(CATEGORIES)['items']])
        self.assertNotIn(other,[q['id'] for q in self.rank.questions(CATEGORIES,view='historical')['items']])
        self.assertEqual(self.c.execute('SELECT count(*) AS n FROM hardest_question_seed').fetchone()['n'],80)
    def test_test_unknown_and_exam_answers_do_not_count(self):
        original=self.row()
        for origin,mode in [('test','practice'),('unclassified','practice'),('learner','exam')]:
            self.answer(origin=origin,mode=mode)
        self.assertEqual(self.row(),original)
    def test_unseeded_zero_error_questions_do_not_fill_the_top(self):
        other=self.c.execute('SELECT q.id FROM practice_question q LEFT JOIN hardest_question_seed s ON s.question_id=q.id WHERE s.question_id IS NULL ORDER BY q.id LIMIT 1').fetchone()['id']
        for _ in range(20):self.answer(qid=other,correct=True)
        self.assertEqual(self.row(other)['real_attempts'],20)
        self.assertNotIn(other,[q['id'] for q in self.rank.questions(CATEGORIES)['items']])
    def test_initial_history_cannot_be_rewritten(self):
        for table in ('hardest_question_seed','hardest_question_source'):
            with self.c.transaction(force_rollback=True):
                with self.assertRaises(Exception) as raised:self.c.execute('DELETE FROM '+table+' WHERE question_id=%s',(self.qid,))
                self.assertIn('immutable',str(raised.exception))
    def test_deleting_synthetic_history_retracts_statistical_contribution(self):
        profile,_=self.answer();self.assertEqual(self.row()['real_attempts'],1)
        self.c.execute('DELETE FROM learning_attempt WHERE profile_id=%s',(profile,))
        self.assertEqual(self.row()['real_attempts'],0);self.assertIsNone(self.row()['error_rate'])
    def test_categories_sorting_and_no_source_or_key_leaks(self):
        for sort in ('score','errors','attempts','initial'):
            payload=self.rank.questions(['B'],sort=sort)
            for q in payload['items']:
                self.assertTrue(self.c.execute("SELECT question_matches_categories(%s,ARRAY['B']) AS ok",(q['id'],)).fetchone()['ok'])
            encoded=json.dumps(payload,default=str)
            for field in ('youtube','video_sha256','is_correct','correct_ordinal','profile_id'):self.assertNotIn(field,encoded)
    def test_api_after_answer_sources_and_exam_gates(self):
        app=create_app(settings(),repository=self.repo,history=NoopHistory())
        with TestClient(app) as client:
            app.state.learning=self.store
            csrf=client.get('/api/session').json()['csrf_token'];headers={'X-CSRF-Token':csrf}
            rank=client.get('/api/difficult-questions?categories=B');self.assertEqual(rank.status_code,200)
            self.assertNotIn('youtube',rank.text)
            for field in ('local_path','sha256','is_correct','correct_ordinal','profile_id'):self.assertNotIn(field,rank.text)
            self.assertEqual(client.get('/api/difficult-questions?view=invalid').status_code,422)
            run=client.post('/api/runs',headers=headers,json={'request_id':str(uuid4()),'categories':CATEGORIES,'size':2,'question_ids':[self.seed[1]['question_id'],self.qid]}).json()
            self.assertEqual([q['id'] for q in run['questions']],[self.seed[1]['question_id'],self.qid])
            path=f"/api/runs/{run['id']}/questions/{self.qid}/explanation"
            self.assertEqual(client.get(path).status_code,403)
            result=client.post('/api/answers',headers=headers,json={'run_id':run['id'],'question_id':self.qid,'selected_ordinal':1,'attempt_id':str(uuid4())})
            self.assertEqual(result.status_code,200)
            sources=client.get(path).json()['video_sources'];self.assertTrue(sources)
            self.assertIn('t=',sources[0]['url'])
            client.post(f"/api/runs/{run['id']}/finish",headers=headers)
            exam=client.post('/api/exams',headers=headers,json={'request_id':str(uuid4()),'category':'B'})
            self.assertEqual(exam.status_code,200,exam.text)
            self.assertEqual(client.get('/api/difficult-questions?categories=B').status_code,403)
            self.assertEqual(client.get(path).status_code,403)

if __name__=='__main__':unittest.main()
