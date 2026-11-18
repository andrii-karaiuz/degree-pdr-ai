"""Investigate timestamp churn read-only; reproduce only with a synthetic test row."""
import json
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

from local_postgres import ProjectPostgres
from video_lectures_isolated import IsolatedPostgres
from video_lectures_4_6 import BATCH
from transcribe_video_pilot import atomic_json
from backend.app.theory import TheoryStore
from backend.app.explanations import text_sha


def investigate():
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        summary=c.execute('SELECT count(*) AS rows,max(updated_at) AS latest FROM regulation_progress').fetchone()
        logging=c.execute("SELECT name,setting FROM pg_settings WHERE name IN ('log_statement','logging_collector','log_min_duration_statement')").fetchall()
        # Only aggregate application metadata; no profile IDs, bodies or query values.
        clients=c.execute("""SELECT application_name,count(*) AS connections,min(backend_start) AS earliest_connection
            FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()
            GROUP BY application_name ORDER BY application_name""").fetchall()
    with IsolatedPostgres().connect() as c:
        c.execute('SET default_transaction_read_only=off')
        with c.transaction(force_rollback=True):
            profile=uuid4()
            c.execute("INSERT INTO anonymous_profile(id,token_sha256,expires_at) VALUES(%s,%s,now()+interval '1 day')",(profile,text_sha(str(profile))))
            block=c.execute('SELECT id FROM regulation_block ORDER BY id LIMIT 1').fetchone()['id']
            store=TheoryStore(SimpleNamespace(connection=lambda:nullcontext(c)))
            store.progress(profile,block)
            first=c.execute('SELECT block_id,updated_at FROM regulation_progress WHERE profile_id=%s',(profile,)).fetchone()
            store.progress(profile,block)
            second=c.execute('SELECT block_id,updated_at FROM regulation_progress WHERE profile_id=%s',(profile,)).fetchone()
            assert first['block_id']==second['block_id'] and first['updated_at']!=second['updated_at']
        assert not c.execute('SELECT 1 FROM anonymous_profile WHERE id=%s',(profile,)).fetchone()
    result={'production_access':'read-only aggregate metadata only','production_summary':summary,
        'postgres_logging':logging,'application_connections':clients,
        'actual_historical_request_identified':False,
        'historical_limitation':'SQL statement logging was disabled; no request audit proves which client wrote the historical row.',
        'reproduced_in_isolated_database':{'same_block_saved_twice':True,'only_updated_at_changed':True,
            'synthetic_records_fully_rolled_back':True,'production_writes':0},
        'mechanism':'TheoryPage IntersectionObserver/pagehide sends PUT /api/theory/progress; TheoryStore.progress updates updated_at even when block_id is unchanged.',
        'inference_only':'A normal reader page, navigation or reload can change the fingerprint without changing the reading block; this does not identify the historical actor.',
        'progress_restored_or_overwritten':False}
    atomic_json(BATCH/'progress-investigation.json',json.loads(json.dumps(result,default=str)))
    print(json.dumps(result,default=str,ensure_ascii=False))


if __name__=='__main__': investigate()
