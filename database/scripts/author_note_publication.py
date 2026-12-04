"""Transactional owner-approved author_note import; never replace learner explanations.

Only evidence.author_note and the dependent current artwork proof hashes are
written. Production requires a verified backup and successful isolated checks.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from psycopg import sql
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from local_postgres import ProjectPostgres, OWNER, clean_environment
from backend.app.explanations import ExplanationStore, question_snapshot, text_sha
from backend.app.explanation_illustrations import proof_sha

UI = ROOT / 'database/review-ui/author-notes'
EXPORT = UI / 'pdr-author-note-decisions-2026-11-21T10-27-11.730Z.json'
OUT = ROOT / 'database/generated/author-note-publication/20261121'
ALLOWED_TABLES = {'question_rule_review', 'question_explanation', 'explanation_illustration'}
DECISION_FIELDS = {'question_id', 'source_key', 'question_sha256', 'explanation_sha256',
                   'basis_sha256', 'proposed_note_sha256', 'status', 'note_text', 'reviewer_comment', 'updated_at'}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf8')
    temp.replace(path)


def validate_export(dataset, envelope):
    """No database access. Fail the whole import if any identity/proof is invalid."""
    if set(envelope) != {'format', 'payload', 'sha256'} or envelope['format'] != 'degree-pdr-author-note-decisions/1':
        raise ValueError('Unexpected decision export format')
    payload = envelope['payload']
    if not isinstance(payload, dict) or text_sha(canonical(payload)) != envelope['sha256']:
        raise ValueError('Decision checksum mismatch')
    if set(payload) != {'dataset_id', 'edition', 'purpose', 'published', 'current_question_id', 'decisions'}:
        raise ValueError('Unexpected decision fields')
    if (payload['dataset_id'] != dataset['dataset_id'] or payload['edition'] != dataset['edition']
            or payload['purpose'] != 'editorial_review_only' or payload['published'] is not False):
        raise ValueError('Wrong review dataset/edition')
    questions = {q['id']: q for q in dataset['records']}
    if len(questions) != len(dataset['records']) or len(payload['decisions']) != len(questions):
        raise ValueError('Incomplete or duplicate question set')
    seen, keys = set(), set()
    for row in payload['decisions']:
        if not isinstance(row, dict) or set(row) != DECISION_FIELDS:
            raise ValueError('Invalid decision fields')
        q = questions.get(row['question_id'])
        if not q or row['question_id'] in seen or row['source_key'] in keys:
            raise ValueError('Unknown or duplicate question')
        seen.add(row['question_id']);keys.add(row['source_key'])
        if row['source_key'] != q['source_key']:
            raise ValueError('Wrong source_key')
        for field in ('question_sha256', 'explanation_sha256', 'basis_sha256', 'proposed_note_sha256'):
            if row[field] != q[field]:raise ValueError('Changed review snapshot: ' + q['source_key'])
        if (text_sha(q['proposed_note']) != q['proposed_note_sha256']
                or text_sha(q['published_explanation']) != q['explanation_sha256']
                or text_sha(canonical(q['verification'])) != q['basis_sha256']):
            raise ValueError('Corrupt review data: ' + q['source_key'])
        if row['status'] not in ('approved', 'rejected', 'unreviewed'):
            raise ValueError('Unsupported decision')
        for field in ('note_text', 'reviewer_comment'):
            if not isinstance(row[field], str) or len(row[field]) > 6000:raise ValueError('Invalid text')
        if row['status'] != 'unreviewed':
            stamp = datetime.fromisoformat(row['updated_at'])
            if stamp.tzinfo is None:raise ValueError('Decision timestamp needs a timezone')
        if row['status'] == 'approved' and not row['note_text'].strip():raise ValueError('Empty approved note')
        if q['kind'] not in ('outdated_rule', 'test_inaccuracy', 'key_source_conflict'):
            raise ValueError('Unsupported note basis')
        for identity in q['source_ids']:
            source = dataset['sources'][identity]
            parsed = urlsplit(source['url'])
            if (text_sha(canonical(source)) != q['verification']['sources_sha256'][identity]
                    or parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password):
                raise ValueError('Invalid source proof')
    if payload['current_question_id'] is not None and payload['current_question_id'] not in questions:
        raise ValueError('Invalid current question')
    return {'dataset': dataset, 'decisions': payload['decisions'], 'questions': questions,
            'counts': dict(Counter(row['status'] for row in payload['decisions']))}


def load_bundle():
    data = json.loads((UI / 'data.json').read_text(encoding='utf8'))
    envelope = json.loads(EXPORT.read_text(encoding='utf8'))
    bundle = validate_export(data, envelope)
    bundle.update(decision_file_sha256=digest(EXPORT), dataset_file_sha256=digest(UI / 'data.json'))
    if bundle['counts'] != {'approved': 52, 'rejected': 2}:
        raise ValueError('This publication expects exactly the owner-supplied 52 approved and 2 rejected decisions')
    return bundle


class ReadOnlyPublicationView(ExplanationStore):
    """Read the real publication proofs without creating or locking a learner run."""
    @staticmethod
    def authorize(*args):pass


def published_view(c, question_id):
    return ReadOnlyPublicationView.__new__(ReadOnlyPublicationView)._read(c, None, None, question_id)


def plan(c, bundle, *, lock=False):
    revision = c.execute('SELECT id,source_sha256 FROM regulation_revision WHERE is_current').fetchone()
    expected = bundle['dataset']['regulation_revision']
    if not revision or revision['id'] != expected['id'] or revision['source_sha256'] != expected['source_sha256']:
        raise ValueError('Normative revision changed')
    release = c.execute('SELECT 1 FROM bank_release WHERE edition=%s', (bundle['dataset']['edition'],)).fetchone()
    if not release:raise ValueError('Bank edition is absent')
    rows = []
    for decision in bundle['decisions']:
        record = bundle['questions'][decision['question_id']]
        q = question_snapshot(c, record['id'])
        if q['source_key'] != decision['source_key'] or q['sha256'] != decision['question_sha256']:
            raise ValueError('Live question changed: ' + decision['source_key'])
        payload = published_view(c, q['id'])
        if payload['status'] != 'ready':raise ValueError('Main explanation not published: ' + q['source_key'])
        external = payload.get('external')
        # The review exporter omitted empty application paragraphs. The runtime
        # note guard binds the unfiltered join. Compare the same visible text,
        # then bind to the exact runtime value without changing any paragraph.
        learner_text = external['explanation_text'] if external else '\n\n'.join(
            r['application_text'] for r in payload['rules'] if r['application_text'])
        runtime_text = external['explanation_text'] if external else '\n\n'.join(r['application_text'] for r in payload['rules'])
        if text_sha(learner_text) != decision['explanation_sha256']:
            raise ValueError('Published explanation changed: ' + q['source_key'])
        table = 'question_explanation' if external else 'question_rule_review'
        conditions = sql.SQL('question_id=%s')
        values = [q['id']]
        if not external:
            conditions += sql.SQL(' AND revision_id=%s');values.append(revision['id'])
        carrier = c.execute(sql.SQL('SELECT * FROM {} WHERE {}{}').format(
            sql.Identifier(table), conditions, sql.SQL(' FOR UPDATE') if lock else sql.SQL('')), values).fetchone()
        if not carrier:raise ValueError('Missing explanation carrier')
        source_id = 'cardiac_guidance' if 'cardiac_guidance' in record['source_ids'] else record['source_ids'][0]
        source = bundle['dataset']['sources'][source_id]
        note = {
            'status': 'verified', 'kind': record['kind'], 'text': decision['note_text'],
            'text_sha256': text_sha(decision['note_text']), 'question_sha256': q['sha256'],
            'explanation_sha256': text_sha(runtime_text),
            'source_title': source['title'], 'source_url': source['url'],
            'reviewed_by': 'owner:author-note-export', 'reviewed_at': decision['updated_at'],
            'approval_kind': 'manual_export', 'independent_expert_confirmation': False,
            'decision_file_sha256': bundle['decision_file_sha256'],
            'decision_sha256': text_sha(canonical(decision)), 'dataset_id': bundle['dataset']['dataset_id'],
            'basis_sha256': record['basis_sha256'], 'review_explanation_sha256': decision['explanation_sha256'],
            'sources': [bundle['dataset']['sources'][identity] for identity in record['source_ids']],
        }
        rows.append({'source_key': q['source_key'], 'question_id': q['id'], 'status': decision['status'],
                     'table': table, 'where': conditions, 'where_values': values, 'carrier': carrier,
                     'note': note, 'payload': payload})
    return rows


def table_fingerprints(c, *, omit_notes=False):
    result = {}
    for row in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"):
        table = row['tablename']
        value = sql.SQL('to_jsonb(t)')
        if omit_notes and table in {'question_rule_review', 'question_explanation'}:
            value = sql.SQL("(to_jsonb(t)-'evidence')||jsonb_build_object('evidence',t.evidence-'author_note')")
        elif omit_notes and table == 'explanation_illustration':
            value = sql.SQL("to_jsonb(t)-'review_sha256'")
        result[table] = c.execute(sql.SQL("SELECT count(*) AS count,md5(coalesce(string_agg(({})::text,'|' ORDER BY ({})::text),'')) AS digest FROM {} t").format(
            value, value, sql.Identifier(table))).fetchone()
    return result


def apply_notes(c, bundle):
    """Caller owns the transaction. Locks and validation finish before any write."""
    c.execute('SELECT pg_advisory_xact_lock(173742119)')
    rows = plan(c, bundle, lock=True)
    counts = Counter()
    for row in rows:
        if row['status'] != 'approved':counts['rejected_skipped'] += 1;continue
        evidence = copy.deepcopy(row['carrier']['evidence'])
        old = evidence.get('author_note')
        if old == row['note']:counts['unchanged'] += 1;continue
        if old is not None:raise ValueError('Existing different note requires explicit reconciliation: ' + row['source_key'])
        evidence['author_note'] = row['note']
        changed = c.execute(sql.SQL('UPDATE {} SET evidence=%s WHERE {} AND evidence=%s').format(
            sql.Identifier(row['table']), row['where']), [Jsonb(evidence), *row['where_values'], Jsonb(row['carrier']['evidence'])]).rowcount
        if changed != 1:raise ValueError('Concurrent explanation edit: ' + row['source_key'])
        if row['table'] == 'question_rule_review':
            # Artwork is bound to the whole review evidence, including its new
            # optional note. Refresh only already-current verified selections;
            # never revive a stale selection or alter an image/permission.
            refreshed = c.execute('''UPDATE explanation_illustration SET review_sha256=%s
                WHERE question_id=%s AND revision_id=%s AND review_status='verified' AND review_sha256=%s''',
                (proof_sha(evidence), row['question_id'], row['carrier']['revision_id'],
                 proof_sha(row['carrier']['evidence']))).rowcount
            if refreshed:counts['artwork_proofs_refreshed'] += refreshed
        counts['imported'] += 1
    # Check the real publication guard, exact final text and absence on rejected
    # questions before the caller can commit the transaction.
    for row in rows:
        after = published_view(c, row['question_id'])
        if row['status'] == 'approved':
            if after.get('author_note', {}).get('text') != row['note']['text']:
                raise ValueError('Note not released by publication guard: ' + row['source_key'])
        elif after.get('author_note') != row['payload'].get('author_note'):
            raise ValueError('Rejected question changed')
        before_main = {k: v for k, v in row['payload'].items() if k != 'author_note'}
        after_main = {k: v for k, v in after.items() if k != 'author_note'}
        if before_main != after_main:
            changed = [key for key in set(before_main) | set(after_main) if before_main.get(key) != after_main.get(key)]
            raise ValueError('Main explanation changed: ' + row['source_key'] + ': ' + ', '.join(changed))
    return dict(counts)


def backup(bundle):
    folder = OUT / 'backup';folder.mkdir(parents=True, exist_ok=True)
    manifest = folder / 'manifest.json'
    if manifest.exists():
        saved = json.loads(manifest.read_text(encoding='utf8'))
        if (saved['decision_file_sha256'] != bundle['decision_file_sha256']
                or saved['dataset_file_sha256'] != bundle['dataset_file_sha256']
                or digest(folder / 'decisions.json') != bundle['decision_file_sha256']
                or digest(folder / 'database.dump') != saved['dump_sha256']):
            raise ValueError('Existing backup does not match the current import')
        return saved
    if (folder / 'database.dump').exists():raise ValueError('Incomplete backup retained; inspect before retrying')
    shutil.copy2(EXPORT, folder / 'decisions.json');shutil.copy2(UI / 'data.json', folder / 'data.json')
    db = ProjectPostgres()
    with db.connect() as c, c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        rows = plan(c, bundle)
        write(folder / 'public-explanation-state.json', [{k: row[k] for k in ('source_key', 'question_id', 'table', 'carrier')} for row in rows])
        write(folder / 'table-fingerprints.json', table_fingerprints(c))
    args = db.connection_args();binary = Path(db.settings()['bin'])
    env = clean_environment();env['PGPASSFILE'] = str(db.root / 'owner.pgpass')
    dump = folder / 'database.dump'
    subprocess.run([str(binary / 'pg_dump.exe'), '-h', '127.0.0.1', '-p', '55432', '-U', OWNER,
                    '-d', args['dbname'], '--no-password', '--format=custom', '--no-owner', '--no-acl', '--file=' + str(dump)],
                   env=env, capture_output=True, check=True, timeout=180)
    listing = subprocess.run([str(binary / 'pg_restore.exe'), '--list', str(dump)], env=env, capture_output=True, check=True, timeout=30)
    (folder / 'archive-list.txt').write_bytes(listing.stdout)
    saved = {'created_at': datetime.now(timezone.utc).isoformat(), 'database': args['dbname'],
             'decision_file_sha256': bundle['decision_file_sha256'], 'dataset_file_sha256': bundle['dataset_file_sha256'],
             'dump_sha256': digest(dump), 'dump_bytes': dump.stat().st_size, 'archive_list_verified': True,
             'decisions': bundle['counts']}
    write(manifest, saved)
    return saved


def audit(c, bundle):
    rows = plan(c, bundle)
    approved = [row for row in rows if row['status'] == 'approved']
    for row in approved:
        assert row['payload'].get('author_note', {}).get('text') == row['note']['text'], row['source_key']
    return {'published': len(approved), 'exact_note_text': True,
            'rejected': [{'source_key': row['source_key'], 'has_note': bool(row['payload'].get('author_note'))}
                         for row in rows if row['status'] == 'rejected'],
            'source_keys': [row['source_key'] for row in approved]}


def publish():
    bundle = load_bundle();backup(bundle)
    for name in ('isolated-import.json', 'isolated-api-tests.json', 'browser/results.json', 'frontend-checks.json'):
        proof = json.loads((OUT / name).read_text(encoding='utf8'))
        if proof.get('passed') is not True or proof.get('decision_file_sha256') != bundle['decision_file_sha256']:
            raise ValueError('Missing/mismatched successful validation: ' + name)
    with ProjectPostgres().connect() as c:
        c.execute('SET default_transaction_read_only=off')
        with c.transaction():
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            before = table_fingerprints(c);protected = table_fingerprints(c, omit_notes=True)
            result = apply_notes(c, bundle)
            after = table_fingerprints(c)
            if protected != table_fingerprints(c, omit_notes=True):raise ValueError('Protected fields changed; rolling back')
            actual = audit(c, bundle)
            changed = [table for table in before if before[table] != after[table]]
            if not set(changed).issubset(ALLOWED_TABLES):raise ValueError('Unexpected table change; rolling back')
        write(OUT / 'production-publication.json', {'passed': True, 'counts': result, **actual,
              'changed_tables': changed, 'protected_fields_unchanged': True,
              'comparison_scope': 'one repeatable-read transaction; no test attempts in production',
              'decision_file_sha256': bundle['decision_file_sha256']})
    print(json.dumps({'counts': result, **actual}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser();parser.add_argument('command', choices=['validate', 'backup', 'publish', 'audit'])
    args = parser.parse_args();bundle = load_bundle()
    if args.command == 'validate':
        with ProjectPostgres().connect() as c, c.transaction():
            c.execute('SET TRANSACTION READ ONLY');rows = plan(c, bundle)
        print(json.dumps({'counts': bundle['counts'], 'all_question_and_explanation_snapshots_match': True,
                          'carrier_tables': dict(Counter(row['table'] for row in rows if row['status'] == 'approved'))}))
    elif args.command == 'backup':print(json.dumps(backup(bundle)))
    elif args.command == 'publish':publish()
    else:
        with ProjectPostgres().connect() as c, c.transaction():
            c.execute('SET TRANSACTION READ ONLY');print(json.dumps(audit(c, bundle), ensure_ascii=False))
