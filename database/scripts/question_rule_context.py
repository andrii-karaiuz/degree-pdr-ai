"""Repair incomplete normative quotations without changing editorial decisions.

Only add the exact enclosing headings to an already verified quotation. This
does not infer a new question-to-rule match, edit a question, or promote a status.
The explicit plan records the complete before-state and must match under lock.
"""
import argparse
import copy
import json
import re
import sys

from psycopg.types.json import Jsonb

from question_rule_backup import ROOT, canonical, digest, local_path
from local_postgres import ProjectPostgres
sys.path.insert(0, str(ROOT))
from backend.app.explanations import text_sha


def enclosing_headings(block, blocks):
    """Return structural context, never a lexical or semantic search result."""
    by_locator = {b['locator']: b for b in blocks}
    # Chapter 28 has a binding scope footnote: its mountain-road requirements
    # concern sections marked by signs 1.6/1.7. Preserve it in every quotation,
    # including complete clauses that do not otherwise need a parent heading.
    scope = ([by_locator['n787']] if block['section_number'] == 28
             and block['locator'] != 'n787' and 'n787' in by_locator else [])
    specific = {
        # "This rule" and "continue moving" need their exact antecedents.
        'n620': ('n619',), 'n623': ('n622',), 'n625': ('n624',),
        'n642': ('n641',),
        # The exact definition attached to the overtaking exception also
        # covers a vehicle train and a coupled towing/towed pair.
        'n2069': ('n2070',), 'n2072': ('n2070',),
        'n393': ('n391', 'n392'), 'n394': ('n391', 'n392'),
        'n396': ('n391', 'n395'), 'n397': ('n391', 'n395'),
        'n398': ('n391', 'n395'), 'n400': ('n391', 'n399'),
        **{f'n{n}': ('n2093',) for n in range(2094, 2099)},
        **{f'n{n}': ('n2108',) for n in range(2109, 2113)},
    }
    if block['locator'] in specific:
        return scope + [by_locator[x] for x in specific[block['locator']]]
    # Definitions and complete paragraphs do not need a generic section intro.
    if not re.match(r'^[а-яіїєґ]\)', block['body']) or block['section_number'] >= 33:
        return scope
    prior = [b for b in blocks if b['section_id'] == block['section_id']
             and b['position'] < block['position'] and b['kind'] == 'clause']
    if not prior:
        return scope
    parent = max(prior, key=lambda b: b['position'])
    if not parent['body'].rstrip().endswith(':'):
        return scope
    result = scope + [parent]
    # Technical subheadings name the component; 31.4 supplies the prohibition.
    if (parent.get('number') or '').startswith('31.4.'):
        result.insert(0, next(b for b in prior if b['number'] == '31.4'))
    return result


def plan(c):
    revision = c.execute('SELECT * FROM regulation_revision WHERE is_current').fetchone()
    blocks = c.execute('''SELECT b.*,s.number section_number FROM regulation_block b
        JOIN regulation_section s ON s.id=b.section_id WHERE b.revision_id=%s''',
        (revision['id'],)).fetchall()
    by_id = {b['id']: b for b in blocks}
    edits = []
    for review in c.execute("SELECT * FROM question_rule_review WHERE revision_id=%s AND status='verified' ORDER BY question_id", (revision['id'],)).fetchall():
        links = c.execute('''SELECT * FROM regulation_question WHERE question_id=%s
            AND revision_id=%s ORDER BY priority,block_id''',
            (review['question_id'], revision['id'])).fetchall()
        if not links or any(x['review_status'] != 'verified' for x in links):
            raise ValueError('Incomplete verified decision')
        existing = {x['block_id'] for x in links}
        added = set()
        ordered = []
        for link in links:
            for parent in enclosing_headings(by_id[link['block_id']], blocks):
                if parent['id'] not in existing | added:
                    ordered.append(parent['id'])
                    added.add(parent['id'])
            ordered.append(link['block_id'])
        if added:
            edits.append({'question_id': review['question_id'], 'before_review': review,
                          'before_links': links, 'ordered_block_ids': ordered,
                          'added_locators': [by_id[i]['locator'] for i in ordered if i in added]})
    return {'format': 'pdr-rule-context/1', 'revision_id': revision['id'],
            'revision_sha256': revision['source_sha256'],
            'reason': 'Audit: subordinate quotation lacks its enclosing normative heading; add exact source context, preserve the reviewed match and answer.',
            'edits': edits}


