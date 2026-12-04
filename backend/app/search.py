"""Indexed literal search, deterministic relevance, server pagination, no answers."""
import math,re,unicodedata
from typing import Literal
from fastapi import HTTPException

SearchMatch=Literal['words','phrase']
SearchSort=Literal['relevance','number']
SearchMaterial=Literal['all','rules','school_note','video']

def require_search_admin(request,store):
    from .accounts import verified_member
    from .identity import resolve_profile
    if not store.accounts_enabled:
        raise HTTPException(403,'Потрібні права адміністратора')
    verified_member(resolve_profile(request,store)[0],admin=True)

# Use reviewed publication relations, with revision and source hashes, rather
# than scanning question or explanation wording for keywords.
RULE_LINK='''SELECT 1 FROM question_rule_review proof
    JOIN regulation_revision rev ON rev.id=proof.revision_id AND rev.is_current
    JOIN regulation_question rq ON rq.revision_id=rev.id AND rq.question_id=proof.question_id
        AND rq.question_sha256=proof.question_sha256
    JOIN regulation_block b ON b.id=rq.block_id AND b.revision_id=rev.id
    WHERE proof.question_id=s.id AND proof.status='verified' AND rq.review_status='verified'
      AND rq.reviewed_at IS NOT NULL AND rq.block_sha256=encode(sha256(convert_to(b.body,'UTF8')),'hex')
      AND proof.evidence->'links' @> jsonb_build_array(jsonb_build_object('locator',b.locator,'sha256',rq.block_sha256,
          'priority',rq.priority,'application_sha256',encode(sha256(convert_to(rq.application_text,'UTF8')),'hex')))'''
NOTE_PROOF='''note->>'status'='verified' AND note->>'kind' IN ('outdated_rule','test_inaccuracy','key_source_conflict')
    AND nullif(btrim(note->>'text'),'') IS NOT NULL AND note->>'question_sha256'=question_sha256
    AND note->>'text_sha256'=encode(sha256(convert_to(note->>'text','UTF8')),'hex')
    AND nullif(btrim(note->>'reviewed_by'),'') IS NOT NULL AND note->>'source_url' LIKE 'https://%%' '''
MATERIALS={
    'rules':f'''EXISTS({RULE_LINK})''',
    'school_note':f'''(EXISTS(SELECT 1 FROM question_explanation e
        CROSS JOIN LATERAL (SELECT e.evidence->'author_note' AS note) n
        JOIN question_rule_review qr ON qr.question_id=e.question_id AND qr.question_sha256=e.question_sha256
        JOIN regulation_revision r ON r.id=qr.revision_id AND r.is_current
        WHERE e.question_id=s.id AND ((e.review_status='verified' AND qr.status='no_direct_rule'
            AND e.reviewed_at IS NOT NULL AND e.evidence->>'method'='content_review'
            AND e.evidence->'key_matches'='true' AND e.evidence->'question_and_all_options_read'='true'
            AND (NOT e.expert_required OR e.expert_reviewed_by IS NOT NULL))
          OR (e.review_status='editor_approved' AND e.evidence->>'method'='owner_authorized_editorial_approval'
            AND e.evidence->'publication_blocked'='false' AND e.evidence->>'revision_sha256'=r.source_sha256))
        AND note->>'explanation_sha256'=encode(sha256(convert_to(e.explanation_text,'UTF8')),'hex')
        AND {NOTE_PROOF.replace('=question_sha256','=e.question_sha256')})
      OR (EXISTS({RULE_LINK}) AND EXISTS(SELECT 1 FROM question_rule_review qr
        JOIN regulation_revision r ON r.id=qr.revision_id AND r.is_current
        CROSS JOIN LATERAL (SELECT qr.evidence->'author_note' AS note) n
        WHERE qr.question_id=s.id AND qr.status='verified' AND {NOTE_PROOF.replace('=question_sha256','=qr.question_sha256')}
        AND note->>'explanation_sha256'=(SELECT encode(sha256(convert_to(string_agg(q.application_text,
            chr(10)||chr(10) ORDER BY q.priority,b.position),'UTF8')),'hex') FROM regulation_question q
            JOIN regulation_block b ON b.id=q.block_id WHERE q.question_id=s.id AND q.revision_id=r.id
            AND q.review_status='verified' AND q.reviewed_at IS NOT NULL AND q.question_sha256=qr.question_sha256)
        AND NOT EXISTS(SELECT 1 FROM question_explanation e WHERE e.question_id=s.id
            AND e.question_sha256=qr.question_sha256 AND e.review_status='editor_approved'))))''',
    'video':f'''EXISTS({RULE_LINK}) AND EXISTS(SELECT 1 FROM question_video q
        JOIN video_segment v ON v.id=q.segment_id AND v.review_status='verified'
        JOIN video_lecture lecture ON lecture.id=v.video_id
        JOIN question_rule_review proof ON proof.question_id=q.question_id AND proof.question_sha256=q.question_sha256
        JOIN regulation_revision r ON r.id=proof.revision_id AND r.is_current
        WHERE q.question_id=s.id AND proof.status='verified' AND q.review_status='verified'
          AND q.reviewed_at IS NOT NULL AND lecture.youtube_id=ANY(%s)
          AND q.evidence @> '{{"method":"manual","video_boundaries_checked":true,"question_and_all_options_read":true,"question_images_checked":true}}'
          AND v.end_seconds>v.start_seconds AND v.evidence->>'source_sha256' ~ '^[a-f0-9]{{64}}$'
          AND jsonb_typeof(q.evidence->'rule_links')='array' AND q.evidence->'rule_links'<>'[]'
          AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(q.evidence->'rule_links')='array'
            THEN q.evidence->'rule_links' ELSE '[]'::jsonb END) link WHERE NOT EXISTS(
              SELECT 1 FROM regulation_question rq JOIN regulation_video_segment m ON m.block_id=rq.block_id
              JOIN regulation_block b ON b.id=rq.block_id
              WHERE rq.question_id=s.id AND rq.revision_id=r.id AND m.segment_id=v.id
              AND rq.review_status='verified' AND rq.reviewed_at IS NOT NULL
              AND rq.question_sha256=q.question_sha256 AND rq.block_id::text=link->>'block_id'
              AND rq.block_sha256=link->>'sha256' AND rq.block_sha256=encode(sha256(convert_to(b.body,'UTF8')),'hex'))))''',
}
# Source-bank topic codes, verified against PostgreSQL. A bare subsection is
# a section query, not an invented question 16:1 or 16:2.
SOURCE_SUBSECTIONS=frozenset({'8.1','8.2','16.1','16.2'})
def normalize_query(value):
    return ' '.join(unicodedata.normalize('NFC',value).replace('\u00ad','').translate(str.maketrans({'’':"'",'ʼ':"'",'‘':"'"})).casefold().split())
