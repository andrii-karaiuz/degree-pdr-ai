"""Back up, import the owner's exact approval, and audit before committing.

No automatic choice, migrations, score recalculation or learner writes.
"""
import argparse,json,sys
from datetime import datetime,timezone
from pathlib import Path
from psycopg import sql
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from import_ranking_editorial import validate,apply
from import_remaining_explanations import backup
from review_publication import sha,write

OUT=ROOT/'database/generated/editorial-ranking/owner-import-20261118'
ALLOWED={'hardest_editorial_import','hardest_editorial_member','hardest_collection_state','hardest_collection_event'}


def snapshot(c):
    # The caller already owns a repeatable-read transaction, possibly writable.
    return {r['tablename']:c.execute(sql.SQL("SELECT count(*) AS count,md5(coalesce(string_agg(to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text),'')) AS digest FROM public.{} t").format(sql.Identifier(r['tablename']))).fetchone()
            for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").fetchall()}


def run(path,do_apply=False):
    path=path.resolve();file_sha=sha(path)
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION READ ONLY');bundle=validate(c,path)
    counts={k:sum(r['collection']==k for r in bundle['records']) for k in ('main','author')}
    if not do_apply:return {'validation':'ready','counts':counts,'database_writes':0}
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    folder=OUT/'backups'/stamp
    backup(path,folder)
    assert sha(path)==sha(folder/'owner-decisions.json')==file_sha
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        c.execute('SELECT pg_advisory_xact_lock(173742134)')
        before=snapshot(c)
        checked=validate(c,path);assert checked['sha256']==bundle['sha256']
        result=apply(c,checked)
        after=snapshot(c)
        changed=[t for t in set(before)|set(after) if before.get(t)!=after.get(t)]
        assert set(changed)<=ALLOWED,changed
        members=c.execute('SELECT question_id,collection,initial_rank,initial_score FROM hardest_editorial_member WHERE approval_export_sha256=%s ORDER BY question_id',(checked['sha256'],)).fetchall()
        expected={r['question_id']:r['collection'] for r in checked['records']}
        assert {r['question_id']:r['collection'] for r in members}==expected
        placement=c.execute('SELECT collection,count(*) AS count FROM hardest_collection_state GROUP BY collection').fetchall()
        totals={r['collection']:r['count'] for r in placement}
        assert totals.get('main',0)==100 and totals.get('author',0)<=100,totals
        actual_main={r['question_id'] for r in c.execute("SELECT question_id FROM hardest_collection_state WHERE collection='main'").fetchall()}
        actual_school={r['question_id'] for r in c.execute("SELECT question_id FROM hardest_collection_state WHERE collection='author'").fetchall()}
        assert not actual_main&actual_school
        if result['inserted']:
            assert actual_main=={r['question_id'] for r in checked['baseline']}|{qid for qid,kind in expected.items() if kind=='main'}
            assert {qid for qid,kind in expected.items() if kind=='author'}<=actual_main|actual_school|{r['question_id'] for r in c.execute('SELECT question_id FROM hardest_collection_state WHERE collection IS NULL').fetchall()}
        report={'result':result,'export_file_sha256':file_sha,'approval_payload_sha256':checked['sha256'],
                'backup':str(folder.relative_to(ROOT)),'changed_tables':sorted(changed),
                'protected_tables_unchanged':True,'initial_seed_and_rating_unchanged':True,
                'main_visible':totals.get('main',0),'school_visible':totals.get('author',0),
                'editorial_reserve':totals.get(None,0),'overlap':0,'members':members}
        write(folder/'before-tables.json',before);write(folder/'after-tables.json',after)
    # Reached only after a successful COMMIT.
    write(folder/'result.json',report);write(OUT/'latest-import.json',report)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('file',type=Path);p.add_argument('--apply',action='store_true');args=p.parse_args()
    print(json.dumps(run(args.file,args.apply),ensure_ascii=False,indent=2))
