"""Read-only reference/hash/edition audit; does not certify semantic correctness."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

from question_rule_backup import ROOT, local_path
from local_postgres import ProjectPostgres
from import_theory import parse_rules

sys.path.insert(0, str(ROOT))
from backend.app.explanations import question_snapshot, text_sha
from question_rule_context import enclosing_headings


def audit(c, source_file):
    raw = Path(source_file).read_bytes()
    source = parse_rules(raw)
    revision = c.execute('SELECT * FROM regulation_revision WHERE is_current').fetchone()
    if (source['source_sha256'] != revision['source_sha256']
            or source['edition_date'] != str(revision['edition_date'])
            or source['source_url'] != revision['source_url']):
        raise ValueError('Local official document does not match the selected normative edition')
    originals = {b['locator']: b for s in source['sections'] for b in s['blocks']}
    blocks = c.execute('''SELECT b.*,s.number section_number FROM regulation_block b
        JOIN regulation_section s ON s.id=b.section_id WHERE b.revision_id=%s''',
        (revision['id'],)).fetchall()
    by_id = {b['id']: b for b in blocks}
    issues = []
    if len(originals) != len(blocks):
        issues.append({'kind': 'normative_block_count_mismatch'})
    for b in blocks:
        original = originals.get(b['locator'])
        if not original or any(original[k] != b[k] for k in ('body','source_anchor','number','cells','kind')):
            issues.append({'kind': 'normative_source_mismatch', 'locator': b['locator']})
    reviews = c.execute('SELECT * FROM question_rule_review WHERE revision_id=%s ORDER BY question_id',
                        (revision['id'],)).fetchall()
    statuses = {}
    total_links = 0
    for review in reviews:
        q = question_snapshot(c, review['question_id'])
        key = q['source_key']
        statuses[review['status']] = statuses.get(review['status'], 0) + 1
        def issue(kind, **extra):
            issues.append({'source_key': key, 'kind': kind, **extra})
        if review['question_sha256'] != q['sha256']:
            issue('question_snapshot_changed')
        links = c.execute('''SELECT * FROM regulation_question WHERE question_id=%s
            AND revision_id=%s ORDER BY priority,block_id''', (q['id'], revision['id'])).fetchall()
        total_links += len(links)
        if [l['priority'] for l in links] != list(range(1, len(links)+1)):
            issue('priority_gap_or_duplicate')
        if len({l['block_id'] for l in links}) != len(links):
            issue('duplicate_target')
        if review['status'] == 'no_direct_rule' and links:
            issue('no_direct_rule_has_normative_target')
        if review['status'] == 'verified' and not links:
            issue('verified_has_no_targets')
        manifest = []
        for link in links:
            b = by_id.get(link['block_id'])
            if not b:
                issue('target_missing_or_wrong_revision')
                continue
            manifest.append({'locator': b['locator'], 'sha256': link['block_sha256'],
                'priority': link['priority'], 'application_sha256': text_sha(link['application_text'])})
            if text_sha(b['body']) != link['block_sha256'] or link['question_sha256'] != q['sha256']:
                issue('stale_target_hash', locator=b['locator'])
            address = link['source_url'] or ''
            parsed = urlsplit(address)
            if address.split('#')[0] != revision['source_url'] or parsed.fragment and parsed.fragment != b['source_anchor']:
                issue('source_url_or_anchor_mismatch', locator=b['locator'])
            if not b['source_anchor'] or originals[b['locator']]['source_anchor'] != b['source_anchor']:
                issue('missing_official_anchor', locator=b['locator'])
            if review['status'] == 'verified':
                if link['review_status'] != 'verified' or link['reviewed_at'] is None:
                    issue('partially_verified')
                target_ids = {l['block_id'] for l in links}
                for parent in enclosing_headings(b, blocks):
                    if parent['id'] not in target_ids:
                        issue('missing_enclosing_heading', locator=b['locator'], missing=parent['locator'])
            elif link['review_status'] == 'verified':
                issue('unpublished_decision_has_verified_link')
        if manifest != review['evidence'].get('links', []):
            issue('manifest_mismatch')
        if q['images'] and review['status'] == 'verified' and not review['evidence'].get('images_reviewed'):
            issue('missing_visual_evidence')
    return {'passed': not issues, 'scope': 'Structural/source integrity only; not independent semantic approval',
            'edition': str(revision['edition_date']), 'revision_sha256': revision['source_sha256'],
            'latest_edition_claimed': False, 'live_website_checked': False,
            'source_html_sha256': hashlib.sha256(raw).hexdigest(),
            'normative_blocks_checked': len(blocks), 'reviewed_questions': len(reviews),
            'links_checked': total_links, 'statuses': statuses, 'issues': issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    with ProjectPostgres().connect() as c:
        with c.transaction():
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            result = audit(c, args.source)
    with local_path(args.output).open('x', encoding='utf8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result['passed'] else 1)


if __name__ == '__main__':
    main()