def question_identifier(value):
    """Recognize source identifiers, never infer them from PostgreSQL row IDs."""
    folded=normalize_query(value)
    if folded in SOURCE_SUBSECTIONS:return None
    match=re.fullmatch(r'(\d+(?:\.\d+)*)(?:\s*:\s*|\s+)(\d+)',folded)
    if not match:
        # Only the LAST dot separates the question number: 16.1.23 -> 16.1:23.
        match=re.fullmatch(r'(\d+(?:\.\d+)*)\.\s*(\d+)',folded)
    return f'{match[1]}:{match[2]}' if match else None
def patterns(query,match):
    folded=normalize_query(query)
    if len(folded)>200:raise HTTPException(422,'Пошуковий запит надто довгий')
    terms=[folded] if match=='phrase' and folded else [m[0] or m[1] for m in re.findall(r'"([^"]+)"|(\S+)',folded)]
    if len(terms)>16:raise HTTPException(422,'Використайте до 16 слів або пошук точної фрази')
    def like(s):return '%'+s.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
    return folded,terms,[like(t) for t in terms]

def search_selection(learning,profile,categories,selection,query='',match='words',sort='relevance',focus=None,material='all'):
    scope,args=learning.scope(profile,categories,'practice')
    folded,terms,pats=patterns(query,match)
    where=[] if categories else ['false'];params=[]
    identifier=question_identifier(query)
    if identifier:where.append('d.source_key=%s');params.append(identifier)
    elif folded in SOURCE_SUBSECTIONS:where.append('d.source_key LIKE %s');params.append(folded+':%')
    elif folded:
        for pat in pats:
            # The blob supports GIN preselection; array recheck forbids a phrase
            # spanning the end of one option and the start of another.
            where.append("(d.body_folded LIKE %s ESCAPE E'\\\\' OR (d.options_folded LIKE %s ESCAPE E'\\\\' AND EXISTS(SELECT 1 FROM unnest(d.option_texts) o WHERE o LIKE %s ESCAPE E'\\\\')))" )
            params.extend([pat,pat,pat])
        if folded.isdecimal() and len(folded)<10:
            combined=' AND '.join(where) or 'false';where=[f'(d.question_number=%s OR ({combined}))'];params.insert(0,int(folded))
    if focus is not None:where.append('s.id=%s');params.append(focus)
    where.append(learning.predicate(selection))
    if material!='all':
        where.append(f'({MATERIALS[material]})')
        if material=='video':
            from .video_explanations import EDUCATIONAL_YOUTUBE_IDS
            params.append(sorted(EDUCATIONAL_YOUTUBE_IDS))
    phrase='%'+folded.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
    score="CASE WHEN d.source_key=%s THEN 1000 WHEN d.question_number::text=%s THEN 900 WHEN d.body_folded LIKE %s ESCAPE E'\\\\' THEN 100 ELSE 0 END"
    score_args=[identifier or folded,folded,phrase]
    for pat in pats:
        score+=" + CASE WHEN d.body_folded LIKE %s ESCAPE E'\\\\' THEN 10 ELSE 1 END";score_args.append(pat)
    option_hit=[];option_args=[]
    for pat in pats:
        option_hit.append("(NOT d.body_folded LIKE %s ESCAPE E'\\\\' AND d.options_folded LIKE %s ESCAPE E'\\\\')");option_args.extend([pat,pat])
    sql=scope+f''', search_matches AS MATERIALIZED (
        SELECT s.*,({score}) AS relevance,
          ({' OR '.join(option_hit) or 'false'}) AS matched_in_options
        FROM scoped s JOIN question_search_document d ON d.question_id=s.id
        WHERE {' AND '.join(where)}
    )'''
    order=('relevance DESC,' if sort=='relevance' else '')+"string_to_array(split_part(source_key,':',1),'.')::integer[],split_part(source_key,':',2)::integer,id"
    return sql,args+tuple(score_args)+tuple(option_args)+tuple(params),order

