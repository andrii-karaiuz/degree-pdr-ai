"""All mutations stay in rollback transactions in the disposable reference DB."""
import hashlib,os,sys,unittest,threading
from datetime import datetime,timedelta,timezone
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from fastapi.testclient import TestClient
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from owner_ranking_import_isolated import connect,kwargs,settings,DATABASE
from import_owner_ranking_selection import snapshot
from import_ranking_editorial import validate,apply
from backend.app.repository import PostgresRepository
from backend.app.difficulty import DifficultyRanking
from psycopg.types.json import Jsonb
import psycopg
from psycopg.rows import dict_row

FILE=ROOT/'database/review-ui/ranking-selection/pdr-ranking-approved-2026-11-18T13-51-30.374Z.json'


@unittest.skipUnless(os.environ.get('PDR_RUN_LINKED_RANKING_TESTS')=='1','Requires explicitly isolated ranking database')
class LinkedHundredsTests(unittest.TestCase):
    def setUp(self):
        self.c=connect();assert self.c.info.dbname==DATABASE=='degree_pdr_owner_ranking_import_test'
        self.tx=self.c.transaction(force_rollback=True);self.tx.__enter__()
        self.addCleanup(self.c.close);self.addCleanup(lambda:self.tx.__exit__(None,None,None))
        self.initial=self.states();self.assert_counts()
        self.main=[r for r in self.initial.values() if r['collection']=='main']
        self.school=sorted((r for r in self.initial.values() if r['collection']=='author'),key=lambda r:r['school_position'])
        self.outsiders=[r['question_id'] for r in self.c.execute('SELECT question_id FROM hardest_question_rating WHERE question_id NOT IN (SELECT question_id FROM hardest_collection_state) ORDER BY question_id LIMIT 20').fetchall()]
        self.protected=self.c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
        self.approvals=self.c.execute('SELECT * FROM hardest_editorial_member ORDER BY question_id').fetchall()
        self.seeds=self.c.execute('SELECT * FROM hardest_question_seed ORDER BY question_id').fetchall()

    def states(self):return {r['question_id']:r for r in self.c.execute('SELECT * FROM hardest_collection_state').fetchall()}
    def assert_counts(self):
        states=self.states();main=[r for r in states.values() if r['collection']=='main'];school=[r for r in states.values() if r['collection']=='author']
        self.assertEqual(len(main),100);self.assertEqual(len(school),100)
        self.assertEqual(sorted(r['position'] for r in main),list(range(1,101)))
        self.assertEqual(sorted(r['school_position'] for r in school),list(range(1,101)))
        self.assertFalse({r['question_id'] for r in main}&{r['question_id'] for r in school})
        self.assertLessEqual(set(self.initial) if hasattr(self,'initial') else set(),set(states))
    def promote(self,ids):
        self.c.execute('UPDATE hardest_question_rating SET current_score=119.5,real_attempts=20,wrong_answers=20,error_rate=1 WHERE question_id=ANY(%s)',(list(ids),))
        self.sync()
    def sync(self):self.c.execute("SELECT sync_hardest_collections('synthetic_linked_test')");self.assert_counts()
    def assert_immutable(self):
        self.assertEqual(self.approvals,self.c.execute('SELECT * FROM hardest_editorial_member ORDER BY question_id').fetchall())
        self.assertEqual(self.seeds,self.c.execute('SELECT * FROM hardest_question_seed ORDER BY question_id').fetchall())

    def test_A_school_promotion_exchanges_with_departed_main_in_exact_slot(self):
        b=self.school[9];before=self.states();self.promote([b['question_id']]);after=self.states()
        departed=[q for q,r in before.items() if r['collection']=='main' and after[q]['collection']!='main'];self.assertEqual(len(departed),1)
        self.assertEqual(after[b['question_id']]['collection'],'main')
        self.assertEqual(after[departed[0]]['school_position'],b['school_position'])
        self.assertTrue(after[departed[0]]['ever_main']);self.assertIsNotNone(after[departed[0]]['last_main_exit_at'])
        for r in self.school:
            if r['question_id']!=b['question_id']:self.assertEqual(after[r['question_id']]['school_position'],r['school_position'])
        self.assert_immutable()

    def test_B_outside_entrant_keeps_additional_hundred_unchanged_and_retains_departure(self):
        self.promote([self.outsiders[0]]);after=self.states()
        self.assertEqual({q:r['school_position'] for q,r in self.initial.items() if r['collection']=='author'},
                         {q:r['school_position'] for q,r in after.items() if r['collection']=='author'})
        departed=[q for q,r in self.initial.items() if r['collection']=='main' and after[q]['collection'] is None]
        self.assertEqual(len(departed),1);self.assertTrue(after[departed[0]]['ever_main'])
        events=self.c.execute('SELECT * FROM hardest_collection_event WHERE question_id=%s ORDER BY id DESC LIMIT 1',(departed[0],)).fetchone()
        self.assertEqual(events['from_collection'],'main');self.assertIsNone(events['to_collection'])
        self.assert_immutable()

    def test_C_vacancy_prefers_oldest_former_main_reserve_before_editorial(self):
        self.promote(self.outsiders[:2]);reserved=[r for r in self.states().values() if r['collection'] is None]
        reserved.sort(key=lambda r:(r['last_main_exit_at'],-r['last_main_position'],r['question_id']))
        # Deliberately free a school slot transactionally to exercise the repair
        # path, including a competing explicitly approved editorial reserve.
        old=self.school[20]
        self.c.execute('UPDATE hardest_collection_state SET collection=NULL,school_position=NULL WHERE question_id=%s',(old['question_id'],))
        self.sync();after=self.states()
        self.assertEqual(after[reserved[0]['question_id']]['school_position'],old['school_position'])
        self.assertIsNone(after[old['question_id']]['collection']);self.assert_immutable()

    def test_multiple_simultaneous_promotions_swaps_and_outside_departures(self):
        bs=self.school[:3];self.promote([r['question_id'] for r in bs]+self.outsiders[:2]);after=self.states()
        promoted={r['question_id'] for r in bs}|set(self.outsiders[:2])
        self.assertTrue(all(after[q]['collection']=='main' for q in promoted))
        departed=[r for q,r in self.initial.items() if r['collection']=='main' and after[q]['collection']!='main']
        self.assertEqual(len(departed),5)
        self.assertEqual(sorted(after[r['question_id']]['school_position'] for r in departed if after[r['question_id']]['collection']=='author'),[1,2,3])
        self.assertEqual(sum(after[r['question_id']]['collection'] is None for r in departed),2)
        self.assertEqual(len(after),202);self.assert_immutable()

    def test_statistical_question_stays_in_reserve_after_it_leaves_main(self):
        c=self.outsiders[0];self.promote([c])
        self.c.execute('UPDATE hardest_question_rating SET current_score=20,real_attempts=19,wrong_answers=19 WHERE question_id=%s',(c,))
        self.sync();state=self.states()[c]
        self.assertIsNone(state['collection']);self.assertTrue(state['ever_main']);self.assertEqual(state['origin_kind'],'statistics')
        self.assertIsNotNone(state['last_main_exit_at']);self.assert_immutable()

    def test_returning_ranked_questions_exchange_without_forcing_original_school_members(self):
        b=self.school[0]['question_id'];self.promote([b]);old_placement=self.states()
        a=next(q for q in self.initial if self.initial[q]['collection']=='main' and old_placement[q]['collection']=='author')
        self.c.execute('UPDATE hardest_question_rating SET current_score=20,real_attempts=19,wrong_answers=19 WHERE question_id=%s',(b,));self.sync()
        final=self.states();self.assertEqual(final[a]['collection'],'main');self.assertEqual(final[b]['school_position'],1)
        self.assert_immutable()

    def test_noop_recalculation_and_reimport_leave_all_data_identical(self):
        before=snapshot(self.c);self.sync();self.assertEqual(before,snapshot(self.c))
        self.assertEqual(apply(self.c,validate(self.c,FILE)),{'unchanged':120,'inserted':0})
        self.assertEqual(before,snapshot(self.c));self.assertEqual(self.protected,self.c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall())

    def test_upgrade_handles_preexisting_editorial_reserve_without_main_history(self):
        # Reconstruct the previous placement schema only in this test's rolled
        # back transaction. A never-promoted approval already in reserve must
        # not produce NULL for the new non-null ever_main flag.
        self.c.execute('''ALTER TABLE hardest_collection_state DROP COLUMN school_position CASCADE,
            DROP COLUMN ever_main,DROP COLUMN last_main_exit_at,DROP COLUMN last_main_position,DROP COLUMN origin_kind''')
        self.c.execute('ALTER TABLE hardest_collection_event DROP COLUMN from_school_position,DROP COLUMN to_school_position')
        qid=self.school[0]['question_id']
        self.c.execute('UPDATE hardest_collection_state SET collection=NULL WHERE question_id=%s',(qid,))
        text=(ROOT/'database/migrations/037_linked_question_hundreds.sql').read_text(encoding='utf8').strip()
        self.c.execute(text[len('BEGIN;'):-len('COMMIT;')])
        self.assert_counts();self.assertFalse(self.states()[qid]['ever_main']);self.assert_immutable()

    def test_global_api_ignores_selected_categories_and_sorts_school_by_fixed_slots(self):
        class Pool:
            @contextmanager
            def connection(inner):yield self.c
        repo=PostgresRepository(Pool(),settings().edition);ranking=DifficultyRanking(Pool(),repo,settings().edition)
        for collection in ['main','author']:
            expected=[r['question_id'] for r in sorted((r for r in self.states().values() if r['collection']==collection),key=lambda r:r['position'] if collection=='main' else r['school_position'])]
            for cats in ([],['B'],['A'],['C1']):
                for sorting in ['score','errors','initial']:
                    items=ranking.questions(cats,sort=sorting,collection=collection)['items']
                    self.assertEqual([q['id'] for q in items],expected)
                    self.assertTrue(all('is_correct' not in o for q in items for o in q['options']))

    def test_editorial_overflow_retains_approval_and_can_fill_a_hole(self):
        # Add a labelled, explicit synthetic approval only inside this rollback
        # transaction. The real owner approvals are never altered.
        qid=self.outsiders[0];template=self.approvals[0]
        self.c.execute('''INSERT INTO hardest_editorial_member(question_id,collection,question_sha256,approval_export_sha256,evidence,approved_at)
            VALUES(%s,'author',%s,%s,%s,%s)''',(qid,template['question_sha256'],template['approval_export_sha256'],Jsonb({'synthetic':'reserve approval'}),template['approved_at']))
        self.sync();self.assertIsNone(self.states()[qid]['collection'])
        old=self.school[10];self.c.execute('UPDATE hardest_collection_state SET collection=NULL,school_position=NULL WHERE question_id=%s',(old['question_id'],))
        self.sync();self.assert_counts()
        self.assertEqual(self.c.execute('SELECT count(*) n FROM hardest_editorial_member').fetchone()['n'],121)

    def test_independent_answer_trigger_keeps_smoothing_and_duplicate_profile_weight(self):
        from backend.app.learning import LearningStore
        from backend.app.models import RunRequest,AnswerRequest
        class Pool:
            @contextmanager
            def connection(inner):yield self.c
        repo=PostgresRepository(Pool(),settings().edition);learning=LearningStore(Pool(),repo,settings().edition,'learner')
        cats=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']
        qid=next(r['question_id'] for r in self.school if next(x for x in self.protected if x['question_id']==r['question_id'])['real_attempts']==0)
        wrong=self.c.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND NOT is_correct LIMIT 1',(qid,)).fetchone()['ordinal']
        def answer(profile):
            run=learning.create_run(profile,RunRequest(request_id=uuid4(),categories=cats,size=1,question_ids=[qid]))
            learning.answer(profile,AnswerRequest(run_id=run['id'],attempt_id=uuid4(),question_id=qid,selected_ordinal=wrong),cats,'practice')
        for n in range(20):
            profile=uuid4();learning.create_profile(profile,hashlib.sha256(str(profile).encode()).hexdigest(),datetime.now(timezone.utc)+timedelta(days=1));answer(profile)
            self.assert_counts()
            if n==0:self.assertEqual(self.states()[qid]['collection'],'author')
        row=self.c.execute('SELECT * FROM hardest_question_rating WHERE question_id=%s',(qid,)).fetchone()
        self.assertEqual((row['real_attempts'],row['wrong_answers']),(20,20));self.assertEqual(self.states()[qid]['collection'],'main')
        answer(profile);answer(profile)
        self.assertEqual(row,self.c.execute('SELECT * FROM hardest_question_rating WHERE question_id=%s',(qid,)).fetchone())
        self.assert_immutable()

    def test_concurrent_recalculations_are_serialized_and_reader_sees_atomic_hundreds(self):
        # Additional connections only target the named disposable database.
        # Both writer transactions are rolled back; the reader never observes
        # an uncommitted half-swap or a temporarily missing question.
        started=threading.Event();finished=threading.Event();errors=[]
        qid=self.school[1]['question_id']
        def second():
            try:
                with connect() as other,other.transaction(force_rollback=True):
                    other.execute('SET LOCAL lock_timeout=\'8s\'');started.set()
                    other.execute("SELECT sync_hardest_collections('concurrent_second')")
                    counts=other.execute('SELECT collection,count(*) n FROM hardest_collection_state GROUP BY collection').fetchall()
                    self.assertEqual({r['collection']:r['n'] for r in counts},{'main':100,'author':100})
            except BaseException as error:errors.append(error)
            finally:finished.set()
        # This test's outer rollback transaction supplies the first lock.
        self.promote([qid]);thread=threading.Thread(target=second);thread.start();self.assertTrue(started.wait(2))
        self.assertFalse(finished.wait(.15))
        with connect() as reader:
            states={r['question_id']:r for r in reader.execute('SELECT * FROM hardest_collection_state').fetchall()}
            self.assertEqual(states,self.initial)
        # Release the first lock before joining the other transaction. Replace
        # the cleanup with a fresh rollback scope for a well-defined teardown.
        self.tx.__exit__(None,None,None)
        self.tx=self.c.transaction(force_rollback=True);self.tx.__enter__()
        thread.join(10);self.assertFalse(thread.is_alive());self.assertFalse(errors,errors)


if __name__=='__main__':unittest.main()
