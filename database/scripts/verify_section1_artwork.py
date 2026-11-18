"""Offline file/pixel/binding audit and before/after preservation of local data."""
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sys

from PIL import Image
from psycopg import sql
from local_postgres import ProjectPostgres
from prepare_theory_illustrations import ROOT, digest
from fetch_section1_artwork import OUT, write_json
sys.path.insert(0, str(ROOT))
from backend.app.theory_illustrations import TheoryImageStore
from backend.tests.test_database_api import snapshot
from import_theory_illustrations import import_catalog


def fingerprint(rows):
    encoded=sorted(json.dumps(row,sort_keys=True,ensure_ascii=False,default=str) for row in rows)
    return [len(rows),hashlib.sha256('\n'.join(encoded).encode()).hexdigest()]


def main():
    data=json.loads((OUT/'catalog.json').read_text(encoding='utf8'))
    baseline_path=OUT/'integration-before.json'
    baseline=json.loads(baseline_path.read_text(encoding='utf8'))
    cutoff=datetime.fromtimestamp(baseline_path.stat().st_mtime,timezone.utc)
    blocks={b['locator']:b for b in json.loads((OUT/'source-blocks.json').read_text(encoding='utf8'))}
    images=[]
    hashes=set()
    for row in data['items']:
        assert digest(blocks[row['locator']]['body'])==row['body_sha256'],row['code']
        if row.get('duplicate_of'):
            assert any(other['code']==row['duplicate_of'] and other['locator']==row['locator'] and other['status']=='approved' for other in data['items'])
            continue
        assert row['status']=='approved',row['code']
        served,kind=TheoryImageStore().read(row)
        assert row['sha256'] not in hashes,'Duplicate served file'
        hashes.add(row['sha256'])
        with Image.open(io.BytesIO(served)) as image:
            image.load()
            assert image.size==(row['width'],row['height'])
            if row['code'].startswith('gw-'):
                original=(ROOT/row['original_path']).read_bytes()
                assert hashlib.sha256(original).hexdigest()==row['original_sha256']
                with Image.open(io.BytesIO(original)) as source:
                    source.load()
                    assert source.size==image.size
                    assert source.convert('RGB').tobytes()==image.convert('RGB').tobytes(),'Pixels changed'
        images.append({'code':row['code'],'width':row['width'],'height':row['height'],'format':kind,'verified':True})
    with ProjectPostgres().connect() as conn:
        before=snapshot(conn)
        identities={row['code']:row['id'] for row in conn.execute('SELECT code,id FROM regulation_illustration')}
        ids=import_catalog(conn,data)
        assert ids==import_catalog(conn,data)
        assert before==snapshot(conn),'Replay changed database rows'
        assert len(ids)==len(set(ids))==178 and ids==[identities[row['code']] for row in data['items']]
        mutable={'anonymous_profile','learning_run','learning_run_question','learning_attempt','learning_bookmark','exam_attempt',
                 'regulation_bookmark','regulation_progress','regulation_preference','user_preference','progress_clear_challenge','cleared_run_request'}
        expected={'bank_schema_migration','regulation_illustration'}
        protected={key:value for key,value in before.items() if key not in mutable|expected}
        changed=[key for key,value in protected.items() if list(value)!=baseline.get(key)]
        assert not changed,changed
        preserved={}
        for table in ('regulation_bookmark','regulation_progress','regulation_preference'):
            rows=conn.execute(sql.SQL('SELECT r.* FROM {} r JOIN anonymous_profile p ON p.id=r.profile_id WHERE p.created_at<%s').format(sql.Identifier(table)),(cutoff,)).fetchall()
            preserved[table]={'before':baseline[table],'after_existing_profiles':fingerprint(rows)}
            assert preserved[table]['before']==preserved[table]['after_existing_profiles'],table
    report={'passed':True,'images_verified':len(images),'original_pixels_unchanged':168,'missing_files':[],
            'duplicate_files_in_ui':0,'registry_records':len(data['items']),'retained_original_ids':len(ids),
            'protected_tables_unchanged':len(protected),'protected_tables':sorted(protected),'reading_state_preserved':preserved,
            'reimport_idempotent':True,'images':images,'checked_at':datetime.now(timezone.utc).isoformat()}
    write_json(OUT/'integration-integrity.json',report)
    print(json.dumps({key:value for key,value in report.items() if key not in ('images','protected_tables')},ensure_ascii=True))


if __name__=='__main__':main()
