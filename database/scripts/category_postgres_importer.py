"""Category-aware importer revision. Original QC-bound importer stays byte-identical.

Retains reviewed additive category evidence when replaying older immutable bundles.
All original source, answer, media, fingerprint and transaction checks are retained.
"""
from __future__ import annotations
import argparse, json, os
import sys
from datetime import datetime
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from bank_adapter import (ROOT, FORCED_REVIEW, checks_ready, fingerprint, prepare_bank,
                          read, source_fingerprint)
from import_official import local_path, sha


class ImportConflict(ValueError):
    """Refuse an unsafe change; the surrounding transaction is rolled back."""


def apply_migrations(conn):
    """Only an empty DB or a DB managed by this migration ledger is accepted."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('degree-pdr-migrations',0))")
        ledger = conn.execute("SELECT to_regclass('bank_schema_migration') AS name").fetchone()['name']
        if ledger is None:
            if conn.execute("SELECT to_regclass('bank_release') AS name").fetchone()['name']:
                raise ImportConflict('Existing unregistered schema: reconcile migrations explicitly')
            conn.execute('CREATE TABLE bank_schema_migration (name text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())')
        for path in sorted((ROOT/'database/migrations').glob('*.sql')):
            digest = sha(path)
            old = conn.execute('SELECT sha256 FROM bank_schema_migration WHERE name=%s', (path.name,)).fetchone()
            if old:
                if old['sha256'] != digest:
                    raise ImportConflict('Applied migration changed: '+path.name)
                continue
            sql = path.read_text(encoding='utf-8').strip()
            if not sql.startswith('BEGIN;') or not sql.endswith('COMMIT;'):
                raise ImportConflict('Expected a transactional migration')
            conn.execute(sql[len('BEGIN;'):-len('COMMIT;')], prepare=False)
            if path.name == '059_name_field_moderation.sql':
                sys.path.insert(0, str(ROOT))
                from backend.app.name_moderation import backfill_names
                backfill_names(conn)
            if path.name == '062_nickname_policy.sql':
                sys.path.insert(0, str(ROOT))
                from backend.app.name_moderation import backfill_nicknames
                backfill_nicknames(conn)
            if path.name == '074_thematic_review_materials.sql':
                sys.path.insert(0, str(ROOT))
                from backend.app.review_thematic import seed_thematic_materials
                seed_thematic_materials(conn)
            conn.execute('INSERT INTO bank_schema_migration(name,sha256) VALUES(%s,%s)', (path.name,digest))


def validate_bundle(bundle):
    from answer_key_corrections import require_corrected_key
    if bundle.get('format') != 'degree-pdr-import/1' or bundle.get('global_errors'):
        raise ImportConflict('Invalid bundle or global validation errors')
    semantic = {k:v for k,v in bundle.items() if k not in {'bundle_sha256','input_bank','input_bank_sha256'}}
    if fingerprint(semantic) != bundle.get('bundle_sha256'):
        raise ImportConflict('Bundle checksum mismatch')
    rows = bundle['records']
    if len(rows) != bundle['expected_question_count'] or len({r['source_key'] for r in rows}) != len(rows):
        raise ImportConflict('Incomplete or duplicate record identities')
    for r in rows:
        q = r['payload']
        require_corrected_key(q)
        if r['source_key'] != q['source_key'] or source_fingerprint(q) != r['source_fingerprint']:
            raise ImportConflict('Source fingerprint mismatch: '+r['source_key'])
        ready = q.get('status') == 'confirmed' and q['source_key'] not in FORCED_REVIEW and checks_ready(r['verification'])
        if r['ready_for_use'] is not ready:
            raise ImportConflict('Inconsistent readiness: '+r['source_key'])
        if ready and (q['correct_ordinal'] not in [o['ordinal'] for o in q['options']] or
                      sum(o['is_correct'] is True for o in q['options']) != 1):
            raise ImportConflict('Invalid active answer: '+r['source_key'])


def refresh_bundle(bundle):
    """Do not trust edited checks in a JSON bundle; recheck original local evidence."""
    validate_bundle(bundle)
    bank = (ROOT/bundle['input_bank']).resolve()
    if not bank.is_relative_to(ROOT) or sha(bank) != bundle['input_bank_sha256']:
        raise ImportConflict('Canonical input changed or is outside the project')
    if read(bank).get('format')=='degree-pdr-bank/3':
        from quality_release_adapter import prepare_quality_bank
        current=prepare_quality_bank(bank,bundle['expected_question_count'])
    else:current = prepare_bank(bank, bundle['expected_question_count'])
    if current['bundle_sha256'] != bundle['bundle_sha256']:
        raise ImportConflict('Source evidence or validation results changed; prepare a new bundle')
    return current


def release_id(conn, bundle):
    r = bundle['release']
    fields = ('edition','source_url','order_date','order_number','rights_status','rights_evidence','scope','reviewer','reviewed_at')
    values = [r.get(k, 'full' if k=='scope' else None) for k in fields]
    conn.execute('INSERT INTO bank_release('+','.join(fields)+') VALUES('+','.join(['%s']*len(fields))+') ON CONFLICT(edition) DO NOTHING', values)
    old = conn.execute('SELECT * FROM bank_release WHERE edition=%s', (r['edition'],)).fetchone()
    for k in ('source_url','order_number','rights_status','rights_evidence','scope'):
        if old[k] != values[fields.index(k)]:
            raise ImportConflict('Release metadata changed: '+k)
    if str(old['order_date']) != str(r['order_date']):
        raise ImportConflict('Release date changed')
    rid = old['id']
    for d in bundle['source_documents']:
        conn.execute('INSERT INTO source_document(release_id,kind,url,sha256,page_count) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(release_id,kind) DO NOTHING',
                     (rid,d['kind'],d['url'],d['sha256'],d['page_count']))
        actual = conn.execute('SELECT kind,url,sha256,page_count FROM source_document WHERE release_id=%s AND kind=%s', (rid,d['kind'])).fetchone()
        if actual != {k:d[k] for k in actual}:
            raise ImportConflict('Different official source in the same release: '+d['kind'])
    count = conn.execute('SELECT count(*) AS n FROM source_document WHERE release_id=%s', (rid,)).fetchone()['n']
    if count != len(bundle['source_documents']):
        raise ImportConflict('Source document set changed')
    return rid


def ensure_topics(conn, rid, topics):
    result = {}
    for t in topics:
        conn.execute('INSERT INTO topic(release_id,code,title) VALUES(%s,%s,%s) ON CONFLICT(release_id,code) DO NOTHING', (rid,t['code'],t['title']))
        actual = conn.execute('SELECT id,title FROM topic WHERE release_id=%s AND code=%s', (rid,t['code'])).fetchone()
        if actual['title'] != t['title']:
            raise ImportConflict('Topic changed: '+t['code'])
        result[t['code']] = actual['id']
    actual = conn.execute('SELECT code FROM topic WHERE release_id=%s', (rid,)).fetchall()
    if {t['code'] for t in actual} != set(result):
        raise ImportConflict('Topic set changed')
    return result


def ensure_question(conn, rid, q, topic, rights):
    key = q['source_key']
    actual = conn.execute('SELECT * FROM question WHERE release_id=%s AND source_key=%s', (rid,key)).fetchone()
    expected = dict(topic_id=topic, body=q['body'], source_pages=q['source_pages'],content_sha256=q['content_sha256'])
    options = [(o['ordinal'],o['body'],o['is_correct'],q['answer_source_page']) for o in q['options']]
    images = [a for a in q['images'] if a.get('role')=='illustration']
    if actual:
        qid = actual['id']
        if any(actual[k] != v for k,v in expected.items()):
            raise ImportConflict('Immutable question changed: '+key)
        stored = conn.execute('SELECT ordinal,body,is_correct,answer_source_page FROM answer_option WHERE question_id=%s ORDER BY ordinal', (qid,)).fetchall()
        if [tuple(row.values()) for row in stored] != options:
            raise ImportConflict('Immutable options changed: '+key)
        stored_cats = conn.execute('SELECT category_code FROM question_category WHERE question_id=%s ORDER BY category_code', (qid,)).fetchall()
        expected_cats=sorted(q['categories'])
        if not expected_cats:
            # Reviewed additive heading evidence may postdate this immutable
            # import bundle. Preserve it on rerun, but never ignore arbitrary links.
            scope=conn.execute('''SELECT s.scope,s.evidence,d.sha256 FROM topic_category_scope s
                JOIN source_document d ON d.id=s.source_document_id AND d.release_id=%s AND d.kind='questions'
                WHERE s.topic_id=%s''',(rid,topic)).fetchone()
            if scope and scope['scope']=='specific' and scope['evidence'].get('method')=='explicit_heading' and scope['evidence'].get('visual_review')=='verified' and scope['evidence'].get('pdf_sha256')==scope['sha256']:
                expected_cats=sorted(scope['evidence']['categories'])
        if [r['category_code'] for r in stored_cats] != expected_cats:
            raise ImportConflict('Imported categories changed: '+key)
        media = conn.execute('SELECT qm.ordinal,m.sha256,m.source_page FROM question_media qm JOIN media_asset m ON m.id=qm.media_id WHERE qm.question_id=%s ORDER BY qm.ordinal', (qid,)).fetchall()
        if [tuple(row.values()) for row in media] != [(i,a['sha256'],a['source_page']) for i,a in enumerate(images,1)]:
            raise ImportConflict('Imported images changed: '+key)
        return qid
    qid = conn.execute('INSERT INTO question(release_id,topic_id,source_key,body,source_pages,content_sha256,reviewed_at) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id',
                       (rid,topic,key,q['body'],q['source_pages'],q['content_sha256'],datetime.fromisoformat(q['reviewed_at']))).fetchone()['id']
    for ordinal,body,correct,page in options:
        conn.execute('INSERT INTO answer_option(question_id,ordinal,body,is_correct,answer_source_page) VALUES(%s,%s,%s,%s,%s)', (qid,ordinal,body,correct,page))
    for cat in q['categories']:
        conn.execute('INSERT INTO vehicle_category(code) VALUES(%s) ON CONFLICT DO NOTHING', (cat,))
        conn.execute('INSERT INTO question_category(question_id,category_code) VALUES(%s,%s)', (qid,cat))
    for ordinal,asset in enumerate(images,1):
        conn.execute('INSERT INTO media_asset(release_id,local_path,sha256,source_page,rights_status) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(release_id,sha256,source_page) DO NOTHING',
                     (rid,asset['path'],asset['sha256'],asset['source_page'],rights))
        media = conn.execute('SELECT id FROM media_asset WHERE release_id=%s AND sha256=%s AND source_page=%s', (rid,asset['sha256'],asset['source_page'])).fetchone()['id']
        conn.execute('INSERT INTO question_media(question_id,release_id,media_id,ordinal) VALUES(%s,%s,%s,%s)', (qid,rid,media,ordinal))
    return qid


def _load_prepared(conn, bundle):
    """Internal loader for adapter output. Public file imports always refresh evidence."""
    validate_bundle(bundle)
    counts = {'staged':len(bundle['records']),'active':sum(r['ready_for_use'] for r in bundle['records'])}
    with conn.transaction():
        conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('degree-pdr:'+bundle['release']['edition'],))
        rid = release_id(conn,bundle)
        topics = ensure_topics(conn,rid,bundle['topics'])
        old_keys = {r['source_key'] for r in conn.execute('SELECT source_key FROM bank_record_review WHERE release_id=%s', (rid,)).fetchall()}
        if old_keys-set(r['source_key'] for r in bundle['records']):
            raise ImportConflict('Refuse removal of previously staged questions')
        for row in bundle['records']:
            q = row['payload']; key = row['source_key']
            old = conn.execute('SELECT * FROM bank_record_review WHERE release_id=%s AND source_key=%s', (rid,key)).fetchone()
            if old:
                if old['source_fingerprint'] != row['source_fingerprint']:
                    raise ImportConflict('Source content changed; import a new release: '+key)
                previous = old['payload'].get('correct_ordinal')
                if previous is not None and previous != q.get('correct_ordinal'):
                    raise ImportConflict('Previously confirmed answer changed: '+key)
            qid = old['question_id'] if old else None
            if row['ready_for_use'] or qid is not None:
                qid = ensure_question(conn,rid,q,topics[q['topic_code']],bundle['release']['rights_status'])
            values = (rid,key,row['source_fingerprint'],Jsonb(q),Jsonb(row['verification']),qid,row['ready_for_use'])
            conn.execute('''INSERT INTO bank_record_review(release_id,source_key,source_fingerprint,payload,verification,question_id,ready_for_use)
                VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(release_id,source_key) DO UPDATE SET
                payload=EXCLUDED.payload,verification=EXCLUDED.verification,question_id=EXCLUDED.question_id,
                ready_for_use=EXCLUDED.ready_for_use,updated_at=now()
                WHERE (bank_record_review.payload,bank_record_review.verification,bank_record_review.question_id,bank_record_review.ready_for_use)
                IS DISTINCT FROM (EXCLUDED.payload,EXCLUDED.verification,EXCLUDED.question_id,EXCLUDED.ready_for_use)''',values)
        conn.execute('INSERT INTO bank_ingest_run(release_id,bundle_sha256,counts) VALUES(%s,%s,%s) ON CONFLICT(release_id,bundle_sha256) DO NOTHING', (rid,bundle['bundle_sha256'],Jsonb(counts)))
        active = conn.execute('SELECT count(*) AS n FROM active_question WHERE release_id=%s', (rid,)).fetchone()['n']
        if active != counts['active']:
            raise ImportConflict('Database readiness count mismatch')
        projection=conn.execute('''SELECT to_regclass('question_search_document') AS search,
            to_regclass('bank_text_correction') AS corrections''').fetchone()
        if projection['corrections'] is not None:
            mismatch=conn.execute('''SELECT c.source_key,c.ordinal
                FROM bank_text_correction c
                JOIN source_document d ON d.sha256=c.document_sha256 AND d.kind='questions'
                JOIN practice_question q ON q.release_id=d.release_id AND q.source_key=c.source_key
                LEFT JOIN practice_answer_option o ON o.question_id=q.id AND o.ordinal=c.ordinal
                WHERE d.release_id=%s AND bank_display_text(q.release_id,q.source_key,c.ordinal,
                    CASE WHEN c.ordinal=0 THEN q.body ELSE o.body END) IS DISTINCT FROM c.corrected
                LIMIT 1''',(rid,)).fetchone()
            if mismatch:
                raise ImportConflict(f"Verified text boundary changed: {mismatch['source_key']} option {mismatch['ordinal']}")
        if projection['search'] is not None:
            conn.execute('REFRESH MATERIALIZED VIEW question_search_document')
        # Force deferred option/FK validation before returning from our transaction.
        conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
    return {'release_id':rid,**counts}


def load_bundle(conn, bundle):
    return _load_prepared(conn,refresh_bundle(bundle))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bundle', required=True, help='Relative to database/generated')
    p.add_argument('--migrate', action='store_true',help='Apply tracked migrations to an empty/managed database')
    args = p.parse_args()
    bundle = read(local_path(args.bundle))
    # Validate all local files before opening a database connection.
    current = refresh_bundle(bundle)
    dsn = os.environ.get('TEST_DATABASE_URL') or os.environ.get('DATABASE_URL') or ''
    with psycopg.connect(dsn,connect_timeout=5,autocommit=True,row_factory=dict_row) as conn:
        if args.migrate:apply_migrations(conn)
        result = _load_prepared(conn,current)
    print(json.dumps(result))


if __name__=='__main__':main()
