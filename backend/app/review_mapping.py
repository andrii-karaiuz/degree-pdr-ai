"""Whole-bank quality queue for the existing administrative mapping editor."""
from collections import defaultdict

from .explanations import ExplanationStore, question_snapshots, text_sha
from .review_evidence import current_decisions, editorial_proof, learning_evidence, link_evidence
from .theory_illustrations import public_illustrations
from .video_explanations import selected_videos

RULES_SQL = """
    SELECT b.id AS block_id,b.locator,b.number,b.body,b.kind AS block_kind,
        s.number AS section_number,s.title AS section_title,
        CASE WHEN s.number=33 THEN b.number END AS sign,
        coalesce(p.title, b.number, btrim(split_part(b.body,' - ',1))) AS title,
        r.edition_date,r.source_url, b.source_anchor
    FROM regulation_block b JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current
    JOIN regulation_section s ON s.id=b.section_id
    LEFT JOIN review_pilot_block p ON p.block_id=b.id
    WHERE b.kind NOT IN ('group','editorial')
"""


def bank_questions(conn, query=''):
    return conn.execute("""
        SELECT q.id,q.source_key,q.body,q.release_id,t.code AS topic_code,t.title AS topic,
            coalesce(st.title,t.title) AS study_topic,st.code AS study_topic_code,
            split_part(t.code,'.',1)::int AS exam_section,
            s.number AS section_number,s.title AS section_title,
            e.id IS NOT NULL AS external_admission
        FROM practice_question q JOIN topic t ON t.id=q.topic_id
        LEFT JOIN question_study_topic a ON a.question_id=q.id
        LEFT JOIN topic st ON st.id=a.topic_id
        LEFT JOIN regulation_revision r ON r.is_current
        LEFT JOIN regulation_section s ON s.revision_id=r.id AND s.number=split_part(t.code,'.',1)::int
        LEFT JOIN external_practice_admission e ON e.id=q.id
        WHERE %s='' OR CASE
            WHEN %s ~ '^[0-9]+$' THEN q.id::text=%s
            WHEN position(':' in %s)>0 THEN q.source_key=%s
            ELSE position(lower(%s) in lower(concat_ws(' ',q.body,t.title,st.title)))>0 END
        ORDER BY q.id
    """, (query,)*6).fetchall()


def candidate_rows(conn, snapshots):
    result = defaultdict(list)
    for row in conn.execute("""
        SELECT p.*,b.locator,s.number AS section_number
        FROM review_mapping_candidate p JOIN regulation_revision r ON r.id=p.revision_id AND r.is_current
        JOIN regulation_block b ON b.id=p.block_id JOIN regulation_section s ON s.id=b.section_id
        WHERE p.question_id=ANY(%s) AND p.block_sha256=encode(sha256(convert_to(b.body,'UTF8')),'hex')
        ORDER BY p.question_id,p.rank
    """, (list(snapshots),)):
        if snapshots[row['question_id']]['sha256'] == row['question_sha256']:
            result[row['question_id']].append(row)
    return result


def question_mapping(snapshot, review, edges, decisions, candidates):
    proof = editorial_proof(snapshot, review, edges)
    accepted = learning_evidence(snapshot, review, edges, decisions)
    accepted_ids = {row['block_id'] for row in accepted}
    overrides = current_decisions(snapshot, decisions)
    known = {row['block_id']: row for row in edges}
    automatic = {row['block_id']: row for row in candidates}
    items = []
    for index, row in enumerate(accepted):
        items.append({'block_id':row['block_id'], 'status':'verified', 'origin':row['origin'],
                      'kind':'primary' if index==0 else 'additional', 'rationale':row['rationale'],
                      'reviewed_at':row.get('reviewed_at') or row.get('updated_at'),
                      'source_url':row.get('source_url')})
    for block in dict.fromkeys([*overrides, *known, *automatic]):
        if block in accepted_ids:
            continue
        decision, edge, draft = overrides.get(block), known.get(block), automatic.get(block)
        if decision:
            status = 'excluded' if decision['status']=='excluded' else 'needs_review'
            origin, reason = 'administrator', decision['rationale']
        elif edge:
            status = 'editorial_reviewed' if edge['review_status']=='verified' else 'needs_review'
            origin, reason = 'editorial', edge['application_text'] or (review or {}).get('rationale', '')
        else:
            status, origin, reason = 'automatic', draft['method'], ''
        items.append({'block_id':block, 'status':status, 'origin':origin, 'rationale':reason,
                      'kind':(decision or {}).get('kind','additional' if accepted else 'primary')})
    for item in items:
        draft = automatic.get(item['block_id'])
        if draft:
            item['suggestion'] = {key:draft[key] for key in ('method','rank','signals')}
    pending = [item for item in items if item['status'] not in ('verified','excluded')]
    direct_rule = bool(review and review['question_sha256']==snapshot['sha256'] and review['status']=='no_direct_rule')
    return {'readiness':'confirmed' if accepted else 'needs_review' if pending else 'not_found',
            'needs_review':bool(pending) or (not accepted and not direct_rule),
            'editorial_no_direct_rule':direct_rule,'editorial_proof_count':len(proof),
            'confirmed_count':len(accepted),'links':items,'rationale':(review or {}).get('rationale','')}


