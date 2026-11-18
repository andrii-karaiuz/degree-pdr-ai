"""Back up then install the placement policy, preserving the exact 200 IDs."""
import json,shutil,sys
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from review_publication import write,sha
from import_owner_ranking_selection import snapshot
from import_remaining_explanations import backup
from import_ranking_editorial import migrate
OUT=ROOT/'database/generated/linked-hundreds-20261118'
FILE=ROOT/'database/review-ui/ranking-selection/pdr-ranking-approved-2026-11-18T13-51-30.374Z.json'
MIGRATION=ROOT/'database/migrations/037_linked_question_hundreds.sql'


def main():
    folder=OUT/'backups'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup(FILE,folder);shutil.copy2(MIGRATION,folder/MIGRATION.name)
    manifest=json.loads((folder/'manifest.json').read_text(encoding='utf8'))
    assert sha(folder/'database.dump')==manifest['dump_sha256'] and sha(folder/'owner-decisions.json')==sha(FILE)
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        c.execute('SELECT pg_advisory_xact_lock(173742134)')
        before=snapshot(c)
        original=c.execute('SELECT question_id,collection,position FROM hardest_collection_state ORDER BY question_id').fetchall()
        before_main={r['question_id'] for r in original if r['collection']=='main'}
        before_school={r['question_id'] for r in original if r['collection']=='author'}
        assert len(before_main)==len(before_school)==100
        migrated=migrate(c)
        after=snapshot(c)
        current=c.execute('SELECT question_id,collection,position,school_position,ever_main,origin_kind FROM hardest_collection_state ORDER BY question_id').fetchall()
        assert before_main=={r['question_id'] for r in current if r['collection']=='main'}
        assert before_school=={r['question_id'] for r in current if r['collection']=='author'}
        assert [r['position'] for r in original if r['collection']=='main']==[r['position'] for r in current if r['collection']=='main']
        assert sorted(r['school_position'] for r in current if r['collection']=='author')==list(range(1,101))
        changed=[t for t in before if before[t]!=after[t]]
        assert set(changed)<={'bank_schema_migration','hardest_collection_state','hardest_collection_event'},changed
        result={'migration_applied':migrated,'main':100,'additional':100,'reserve':sum(r['collection'] is None for r in current),
                'same_initial_200_ids':True,'original_main_positions_preserved':True,'protected_tables_unchanged':True,
                'changed_tables':changed,'backup':str(folder.relative_to(ROOT)),'migration_sha256':sha(MIGRATION)}
        write(folder/'before-tables.json',before);write(folder/'after-tables.json',after)
        write(folder/'placements.json',current)
    write(folder/'result.json',result);write(OUT/'migration-result.json',result)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
