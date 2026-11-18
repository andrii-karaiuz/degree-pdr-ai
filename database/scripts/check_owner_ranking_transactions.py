"""Failure/placement tests in the explicitly named disposable database only."""
import hashlib,json
from datetime import datetime,timedelta,timezone
from pathlib import Path
from uuid import uuid4
from psycopg import DatabaseError
from owner_ranking_import_isolated import connect,DATABASE,OUT,settings
from import_ranking_editorial import validate,apply
from import_owner_ranking_selection import snapshot
from backend.app.repository import PostgresRepository
from backend.app.learning import LearningStore
from backend.app.models import RunRequest,AnswerRequest
from contextlib import contextmanager
from review_publication import write

FILE=Path(__file__).resolve().parents[2]/'database/review-ui/ranking-selection/pdr-ranking-approved-2026-11-18T13-51-30.374Z.json'
ALL=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']


def main():
    with connect() as c:
        assert c.info.dbname==DATABASE=='degree_pdr_owner_ranking_import_test'
        initial=snapshot(c);bundle=validate(c,FILE)
        # Force a failure after many valid inserts and confirm nothing from
        # that attempted import remains. The outer transaction restores the
        # existing imported reference-only fixture afterwards.
        with c.transaction(force_rollback=True):
            c.execute('TRUNCATE hardest_editorial_member,hardest_editorial_import,hardest_collection_state,hardest_collection_event')
            c.execute("SELECT sync_hardest_collections('rollback_test_baseline')")
            target=bundle['records'][65]['question_id']
            c.execute("CREATE FUNCTION pg_temp.fail_owner_import() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'intentional isolated import failure'; END $$")
            c.execute(f"CREATE TRIGGER fail_owner_import BEFORE INSERT ON hardest_editorial_member FOR EACH ROW WHEN (NEW.question_id={int(target)}) EXECUTE FUNCTION pg_temp.fail_owner_import()")
            try:
                with c.transaction():apply(c,bundle)
                raise AssertionError('Failure injection did not run')
            except DatabaseError as error:assert 'intentional isolated import failure' in str(error)
            assert c.execute('SELECT count(*) n FROM hardest_editorial_member').fetchone()['n']==0
            assert c.execute('SELECT count(*) n FROM hardest_editorial_import').fetchone()['n']==0
            assert c.execute("SELECT count(*) n FROM hardest_collection_state WHERE collection='main'").fetchone()['n']==80
        assert snapshot(c)==initial
        # Exercise first independent answers with synthetic profiles. Every
        # profile, attempt and score mutation rolls back in this disposable DB.
        with c.transaction(force_rollback=True):
            class Pool:
                @contextmanager
                def connection(self):yield c
            pool=Pool();repo=PostgresRepository(pool,settings().edition)
            learning=LearningStore(pool,repo,settings().edition,'learner')
            qid=c.execute("SELECT m.question_id FROM hardest_editorial_member m JOIN hardest_question_rating r USING(question_id) WHERE m.collection='author' AND r.real_attempts=0 ORDER BY m.question_id LIMIT 1").fetchone()['question_id']
            wrong=c.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND NOT is_correct LIMIT 1',(qid,)).fetchone()['ordinal']
            def answer(profile):
                run=learning.create_run(profile,RunRequest(request_id=uuid4(),categories=ALL,size=1,question_ids=[qid]))
                learning.answer(profile,AnswerRequest(run_id=run['id'],attempt_id=uuid4(),question_id=qid,selected_ordinal=wrong),ALL,'practice')
            for i in range(20):
                profile=uuid4();learning.create_profile(profile,hashlib.sha256(str(profile).encode()).hexdigest(),datetime.now(timezone.utc)+timedelta(days=1));answer(profile)
            score=c.execute('SELECT * FROM hardest_question_rating WHERE question_id=%s',(qid,)).fetchone()
            assert (score['real_attempts'],score['wrong_answers'])==(20,20)
            assert c.execute('SELECT collection FROM hardest_collection_state WHERE question_id=%s',(qid,)).fetchone()['collection']=='main'
            answer(profile);answer(profile)
            assert score==c.execute('SELECT * FROM hardest_question_rating WHERE question_id=%s',(qid,)).fetchone()
            c.execute('UPDATE hardest_question_rating SET current_score=20,real_attempts=19,wrong_answers=19 WHERE question_id=%s',(qid,))
            c.execute("SELECT sync_hardest_collections('synthetic_return')")
            assert c.execute('SELECT collection FROM hardest_collection_state WHERE question_id=%s',(qid,)).fetchone()['collection']=='author'
            # An unapproved statistical entrant displaces a main question; all
            # 100 school approvals remain visible and the displaced one waits.
            outsider=c.execute('''SELECT r.question_id FROM hardest_question_rating r
                WHERE NOT EXISTS(SELECT 1 FROM hardest_question_seed s WHERE s.question_id=r.question_id)
                AND NOT EXISTS(SELECT 1 FROM hardest_editorial_member e WHERE e.question_id=r.question_id)
                ORDER BY r.question_id LIMIT 1''').fetchone()['question_id']
            c.execute('UPDATE hardest_question_rating SET real_attempts=20,wrong_answers=20,error_rate=1,current_score=119 WHERE question_id=%s',(outsider,))
            c.execute("SELECT sync_hardest_collections('synthetic_reserve')")
            assert c.execute("SELECT count(*) n FROM hardest_collection_state WHERE collection='main'").fetchone()['n']==100
            assert c.execute("SELECT count(*) n FROM hardest_collection_state WHERE collection='author'").fetchone()['n']==100
            assert c.execute("SELECT count(*) n FROM hardest_collection_state st LEFT JOIN hardest_editorial_member e USING(question_id) LEFT JOIN hardest_question_seed s USING(question_id) WHERE st.collection IS NULL AND (e.question_id IS NOT NULL OR s.question_id IS NOT NULL)").fetchone()['n']==1
            assert c.execute('SELECT count(*) n FROM hardest_editorial_member').fetchone()['n']==120
        assert snapshot(c)==initial
    report={'passed':True,'database':DATABASE,'forced_mid_import_failure_rolled_back':True,
            'twenty_independent_answers_promote':True,'repeat_profile_does_not_inflate':True,
            'approved_school_question_returns':True,'overflow_kept_in_reserve':True,
            'all_test_rows_and_scores_rolled_back':True,'production_test_writes':0}
    write(OUT/'transactions-report.json',report);print(json.dumps(report))


if __name__=='__main__':main()