class SearchStore:
    def __init__(self,learning):self.learning=learning;self.pool=learning.pool
    def search(self,profile,categories,selection,query,match,sort,page,page_size,material='all'):
        sql,args,order=search_selection(self.learning,profile,categories,selection,query,match,sort,material=material)
        with self.pool.connection() as c,c.transaction():
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            total=c.execute(sql+' SELECT count(*) n FROM search_matches',args).fetchone()['n']
            public_order=re.sub(r'\b(source_key|relevance|id)\b',r'm.\1',order)
            rows=c.execute(sql+f''' SELECT m.id,m.source_key,t.id AS topic_id,t.code AS topic_code,t.title AS topic_title,
                m.attempt_count,m.mistake_count,m.latest_correct,m.bookmarked,m.matched_in_options
                FROM search_matches m JOIN topic t ON t.id=m.topic_id
                ORDER BY {public_order}
                LIMIT %s OFFSET %s''',args+(page_size,(page-1)*page_size)).fetchall()
            # Diagnose an excluded exact ID without returning an out-of-scope
            # question, changing filters or exposing answer/audit information.
            excluded_by=None
            identifier=question_identifier(query)
            if identifier and total==0:
                existing=c.execute('''SELECT question_matches_categories(q.id,%s::text[]) AS within_categories
                    FROM practice_question q JOIN bank_release r ON r.id=q.release_id
                    WHERE r.edition=%s AND q.source_key=%s''',(list(categories),self.learning.edition,identifier)).fetchone()
                if existing:
                    excluded_by='category' if not categories or not existing['within_categories'] else (
                        'material' if material!='all' else 'history')
            # Bound source-text retrieval to the selected page before touching
            # the QC view again; joining it above can defeat LIMIT pushdown.
            visible=rows
            if visible:
                ids=[r['id'] for r in visible]
                excerpts={r['id']:r['excerpt'] for r in c.execute('''SELECT id,left(bank_display_text(release_id,source_key,0,body),260) AS excerpt
                    FROM practice_question WHERE id=ANY(%s)''',(ids,))}
                images={r['question_id']:{'id':r['id'],'url':f'/api/images/{r["id"]}'} for r in c.execute('''
                    SELECT DISTINCT ON(qm.question_id) qm.question_id,m.id
                    FROM question_media qm JOIN media_asset m ON m.id=qm.media_id AND m.release_id=qm.release_id
                    WHERE qm.question_id=ANY(%s) ORDER BY qm.question_id,qm.ordinal,m.id''',(ids,))}
                for row in visible:
                    row['excerpt']=excerpts[row['id']];row['image']=images.get(row['id'])
        return {'items':rows,'total':total,'page':page,'page_size':page_size,'total_pages':math.ceil(total/page_size),
                'exact_identifier':identifier,'excluded_by':excluded_by,'category_required':not bool(categories),
                'query':query,'match':match,'sort':sort,'ranking_method':'exact_id_then_question_phrase_then_word_matches' if sort=='relevance' else 'source_number'}
