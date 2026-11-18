"""Private expert handoff, strict validation and opt-in atomic editorial import.

Uses the existing normative and external publication validators. No network
requests, question/key changes, migrations or personal-data writes. The expert
confirmation is a documented operator attestation, not digital identity proof.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import io
import json
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from psycopg.types.json import Jsonb

from external_explanations import publish as publish_external, safe_source_url
from local_postgres import ROOT, ProjectPostgres
from question_rule_backup import canonical, digest
from question_rule_batches import publish as publish_rules
from backend.app.explanations import external_publication_sha, question_snapshot, text_sha

READONLY = ['question_id', 'question_number', 'question_text', 'answer_options', 'saved_correct_option',
            'illustrations', 'queue', 'risk_case', 'reason', 'proposed_explanation', 'proposed_sources',
            'question_sha256', 'state_sha256']
EDITABLE = ['expert_decision', 'expert_name', 'expert_notes', 'all_options_reviewed', 'images_reviewed',
            'key_matches', 'conflict_resolved', 'approved_explanation', 'approved_rules_json',
            'approved_source_title', 'approved_source_url', 'approved_source_section', 'approved_source_date',
            'approved_source_checked_at', 'approved_source_local_path', 'approved_source_sha256',
            'approved_explanation_type', 'support_rationale']
FIELDS = READONLY + EDITABLE
PENDING = {'candidate', 'source_conflict', 'no_source'}


def local_file(value):
    p = (ROOT / value).resolve()
    if not p.is_relative_to((ROOT / 'database/generated').resolve()):
        raise ValueError('Expert materials must stay under ignored database/generated/')
    return p


def serial(value):
    return json.loads(canonical(value))


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    with path.open('x', encoding='utf8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2, default=str)


def current_state(c, question_id, revision_id):
    return serial({
        'pdr': c.execute('SELECT * FROM question_rule_review WHERE question_id=%s AND revision_id=%s',
                         (question_id, revision_id)).fetchone(),
        'links': c.execute('SELECT * FROM regulation_question WHERE question_id=%s AND revision_id=%s ORDER BY priority,block_id',
                           (question_id, revision_id)).fetchall(),
        'external': c.execute('SELECT * FROM question_explanation WHERE question_id=%s', (question_id,)).fetchone(),
    })


def csv_safe(value):
    value = str(value if value is not None else '')
    return "'" + value if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else value


def readonly_cells(row):
    q = row['question']
    return {k: csv_safe(v) for k, v in {
        'question_id': q['id'], 'question_number': q['source_key'], 'question_text': q['body'],
        'answer_options': '\n'.join(f"{x['ordinal']}. {x['body']}" for x in q['options']),
        'saved_correct_option': ','.join(str(x['ordinal']) for x in q['options'] if x['is_correct']),
        'illustrations': '\n'.join(x['package_path'] for x in row['images']), 'queue': row['queue'],
        'risk_case': canonical(row['risk']) if row['risk'] else '', 'reason': row['reason'],
        'proposed_explanation': row['proposed_explanation'], 'proposed_sources': canonical(row['sources']),
        'question_sha256': q['sha256'], 'state_sha256': row['state_sha256'],
    }.items()}


def build_registry(c, risks):
    revision = c.execute('SELECT * FROM regulation_revision WHERE is_current').fetchone()
    rows = c.execute('''SELECT r.question_id FROM question_rule_review r
        LEFT JOIN question_explanation e ON e.question_id=r.question_id
        WHERE r.revision_id=%s AND (r.status='candidate' OR
          (r.status='no_direct_rule' AND e.review_status IN ('candidate','source_conflict','no_source')))
        ORDER BY r.question_id''', (revision['id'],)).fetchall()
    ids = {r['question_id'] for r in rows}
    risk_by_id = {r['question_id']: r for r in risks}
    if len(risk_by_id) != len(risks) or not set(risk_by_id).issubset(ids):
        raise ValueError('Risk list must contain unique unresolved questions')
    records = []
    for identity in sorted(ids):
        q = question_snapshot(c, identity)
        state = current_state(c, identity, revision['id'])
        pdr, external = state['pdr'], state['external']
        queue = 'pdr_candidate' if pdr['status'] == 'candidate' else 'external_' + external['review_status']
        sources = []
        for link in state['links']:
            block = c.execute('''SELECT b.*,s.number AS section_number FROM regulation_block b
                JOIN regulation_section s ON s.id=b.section_id WHERE b.id=%s''', (link['block_id'],)).fetchone()
            sources.append(serial({'kind': 'pdr_rule', 'locator': block['locator'], 'point_code': block['number'],
                'section_number': block['section_number'], 'body': block['body'], 'block_sha256': text_sha(block['body']),
                'source_url': revision['source_url'].split('#')[0] + '#' + block['source_anchor'],
                'priority': link['priority'], 'application_text': link['application_text']}))
        if external and pdr['status'] == 'no_direct_rule':
            sources.append({k: external.get(k) for k in ['source_title', 'source_url', 'source_section',
                'source_date', 'source_checked_at'] } | {'kind': external['explanation_type'],
                'source_local_path': external['evidence'].get('source_local_path'),
                'source_sha256': external['evidence'].get('source_sha256')})
        images = []
        for media in c.execute('''SELECT a.*,m.ordinal FROM question_media m
            JOIN media_asset a ON a.id=m.media_id WHERE m.question_id=%s ORDER BY m.ordinal,a.id''', (identity,)):
            path = local_file(media['local_path'])
            if not path.is_file() or file_sha(path) != media['sha256']:
                raise ValueError('Missing/changed illustration: ' + q['source_key'])
            images.append(serial(media) | {'package_path': f"images/{identity}-{media['ordinal']}-{media['sha256'][:16]}{path.suffix}"})
        risk = risk_by_id.get(identity)
        if risk and risk['source_key'] != q['source_key']:
            raise ValueError('Risk identifier disagrees with current bank')
        records.append({'question': serial(q), 'source_pages': c.execute(
            'SELECT source_pages FROM practice_question WHERE id=%s', (identity,)).fetchone()['source_pages'],
            'queue': queue, 'reason': pdr['rationale'] if queue == 'pdr_candidate' else external['review_notes'],
            'proposed_explanation': '\n\n'.join(x['application_text'] for x in state['links'] if x['application_text'])
                if queue == 'pdr_candidate' else external['explanation_text'],
            'sources': sources, 'images': images, 'risk': risk, 'state': state, 'state_sha256': text_sha(canonical(state))})
    counts = dict(Counter(r['queue'] for r in records))
    return {'format': 'pdr-expert-registry/1', 'created_at': datetime.now(timezone.utc).isoformat(),
            'revision': serial(revision), 'records': records,
            'summary': {'unresolved': len(records), 'queues': counts, 'risk_flags': len(risks),
                        'risk_flags_are_subset_not_extra_questions': True}}


def markdown(registry):
    esc = html.escape
    labels = {'pdr_candidate': 'Кандидат ПДР', 'external_candidate': 'Кандидат зовнішнього пояснення',
              'external_source_conflict': 'Конфлікт із джерелом', 'external_no_source': 'Джерела недостатньо'}
    lines = ['# Реєстр для експертної перевірки', '',
        f"Унікальних запитань: **{len(registry['records'])}**. Редакція ПДР: **{registry['revision']['edition_date']}**.",
        'Усі наведені пояснення є неопублікованими пропозиціями. Ключ — збережений у банку, не нове підтвердження експерта.',
        '19 ризикових позначок — підмножина реєстру, вони не додаються до загальної кількості.', '',
        'Для імпорту заповнюйте decisions.csv; Markdown придатний для читання й нотаток.', '',
        '## Покажчик', '']
    for row in registry['records']:
        q = row['question']
        lines.append(f"- [{q['source_key']}](#q-{q['id']}) — {labels[row['queue']]}" + (' · **РИЗИК**' if row['risk'] else ''))
    for row in registry['records']:
        q = row['question']
        lines += ['', f'<a id="q-{q["id"]}"></a>', f"## {q['source_key']} · {labels[row['queue']]}", '', esc(q['body']), '']
        lines += [f"{o['ordinal']}. {esc(o['body'])}" for o in q['options']]
        correct = ', '.join(str(o['ordinal']) for o in q['options'] if o['is_correct'])
        lines += ['', f'**Збережений ключ:** {correct}.', f"**Сторінки PDF:** {row['source_pages']}.", '']
        for image in row['images']:
            lines += [f"![Ілюстрація {image['ordinal']}]({image['package_path']})", '']
        if not row['images']:
            lines += ['Ілюстрацій у локальному записі немає.', '']
        lines += ['**Причина сумніву:** ' + esc(row['reason']), '', '**Пропозиція пояснення:**',
                  esc(row['proposed_explanation']) or 'Текст не підготовлено; не вигадувати пояснення.', '', '**Джерела та точний контекст:**', '']
        for source in row['sources']:
            if source['kind'] == 'pdr_rule':
                lines += [f"- ПДР {source.get('point_code') or source['locator']} · [Офіційний текст]({source['source_url']})", '', esc(source['body']), '']
            else:
                lines += [f"- {esc(source.get('source_title') or 'Джерело не знайдено')} · {esc(source.get('source_section') or 'Точне місце не визначено')}"]
                if source.get('source_url'):
                    lines += [f"  [Переглянути джерело]({source['source_url']})"]
        if row['risk']:
            lines += ['', '**Ризиковий випадок:** ' + esc(row['risk']['detail'])]
        lines += ['', '**Рішення експерта:** ____________________', '**ПІБ / кваліфікація / дата:** ____________________',
                  '**Обґрунтування та точні джерела:** ____________________', '']
    return '\n'.join(lines) + '\n'


def export_registry(c, output, risks):
    output = local_file(output)
    output.mkdir(parents=True, exist_ok=False)
    with c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        registry = build_registry(c, risks)
    write_json(output / 'registry.json', registry)
    (output / 'registry.sha256').write_text(file_sha(output / 'registry.json') + '\n', encoding='ascii')
    (output / 'register.md').write_text(markdown(registry), encoding='utf8')
    (output / 'images').mkdir()
    for row in registry['records']:
        for image in row['images']:
            dest = output / image['package_path']
            shutil.copyfile(local_file(image['local_path']), dest)
            if file_sha(dest) != image['sha256']:
                raise ValueError('Copied image differs')
    with (output / 'decisions.csv').open('x', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, FIELDS, delimiter=';')
        writer.writeheader()
        for row in registry['records']:
            writer.writerow(readonly_cells(row) | {k: '' for k in EDITABLE})
    risk_lines = ['# 19 ризикових випадків (підмножина загального реєстру)', '',
                  '| Запитання | Класифікація | Причина |', '| --- | --- | --- |']
    for row in registry['records']:
        if row['risk']:
            risk = row['risk']
            detail = risk['detail'].replace('|', '\\|').replace('\n', ' ')
            risk_lines.append(f"| [{risk['source_key']}](register.md#q-{risk['question_id']}) | {risk['classification']} | {detail} |")
    (output / 'risk-cases.md').write_text('\n'.join(risk_lines) + '\n', encoding='utf8')
    write_json(output / 'confirmation-template.json', {
        'format': 'pdr-expert-confirmation/1', 'confirmed': False,
        'registry_sha256': file_sha(output / 'registry.json'), 'decisions_sha256': '',
        'expert_name': '', 'qualification': '', 'scopes': [], 'confirmed_at': '',
        'confirmation_note': '', 'evidence_local_path': '', 'evidence_sha256': ''})
    return registry['summary']


def parse_decisions(text, registry):
    csv.field_size_limit(4 * 1024 * 1024)
    reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff')), delimiter=';')
    if reader.fieldnames != FIELDS:
        raise ValueError('Unexpected CSV columns/order; use exported decisions.csv')
    expected = {str(r['question']['id']): r for r in registry['records']}
    seen = set()
    result = []
    for row in reader:
        identity = row.get('question_id')
        if None in row or any(v is None for v in row.values()) or identity not in expected or identity in seen:
            raise ValueError('Incomplete, foreign or duplicate CSV row')
        seen.add(identity)
        original = expected[identity]
        if any(row[k] != v for k, v in readonly_cells(original).items()):
            raise ValueError('Read-only question/evidence cells were changed: ' + identity)
        action = row['expert_decision'].strip()
        if action not in ('', 'keep_pending', 'source_conflict', 'approve_pdr', 'approve_external'):
            raise ValueError('Unknown expert decision')
        if not action and any(row[k].strip() for k in EDITABLE):
            raise ValueError('Edited expert fields require a decision')
        if action:
            result.append((original, row))
    if seen != set(expected):
        raise ValueError('CSV must retain the complete registry; select rows using expert_decision')
    return result


def confirmed_time(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None or result > datetime.now(timezone.utc):
        raise ValueError('Expected an existing, timezone-aware review time')
    return result


def check_confirmation(confirmation, registry_sha, decisions_sha):
    if confirmation.get('format') != 'pdr-expert-confirmation/1' or confirmation.get('confirmed') is not True:
        raise ValueError('Actual expert confirmation is required')
    if confirmation.get('registry_sha256') != registry_sha or confirmation.get('decisions_sha256') != decisions_sha:
        raise ValueError('Confirmation does not cover these exact files')
    if len(confirmation.get('expert_name', '').strip()) < 5 or len(confirmation.get('qualification', '').strip()) < 5:
        raise ValueError('Named qualified expert required')
    if not confirmation.get('scopes') or not isinstance(confirmation['scopes'], list):
        raise ValueError('Expert qualification scopes required')
    if len(confirmation.get('confirmation_note', '').strip()) < 25:
        raise ValueError('Missing explicit expert attestation')
    confirmed_time(confirmation['confirmed_at'])
    evidence = local_file(confirmation['evidence_local_path'])
    if not evidence.is_file() or file_sha(evidence) != confirmation.get('evidence_sha256'):
        raise ValueError('Expert confirmation document absent/changed')


def import_decisions(c, registry, pairs, confirmation, registry_sha, decisions_sha, before_write=None):
    """Caller MUST wrap the entire operation in one transaction (dry-run rolls back)."""
    if not c.info.transaction_status:
        raise ValueError('Expert import requires an enclosing transaction')
    revision = c.execute('SELECT * FROM regulation_revision WHERE is_current FOR SHARE').fetchone()
    if (revision['id'], revision['source_sha256']) != (registry['revision']['id'], registry['revision']['source_sha256']):
        raise ValueError('Normative edition changed since export')
    if not pairs:
        return {'decisions': 0, 'published': 0, 'unchanged': 0}
    if len({original['question']['id'] for original, _ in pairs}) != len(pairs):
        raise ValueError('Duplicate expert decisions')
    check_confirmation(confirmation or {}, registry_sha, decisions_sha)
    proof = {'registry_sha256': registry_sha, 'decisions_sha256': decisions_sha,
             'expert_name': confirmation['expert_name'], 'qualification': confirmation['qualification'],
             'scopes': confirmation['scopes'], 'confirmed_at': confirmation['confirmed_at'],
             'confirmation_evidence_sha256': confirmation['evidence_sha256'],
             'identity_verification': 'operator-reviewed documentary attestation; not cryptographic identity verification'}
    current = {}
    for original, row in sorted(pairs, key=lambda p: p[0]['question']['id']):
        identity = original['question']['id']
        c.execute('SELECT pg_advisory_xact_lock(%s)', (identity,))
        c.execute('SELECT 1 FROM question_rule_review WHERE question_id=%s AND revision_id=%s FOR UPDATE', (identity, revision['id']))
        c.execute('SELECT 1 FROM question_explanation WHERE question_id=%s FOR UPDATE', (identity,))
        c.execute('SELECT 1 FROM regulation_question WHERE question_id=%s AND revision_id=%s FOR UPDATE', (identity, revision['id']))
        state = current_state(c, identity, revision['id'])
        q = question_snapshot(c, identity)
        if serial(q) != original['question'] or text_sha(canonical(original['state'])) != original['state_sha256']:
            raise ValueError('Question/options/key/media changed')
        for image in original['images']:
            if file_sha(local_file(image['local_path'])) != image['sha256']:
                raise ValueError('Illustration file changed since export')
        existing_proof = (state['pdr']['evidence'].get('secondary_review', {}).get('expert_import')
                          if original['queue'] == 'pdr_candidate' else (state['external'] or {}).get('evidence', {}).get('expert_import'))
        if existing_proof == proof:
            current[identity] = None
            continue
        if text_sha(canonical(state)) != original['state_sha256']:
            raise ValueError('Editorial decision changed since export; re-export instead of overwriting')
        if state['pdr']['status'] == 'verified' or state['external'] and state['external']['review_status'] == 'verified':
            raise ValueError('An existing verified explanation is immutable here')
        current[identity] = state
    if before_write:
        before_write({'proof': proof, 'before': current, 'decisions': [row for _, row in pairs]})
    counts = Counter(decisions=len(pairs), published=0, unchanged=0)
    for original, row in pairs:
        q = original['question']; identity = q['id']; state = current[identity]
        if state is None:
            counts['unchanged'] += 1
            continue
        if row['expert_name'].strip() != confirmation['expert_name'].strip() or len(row['expert_notes'].strip()) < 25:
            raise ValueError('Each decision requires matching expert name and substantive reasoning')
        if row['all_options_reviewed'] != 'yes':
            raise ValueError('Explicit review of the question and all options required')
        action = row['expert_decision'].strip()
        approving = action.startswith('approve_')
        if approving:
            if row['all_options_reviewed'] != 'yes' or row['key_matches'] != 'yes' or q['images'] and row['images_reviewed'] != 'yes':
                raise ValueError('Explicit review of all options/key/images required')
            risk_conflict = original['risk'] and original['risk']['classification'] == 'confirmed_local_source_mismatch'
            if (original['queue'] == 'external_source_conflict' or risk_conflict) and (row['conflict_resolved'] != 'yes' or len(row['expert_notes']) < 40):
                raise ValueError('A source conflict requires explicit documented resolution without editing the key')
        if original['queue'] == 'pdr_candidate':
            if action == 'approve_external':
                if row['approved_explanation_type'] and row['approved_explanation_type'] != external['explanation_type']:
                    raise ValueError('This import preserves the existing explanation classification')
                raise ValueError('External approval cannot silently reclassify a PDR candidate')
            links = []
            if action == 'approve_pdr':
                approved = json.loads(row['approved_rules_json'])
                if not isinstance(approved, list) or not approved or len(approved) > 30:
                    raise ValueError('Use 1–30 exact normative blocks')
                if any(not isinstance(x, dict) or set(x) != {'locator', 'block_sha256', 'application_text'}
                       or not all(isinstance(v, str) for v in x.values()) for x in approved):
                    raise ValueError('Use text locator, block_sha256 and application_text per approved rule')
                if len({x['locator'] for x in approved}) != len(approved):
                    raise ValueError('Unique exact normative blocks required')
                for item in approved:
                    if set(item) != {'locator', 'block_sha256', 'application_text'}:
                        raise ValueError('Use locator, block_sha256 and application_text per approved rule')
                    links.append({**item, 'status': 'verified'})
            else:
                for link in state['links']:
                    block = c.execute('SELECT locator FROM regulation_block WHERE id=%s', (link['block_id'],)).fetchone()
                    links.append({'locator': block['locator'], 'block_sha256': link['block_sha256'],
                                  'application_text': link['application_text'], 'status': 'candidate'})
            record = {**q, 'status': 'verified' if approving else 'candidate', 'links': links,
                'rationale': row['expert_notes'], 'reviewer': 'expert:' + confirmation['expert_name'],
                'content_reviewed': True, 'images_reviewed': row['images_reviewed'] == 'yes',
                'secondary_review': {'edition_date': str(revision['edition_date']), 'question_and_all_options_read': True,
                    'expert_import': proof, 'decision': action, 'notes': row['expert_notes']}}
            publish_rules(c, {'revision_id': revision['id'], 'revision_sha256': revision['source_sha256'], 'records': [record]}, True)
        else:
            if action == 'approve_pdr':
                raise ValueError('External review cannot silently change no_direct_rule classification')
            external = dict(state['external'])
            external.update(review_notes=row['expert_notes'], reviewed_by='expert:' + confirmation['expert_name'],
                            reviewed_at=confirmation['confirmed_at'], evidence={**external['evidence'], 'expert_import': proof})
            if action == 'approve_external':
                for key in ['explanation_type', 'source_title', 'source_url', 'source_section', 'source_date', 'source_checked_at']:
                    if row.get('approved_' + key):
                        external[key] = row['approved_' + key]
                external['explanation_text'] = row['approved_explanation']
                external['source_url'] = safe_source_url(external.get('source_url'))
                if not external.get('source_checked_at'):
                    raise ValueError('Source check date required')
                confirmed_time(str(external['source_checked_at']))
                path = local_file(row['approved_source_local_path'])
                if not path.is_file() or file_sha(path) != row['approved_source_sha256']:
                    raise ValueError('Approved source snapshot missing/changed')
                if external['explanation_type'] == 'medical' and 'medical' not in confirmation['scopes']:
                    raise ValueError('Medical expert qualification required')
                external.update(review_status='verified', expert_reviewed_by=confirmation['expert_name'])
                external['evidence'].update(method='content_review', question_and_all_options_read=True,
                    images_reviewed=row['images_reviewed'] == 'yes', key_matches=True,
                    source_local_path=str(path.relative_to(ROOT)), source_sha256=file_sha(path),
                    support_location=external['source_section'], support_rationale=row['support_rationale'])
            elif action == 'source_conflict':
                external['review_status'] = 'source_conflict'
                external['evidence']['key_matches'] = False
            external['evidence']['explanation_sha256'] = text_sha(external['explanation_text'])
            external['evidence']['public_sha256'] = external_publication_sha(external)
            # Archive is written above; replace only an unchanged unpublished row.
            c.execute("DELETE FROM question_explanation WHERE question_id=%s AND review_status<>'verified'", (identity,))
            publish_external(c, {'format': 'pdr-external-explanations/1', 'records': [external]}, True)
        counts['published' if approving else 'pending_reviewed'] += 1
    return dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    export = sub.add_parser('export'); export.add_argument('--output', required=True); export.add_argument('--risks', required=True)
    for name in ['validate', 'import']:
        cmd = sub.add_parser(name)
        cmd.add_argument('--registry', required=True); cmd.add_argument('--decisions', required=True)
        cmd.add_argument('--confirmation'); cmd.add_argument('--journal')
        if name == 'import':
            cmd.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    with ProjectPostgres().connect() as c:
        if args.command == 'export':
            result = export_registry(c, args.output, json.loads(local_file(args.risks).read_text(encoding='utf8')))
        else:
            registry_path, decisions_path = local_file(args.registry), local_file(args.decisions)
            registry = json.loads(registry_path.read_text(encoding='utf8'))
            if registry.get('format') != 'pdr-expert-registry/1':
                raise ValueError('Unexpected registry format')
            registry_sha, decisions_sha = file_sha(registry_path), file_sha(decisions_path)
            if registry_path.with_suffix('.sha256').read_text(encoding='ascii').strip() != registry_sha:
                raise ValueError('Registry file changed')
            pairs = parse_decisions(decisions_path.read_text(encoding='utf-8-sig'), registry)
            confirmation = json.loads(local_file(args.confirmation).read_text(encoding='utf8')) if args.confirmation else None
            apply = args.command == 'import' and args.apply
            if apply and (not confirmation or not args.journal):
                raise ValueError('Applying requires expert confirmation and a NEW private journal path')
            journal = local_file(args.journal) if args.journal else None
            if journal and journal.exists():
                raise ValueError('Journal already exists; never overwrite an earlier import record')
            def archive(value):
                if apply:
                    journal.parent.mkdir(parents=True, exist_ok=True)
                    write_json(journal, {'state': 'prepared_before_transaction_commit', **value})
            c.execute('SET default_transaction_read_only=off')
            with c.transaction(force_rollback=not apply):
                result = import_decisions(c, registry, pairs, confirmation, registry_sha, decisions_sha, archive)
            if apply:
                write_json(journal.with_suffix('.result.json'), {'applied': True, 'result': result, 'decisions_sha256': decisions_sha})
            result = {'applied': apply, **result}
        print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