def mapping_data(conn, questions):
    snapshots = question_snapshots(conn, [row['id'] for row in questions])
    reviews, editorial, decisions = link_evidence(conn,snapshots,snapshots)
    candidates = candidate_rows(conn,snapshots)
    mapped = {identity:question_mapping(snapshot,reviews.get(identity),editorial.get(identity,()),
                                       decisions.get(identity,()),candidates.get(identity,()))
              for identity,snapshot in snapshots.items()}
    return snapshots, reviews, mapped


def video_records(conn, question_ids):
    grouped = defaultdict(list)
    for row in conn.execute("""
        SELECT q.question_id,q.review_status,q.evidence,
            s.id,s.video_id,s.title,s.start_seconds,s.end_seconds,v.youtube_id,
            v.metadata_status,v.embedding_status,v.duration_seconds,
            s.review_status AS segment_status,
            ARRAY(SELECT m.block_id FROM regulation_video_segment m
                WHERE m.segment_id=s.id ORDER BY m.block_id) AS rule_ids
        FROM question_video q JOIN video_segment s ON s.id=q.segment_id
        JOIN video_lecture v ON v.id=s.video_id WHERE q.question_id=ANY(%s)
        ORDER BY q.question_id,s.start_seconds,s.id
    """, (list(question_ids),)):
        grouped[row['question_id']].append(row)
    return grouped


def clip_status(row):
    if (row['start_seconds'] < 0 or row['end_seconds'] is None
            or row['end_seconds'] <= row['start_seconds']
            or (row['duration_seconds'] is not None and row['end_seconds'] > row['duration_seconds'])):
        return 'invalid_bounds'
    if row['embedding_status'] != 'allowed' or row['metadata_status'] != 'youtube' or row['duration_seconds'] is None:
        return 'availability_unconfirmed'
    return 'pending'


def quality_queue(conn, query='', status='all', offset=0, limit=20):
    questions = bank_questions(conn,query)
    _, _, mappings = mapping_data(conn,questions)
    ids = list(mappings)
    errors = {row['question_id']:row['mistakes'] for row in conn.execute("""
        SELECT question_id,count(*) AS mistakes FROM learning_attempt
        WHERE NOT is_correct AND question_id=ANY(%s) GROUP BY question_id
    """, (ids,))}
    clips = video_records(conn,ids)
    items = []
    for question in questions:
        identity = question['id']
        mapping = mappings[identity]
        unresolved = [link for link in mapping['links'] if link['status'] not in ('verified','excluded')]
        result = {key: question[key] for key in ('id','source_key','body','topic','study_topic')}
        result.update(readiness=mapping['readiness'],needs_review=mapping['needs_review'],mistakes=errors.get(identity,0),
                      candidate_count=len(unresolved),confirmed_count=mapping['confirmed_count'],
                      media_issue=any(clip_status(clip)!='pending' or not clip['rule_ids'] for clip in clips[identity]))
        items.append(result)
    items = [row for row in items if status=='all' or
             (row['needs_review'] if status=='needs_review' else row['readiness']==status)]
    items.sort(key=lambda row:(not (row['needs_review'] and row['mistakes']>0),
                               not row['needs_review'],row['confirmed_count']>0,
                               row['candidate_count']<2,not row['media_issue'],
                               -row['mistakes'],row['id']))
    return {'items':items[offset:offset+limit],'total':len(items),'offset':offset,'limit':limit}