def apply(c, bundle):
    if bundle.get('format') != 'pdr-rule-context/1' or not bundle.get('reason'):
        raise ValueError('Unknown correction plan')
    revision = c.execute('SELECT * FROM regulation_revision WHERE id=%s AND is_current',
                         (bundle['revision_id'],)).fetchone()
    if not revision or revision['source_sha256'] != bundle['revision_sha256']:
        raise ValueError('Normative revision changed')
    blocks = c.execute('''SELECT b.*,s.number section_number FROM regulation_block b
        JOIN regulation_section s ON s.id=b.section_id WHERE b.revision_id=%s''',
        (revision['id'],)).fetchall()
    by_id = {b['id']: b for b in blocks}
    plan_sha = text_sha(canonical(bundle))
    counts = {'corrected': 0, 'added_context_links': 0, 'unchanged': 0}
    for edit in bundle['edits']:
        qid = edit['question_id']
        review = c.execute('''SELECT * FROM question_rule_review WHERE question_id=%s
            AND revision_id=%s FOR UPDATE''', (qid, revision['id'])).fetchone()
        if review and any(x.get('plan_sha256') == plan_sha for x in review['evidence'].get('context_corrections', [])):
            counts['unchanged'] += 1
            continue
        links = c.execute('''SELECT * FROM regulation_question WHERE question_id=%s
            AND revision_id=%s ORDER BY priority,block_id FOR UPDATE''', (qid, revision['id'])).fetchall()
        if digest([review]) != digest([edit['before_review']]) or digest(links) != digest(edit['before_links']):
            raise ValueError('Correspondence changed since the reviewed correction plan')
        old_by_block = {x['block_id']: x for x in links}
        ordered = edit['ordered_block_ids']
        if len(ordered) != len(set(ordered)) or not set(old_by_block) < set(ordered):
            raise ValueError('Correction must preserve every original target and add context')
        allowed = {p['id'] for identity in old_by_block
                   for p in enclosing_headings(by_id[identity], blocks)}
        if not (set(ordered) - set(old_by_block)) <= allowed:
            raise ValueError('A context repair cannot introduce an unrelated normative link')
        new_blocks = [c.execute('SELECT * FROM regulation_block WHERE id=%s AND revision_id=%s',
                      (identity, revision['id'])).fetchone() for identity in ordered]
        if any(b is None or b['body'].startswith('{') for b in new_blocks):
            raise ValueError('Missing normative context')
        actual_added = [b['locator'] for b in new_blocks if b['id'] not in old_by_block]
        if actual_added != edit['added_locators']:
            raise ValueError('Context manifest mismatch')
        evidence = copy.deepcopy(review['evidence'])
        evidence.setdefault('context_corrections', []).append({
            'plan_sha256': plan_sha, 'reason': bundle['reason'],
            'added_locators': actual_added, 'before_manifest_sha256': text_sha(canonical(evidence.get('links'))),
            'reviewer': 'codex-content-audit-batch-003'})
        evidence['links'] = [{'locator': b['locator'], 'sha256': text_sha(b['body']),
            'priority': i, 'application_sha256': text_sha(old_by_block.get(b['id'], {}).get('application_text', ''))}
            for i, b in enumerate(new_blocks, 1)]
        for priority, b in enumerate(new_blocks, 1):
            if b['id'] in old_by_block:
                c.execute('''UPDATE regulation_question SET priority=%s,evidence=%s
                    WHERE question_id=%s AND revision_id=%s AND block_id=%s''',
                    (priority, Jsonb(evidence), qid, revision['id'], b['id']))
            else:
                c.execute('''INSERT INTO regulation_question(question_id,block_id,revision_id,
                    priority,review_status,evidence,application_text,question_sha256,block_sha256,source_url,reviewed_at)
                    VALUES(%s,%s,%s,%s,'verified',%s,'',%s,%s,%s,clock_timestamp())''',
                    (qid, b['id'], revision['id'], priority, Jsonb(evidence), review['question_sha256'],
                     text_sha(b['body']), revision['source_url'].split('#')[0] + '#' + b['source_anchor']))
                counts['added_context_links'] += 1
        c.execute('UPDATE question_rule_review SET evidence=%s WHERE question_id=%s AND revision_id=%s',
                  (Jsonb(evidence), qid, revision['id']))
        counts['corrected'] += 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    path = local_path(args.plan)
    with ProjectPostgres().connect() as c:
        if not path.exists():
            bundle = plan(c)
            with path.open('x', encoding='utf8') as f:
                json.dump(bundle, f, ensure_ascii=False, indent=2, default=str)
        bundle = json.loads(path.read_text(encoding='utf8'))
        c.execute('SET default_transaction_read_only=off')
        with c.transaction(force_rollback=not args.apply):
            counts = apply(c, bundle)
        print(json.dumps({'applied': args.apply, **counts}))


if __name__ == '__main__':
    main()
