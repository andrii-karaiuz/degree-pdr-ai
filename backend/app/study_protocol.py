"""Versioned, frozen category B pilot protocol."""
from itertools import permutations

VERSION = 'pilot-18-v1'
FULL_VERSION = 'pilot-18-v2'
FULL_CONSENT_VERSION = 'pilot-18-combined-v2-uk'
FIXED_VERSION = 'pilot-18-v3'
FIXED_CONSENT_VERSION = 'pilot-18-combined-v3-uk'
WEB_VERSIONS = (FULL_VERSION,FIXED_VERSION)


def research_scope(kind, *, run=None, lesson=None):
    """SQL predicate for trusted column references, never for client input."""
    if kind not in (False, True, *WEB_VERSIONS):
        raise ValueError('Unknown research scope')
    version = kind if kind in WEB_VERSIONS else VERSION
    if run is not None:
        table, match = 'study_pilot_run', f's.run_id={run}'
    else:
        table, match = 'study_pilot_lesson_link', f's.lesson_id={lesson}'
    if not kind:
        return f'NOT EXISTS (SELECT 1 FROM {table} s WHERE {match})'
    phase = " AND s.phase<>'followup'" if run else ''
    return f"EXISTS (SELECT 1 FROM {table} s WHERE {match} AND s.protocol_version='{version}'{phase})"


TOPICS = {
    '2': (67, 2, (100, 103, 105, 109, 112, 115, 119, 124, 130, 134),
          (101, 104, 106, 110, 113, 116, 120, 125, 131, 135)),
    '8.2': (74, 8, (309, 310, 312, 314), (311, 313, 315)),
    '33.2': (278, 33, (1262, 1264, 1360, 1362, 1364, 1366, 1369, 1372, 1375, 1378),
             (1263, 1275, 1361, 1363, 1365, 1367, 1370, 1373, 1376, 1379)),
}
GROUPS = ((1, 3, 9), (4, 5, 11), (6, 7, 12), (8, 10, 16), (13, 15, 17), (2, 14, 18))
MINORS = {9, 12}


def assignments():
    for index, (group, algorithms) in enumerate(zip(GROUPS, permutations('ABC'))):
        mapping = dict(zip(TOPICS, algorithms))
        sequence = tuple(TOPICS) if index%2==0 else tuple(reversed(TOPICS))
        for slot, number in enumerate(group):
            yield number, [(topic, mapping[topic]) for topic in sequence[slot:]+sequence[:slot]]


def verified_protocol(conn, edition):
    from .review_evidence import verified_links

    output = []
    for code, (topic, section, baseline, followup) in TOPICS.items():
        row = conn.execute('''SELECT t.title FROM topic t JOIN bank_release b ON b.id=t.release_id
            WHERE t.id=%s AND t.code=%s AND b.edition=%s''',(topic,code,edition)).fetchone()
        ids = set(baseline + followup)
        available = conn.execute('''SELECT q.id,q.topic_id FROM active_question q JOIN bank_release b ON b.id=q.release_id
            WHERE q.id=ANY(%s) AND b.edition=%s AND question_matches_categories(q.id,ARRAY['B']::text[])''',
            (list(ids),edition)).fetchall()
        if not row or {q['id'] for q in available} != ids or (code!='33.2' and any(q['topic_id']!=topic for q in available)):
            raise ValueError(f'Bank no longer matches the frozen pilot topic {code}')
        links = verified_links(conn,questions=list(ids))
        if code=='33.2':
            blocks = conn.execute('''SELECT b.id FROM regulation_block b JOIN regulation_revision r ON r.id=b.revision_id
                WHERE r.is_current AND b.group_code='33.2' AND b.kind='clause' ''').fetchall()
            group = {b['id'] for b in blocks}
            links = [link for link in links if link['block_id'] in group]
        if ids != {link['question_id'] for link in links}:
            raise ValueError(f'Unverified pilot material for topic {code}')
        output.append((code,topic,section,row['title'],list(baseline),list(followup)))
    return output