def rule_artwork(conn, rule_ids, *, for_learning=False):
    rows = conn.execute("""
        SELECT i.* FROM regulation_illustration i JOIN regulation_block b ON b.id=i.block_id
        WHERE i.block_id=ANY(%s) AND i.body_sha256=encode(sha256(convert_to(b.body,'UTF8')),'hex')
          AND (NOT %s OR EXISTS (SELECT 1 FROM explanation_artwork_permission p
                WHERE p.illustration_id=i.id AND p.allowed AND p.illustration_sha256=i.sha256))
        ORDER BY i.id
    """, (list(rule_ids),for_learning)).fetchall()
    artwork = public_illustrations(rows)
    hashes = {row['id']:row['sha256'] for row in rows}
    for block_id, items in artwork.items():
        seen = set()
        distinct = []
        for item in items:
            digest = hashes[item['id']]
            if item['url'] and digest in seen:
                continue
            if item['url']:
                seen.add(digest)
            distinct.append(item)
        artwork[block_id] = distinct
    return artwork


def searchable_rules(conn, query):
    rows = conn.execute(RULES_SQL+"""
        AND position(lower(%s) in lower(concat_ws(' ',s.number,b.number,b.locator,b.body)))>0
        ORDER BY (b.locator=%s OR b.number=%s) DESC,s.number,b.position LIMIT 25
    """,(query,query,query)).fetchall()
    return [{key:r[key] for key in ('block_id','locator','title','section_number')} for r in rows]


def rule_details(conn, ids):
    if not ids:
        return {}
    rows = conn.execute(RULES_SQL+" AND b.id=ANY(%s)",(list(ids),)).fetchall()
    artwork = rule_artwork(conn,{row['block_id'] for row in rows})
    return {row['block_id']:{**row,'block_sha256':text_sha(row['body']),
                            'illustrations':artwork.get(row['block_id'],[])} for row in rows}


def checked_clips(conn, snapshot, rules, records):
    eligible = [clip for clip in records if clip_status(clip)=='pending']
    verified = {row['id'] for row in selected_videos(conn,snapshot,list(rules.values()))} if eligible and rules else set()
    return [{**{key:clip[key] for key in ('id','video_id','title','start_seconds','end_seconds','rule_ids')},
             'verified_rule_ids':[rule['block_id'] for rule in clip['evidence']['rule_links']] if clip['id'] in verified else [],
             'status':'verified' if clip['id'] in verified and clip_status(clip)=='pending' else clip_status(clip),
             'boundaries_recorded':clip['evidence'].get('video_boundaries_checked') is True,
             'recorded_manual_review':clip['evidence'].get('method')=='manual',
             'available_metadata':clip['embedding_status']=='allowed' and clip['metadata_status']=='youtube'}
            for clip in records]


def detail(conn, identity):
    question = next(iter(bank_questions(conn,str(identity))),None)
    if question is None:
        return None
    snapshots, _, mapped = mapping_data(conn,[question])
    snapshot, mapping = snapshots[identity], mapped[identity]
    rules = rule_details(conn,{row['block_id'] for row in mapping['links']})
    accepted = {row['block_id']:rules[row['block_id']] for row in mapping['links']
                if row['status']=='verified' and row['block_id'] in rules}
    content = ExplanationStore.reviewed_content(conn,snapshot,None)
    selections = {row['id']:row['illustration_id'] for row in conn.execute("""
        SELECT id,illustration_id FROM explanation_illustration WHERE question_id=%s
    """, (identity,))}
    checked_art = defaultdict(dict)
    for item in content.get('illustrations',[]):
        group = checked_art[item['block_id']]
        group[selections[item['id']]] = 'primary' if not group else 'additional'
    for block_id, rule in rules.items():
        for art in rule['illustrations']:
            art['question_role'] = checked_art[block_id].get(art['id']) if block_id in accepted else None
        rule['illustrations'].sort(key=lambda art:({ 'primary':0, 'additional':1 }.get(art['question_role'],2)))
    explanation = (content.get('external') or {}).get('explanation_text') or '\n\n'.join(
        row['application_text'] for row in content.get('rules',[]) if row['application_text'])
    return {**question,**mapping,'question_sha256':snapshot['sha256'],'options':snapshot['options'],
            'images':[{**row,'url':f"/api/images/{row['id']}"} for row in snapshot['images']],
            'explanation':explanation,'author_note':content.get('author_note'),
            'links':[{**row,'rule':rules[row['block_id']]} for row in mapping['links'] if row['block_id'] in rules],
            'videos':checked_clips(conn,snapshot,accepted,video_records(conn,[identity])[identity])}
