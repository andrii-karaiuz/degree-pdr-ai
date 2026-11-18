"""Reviewed video seed import; full backup required before production DDL."""
import json,subprocess,sys
from pathlib import Path
from datetime import datetime,timezone
from psycopg.types.json import Jsonb
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from hardest_video_inventory import OUT,write
from review_publication import sha,fingerprints
from import_remaining_explanations import backup
from local_postgres import ProjectPostgres
from backend.app.explanations import question_snapshot
MIGRATION=ROOT/'database/migrations/034_hardest_question_ranking.sql'

def apply(c):
    selection=OUT/'verified-selection.json';data=json.loads(selection.read_text(encoding='utf8'))
    assert 0<len(data['records'])<=100 and data['count']==len(data['records'])
    done=c.execute('SELECT sha256 FROM bank_schema_migration WHERE name=%s',(MIGRATION.name,)).fetchone()
    if done:assert done['sha256']==sha(MIGRATION)
    else:
        text=MIGRATION.read_text(encoding='utf8').strip();c.execute(text[len('BEGIN;'):-len('COMMIT;')])
        c.execute('INSERT INTO bank_schema_migration(name,sha256) VALUES(%s,%s)',(MIGRATION.name,sha(MIGRATION)))
    for r in data['records']:
        assert question_snapshot(c,r['question_id'])['sha256']==r['question_sha256']
        prior=c.execute('SELECT initial_rank,initial_score,question_sha256 FROM hardest_question_seed WHERE question_id=%s',(r['question_id'],)).fetchone()
        expected={'initial_rank':r['initial_rank'],'initial_score':r['initial_score'],'question_sha256':r['question_sha256']}
        if prior:assert prior==expected
        else:c.execute('INSERT INTO hardest_question_seed(question_id,initial_rank,initial_score,question_sha256,evidence) VALUES(%s,%s,%s,%s,%s)',
            (r['question_id'],r['initial_rank'],r['initial_score'],r['question_sha256'],Jsonb({'selection_sha256':sha(selection),'record':r})))
        # Preserve the earliest verified timestamp in each source, not every
        # revisiting of a question during a lecture.
    permitted={r['question_id'] for r in data['records']};seen=set()
    for r in json.loads((OUT/'verified-occurrences.json').read_text(encoding='utf8')):
        pair=(r['question_id'],r['youtube_id'])
        if pair in seen or r['question_id'] not in permitted:continue
        seen.add(pair)
        snapshot=question_snapshot(c,r['question_id'])
        proof={'question_sha256':snapshot['sha256'],'frame_sha256':r['frame_sha256'],'video_sha256':r['video_sha256'],
            'timestamp_kind':r['timestamp_kind'],'first_appearance_bracket':r['first_appearance_bracket'],
            'mapping_reviewed':True,'explanation_endorsed':False}
        c.execute('INSERT INTO hardest_question_source(question_id,youtube_id,video_title,start_seconds,evidence) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',
            (r['question_id'],r['youtube_id'],r['video_title'],r['start_seconds'],Jsonb(proof)))
    c.execute('SELECT refresh_hardest_ranking()')
    return {'seed_questions':len(data['records']),'source_links':len(seen),
        'rated_questions':c.execute('SELECT count(*) AS n FROM hardest_question_rating').fetchone()['n']}

if __name__=='__main__':
    assert '--apply' in sys.argv,'Explicit --apply required; use the isolated runner for rehearsal'
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');folder=OUT/'publication'/stamp
    backup(OUT/'verified-selection.json',folder)
    with ProjectPostgres().connect() as c:
        before=fingerprints(c);c.execute('SET default_transaction_read_only=off')
        with c.transaction():result=apply(c)
        after=fingerprints(c)
    changed=[t for t in before if before[t]!=after[t]]
    assert set(changed)<= {'bank_schema_migration'},changed
    write(folder/'result.json',{'result':result,'before':before,'after':after,'existing_tables_changed':changed,'protected_data_unchanged':True})
    print(json.dumps({'result':result,'backup':str(folder),'existing_tables_changed':changed}))
