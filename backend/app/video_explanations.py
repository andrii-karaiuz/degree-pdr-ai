"""Exact reviewed question/segment links; a shared point alone never selects one."""
import hashlib
import json

# The established 13-lecture course: lessons 1–11, vehicle construction, medicine.
EDUCATIONAL_YOUTUBE_IDS=frozenset(['C2BBKodAOFw', 'nzcp6-asEsE', '1HfA9xoKsVE', 'aa6Pmj6Lnss', '4n0C-D6cSfQ', 'B5EIYGHOIHw', 'AuScGp-de0A', 'iWli9Iwd9SQ', 'YULfWHqTo_U', 'i4uReojV6OM', 'rNwoH7R0m2I', 'jiN_gq0SJmY', 'S6PG8fLn7lM'])


def segment_sha(row):
    proof = {name: row.get(name) for name in
             ('video_id', 'youtube_id', 'start_seconds', 'end_seconds', 'title', 'summary')}
    proof['source_sha256'] = row.get('evidence', {}).get('source_sha256')
    return hashlib.sha256(json.dumps(proof, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def hints_allowed(pool, request, store=None):
    """Read an existing cookie only; a public GET must not create a profile."""
    if getattr(store,'accounts_enabled',False) is True:
        from .identity import resolve_profile
        profile,_=resolve_profile(request,store,False)
        if not profile:return True
        with pool.connection() as conn:
            return conn.execute("SELECT 1 FROM exam_attempt WHERE profile_id=%s AND status='active'",(profile['id'],)).fetchone() is None
    token = request.cookies.get('pdr_anonymous')
    if not token:
        return True
    with pool.connection() as c:
        active = c.execute('''SELECT 1 FROM exam_attempt e JOIN anonymous_profile p
            ON p.id=e.profile_id WHERE p.token_sha256=%s AND e.status='active' LIMIT 1''',
            (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
    return active is None


def public_segment(row):
    return {'kind':'lecture', **{key: row[key] for key in ('id', 'video_id', 'youtube_id', 'lecture_title',
                                                       'start_seconds', 'end_seconds', 'title', 'summary')}}


def selected_videos(c, question, rules):
    """Called only AFTER ExplanationStore.authorize and confirmed text proofs."""
    rows = c.execute('''SELECT s.*,v.youtube_id,v.title AS lecture_title,
        q.question_sha256,q.segment_sha256,q.evidence AS question_evidence
        FROM question_video q JOIN video_segment s ON s.id=q.segment_id
        JOIN video_lecture v ON v.id=s.video_id
        WHERE q.question_id=%s AND q.review_status='verified'
          AND q.reviewed_at IS NOT NULL AND s.review_status='verified'
        ORDER BY s.start_seconds,s.id''', (question['id'],)).fetchall()
    available = {r['block_id']: hashlib.sha256(r['body'].encode()).hexdigest() for r in rules}
    result = []
    for row in rows:
        evidence = row['question_evidence']
        required = ('video_boundaries_checked', 'question_and_all_options_read', 'question_images_checked')
        if row['youtube_id'] not in EDUCATIONAL_YOUTUBE_IDS:
            continue
        if evidence.get('method') != 'manual' or any(evidence.get(key) is not True for key in required):
            continue
        source_sha = row['evidence'].get('source_sha256', '')
        if not isinstance(source_sha,str) or len(source_sha) != 64 or any(ch not in '0123456789abcdef' for ch in source_sha):
            continue
        if row['question_sha256'] != question['sha256'] or row['segment_sha256'] != segment_sha(row):
            continue
        links = evidence.get('rule_links', [])
        if not isinstance(links,list) or not links or any(not isinstance(link,dict)
                or available.get(link.get('block_id')) != link.get('sha256') for link in links):
            continue
        linked = {r['block_id'] for r in c.execute(
            'SELECT block_id FROM regulation_video_segment WHERE segment_id=%s', (row['id'],)).fetchall()}
        if not {link['block_id'] for link in links}.issubset(linked):
            continue
        if row['end_seconds'] is None or row['end_seconds'] <= row['start_seconds']:
            continue
        result.append(public_segment(row))
    return result



def block_videos(c, section_id):
    rows = c.execute('''SELECT s.*,v.youtube_id,v.title AS lecture_title,m.block_id
        FROM regulation_video_segment m JOIN video_segment s ON s.id=m.segment_id
        JOIN video_lecture v ON v.id=s.video_id JOIN regulation_block b ON b.id=m.block_id
        WHERE b.section_id=%s AND s.review_status='verified'
        ORDER BY s.start_seconds,s.id''', (section_id,)).fetchall()
    grouped = {}
    for row in rows:
        if row['youtube_id'] in EDUCATIONAL_YOUTUBE_IDS:
            grouped.setdefault(row['block_id'], []).append(public_segment(row))
    return grouped
