"""Current question-to-rule decisions shared by learning and editorial tools."""
from collections import defaultdict

from .explanations import question_snapshots, text_sha


def link_evidence(conn, questions, snapshots=None):
    if not questions:
        return {}, {}, {}
    snapshots = question_snapshots(conn, questions) if snapshots is None else snapshots
    ids = list(snapshots)
    reviews = {row['question_id']: row for row in conn.execute("""
        SELECT p.* FROM question_rule_review p JOIN regulation_revision r ON r.id=p.revision_id AND r.is_current
        WHERE p.question_id=ANY(%s)
    """, (ids,))}
    editorial, decisions = defaultdict(list), defaultdict(list)
    for row in conn.execute("""
        SELECT m.question_id,m.block_id,m.question_sha256,m.block_sha256,m.priority,
            m.review_status,m.application_text,m.reviewed_at,m.source_url,
            b.body,b.locator,b.kind AS block_kind,b.position,s.number AS section_number
        FROM regulation_question m JOIN regulation_block b ON b.id=m.block_id
        JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current
        JOIN regulation_section s ON s.id=b.section_id
        WHERE m.question_id=ANY(%s) AND (m.revision_id=r.id OR m.review_status<>'verified')
        ORDER BY m.question_id,m.priority,b.position,b.id
    """, (ids,)):
        editorial[row['question_id']].append(row)
    for row in conn.execute("""
        SELECT l.*,b.body,b.locator,b.kind AS block_kind,b.position,s.number AS section_number,
            r.id AS revision_id,r.source_url
        FROM review_pilot_link l JOIN regulation_block b ON b.id=l.block_id
        JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current
        JOIN regulation_section s ON s.id=b.section_id WHERE l.question_id=ANY(%s)
        ORDER BY l.question_id,b.position,b.id
    """, (ids,)):
        decisions[row['question_id']].append(row)
    return reviews, editorial, decisions


def editorial_proof(snapshot, review, edges):
    """Validate the complete evidence bundle before using any of its links."""
    if (not review or review['status'] != 'verified' or not review['reviewed_at']
            or review['question_sha256'] != snapshot['sha256']
            or review['evidence'].get('method') != 'content_review'
            or (snapshot['images'] and review['evidence'].get('images_reviewed') is not True)):
        return []
    rows = [row for row in edges if row['review_status'] == 'verified'
            and row['question_sha256'] == snapshot['sha256'] and row['reviewed_at']]
    proof = [{'locator': row['locator'], 'sha256': row['block_sha256'], 'priority': row['priority'],
              'application_sha256': text_sha(row['application_text'])} for row in rows]
    if proof != review['evidence'].get('links') or any(
            text_sha(row['body']) != row['block_sha256'] for row in rows):
        return []
    return rows


def current_decisions(snapshot, decisions):
    return {row['block_id']: row for row in decisions if row['question_sha256'] == snapshot['sha256']
            and row['block_sha256'] == text_sha(row['body'])}


def learning_evidence(snapshot, review, edges, decisions):
    editorial = {row['block_id']: row for row in editorial_proof(snapshot, review, edges)}
    overrides = current_decisions(snapshot, decisions)
    # Seeded pilot entries used the original editorial proofs. Editor decisions
    # have a real reviewer and must match both current source fingerprints.
    accepted = [{**row, 'origin': 'editorial', 'priority': 1 + row['priority'],
                 'rationale': row['application_text'] or review['rationale']}
                for key, row in editorial.items() if key not in overrides]
    accepted.extend({**row, 'origin': 'administrator' if row['reviewed_by'] else 'pilot_seed',
                     'priority': 0 if row['kind'] == 'primary' else 1 if not row['reviewed_by'] else 1000000}
                    for key, row in overrides.items() if row['status'] == 'verified'
                    and (row['reviewed_by'] or key in editorial))
    return sorted(accepted, key=lambda row: (row['priority'], row['position'], row['block_id']))


def verified_links(conn, *, questions=(), blocks=()):
    question_ids, block_ids = set(questions), set(blocks)
    if block_ids:
        linked = conn.execute("""
            SELECT question_id FROM regulation_question WHERE block_id=ANY(%s) AND review_status='verified'
            UNION SELECT question_id FROM review_pilot_link WHERE block_id=ANY(%s) AND status='verified'
        """, (list(block_ids), list(block_ids)))
    else:
        linked = ()
    snapshots = question_snapshots(conn, question_ids | {row['question_id'] for row in linked})
    reviews, editorial, decisions = link_evidence(conn, snapshots, snapshots)
    return [row for identity, snapshot in sorted(snapshots.items())
            for row in learning_evidence(snapshot, reviews.get(identity), editorial.get(identity, ()), decisions.get(identity, ()))
            if identity in question_ids or row['block_id'] in block_ids]
