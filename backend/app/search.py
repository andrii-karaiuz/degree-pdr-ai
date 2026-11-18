"""Indexed literal search, deterministic relevance, server pagination, no answers."""
import math,re,unicodedata
from typing import Literal
from fastapi import HTTPException

SearchMatch=Literal['words','phrase']
SearchSort=Literal['relevance','number']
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

def search_selection(learning,profile,categories,selection,query='',match='words',sort='relevance',focus=None):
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
    def search(self,profile,categories,selection,query,match,sort,page,page_size):
        sql,args,order=search_selection(self.learning,profile,categories,selection,query,match,sort)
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
                if existing:excluded_by='category' if not categories or not existing['within_categories'] else 'history'
            # Bound source-text retrieval to the selected page before touching
            # the QC view again; joining it above can defeat LIMIT pushdown.
            visible=rows
            if visible:
                ids=[r['id'] for r in visible]
                excerpts={r['id']:r['excerpt'] for r in c.execute('SELECT id,left(body,260) AS excerpt FROM practice_question WHERE id=ANY(%s)',(ids,))}
                images={r['question_id']:{'id':r['id'],'url':f'/api/images/{r["id"]}'} for r in c.execute('''
                    SELECT DISTINCT ON(qm.question_id) qm.question_id,m.id
                    FROM question_media qm JOIN media_asset m ON m.id=qm.media_id AND m.release_id=qm.release_id
                    WHERE qm.question_id=ANY(%s) ORDER BY qm.question_id,qm.ordinal,m.id''',(ids,))}
                for row in visible:
                    row['excerpt']=excerpts[row['id']];row['image']=images.get(row['id'])
        return {'items':rows,'total':total,'page':page,'page_size':page_size,'total_pages':math.ceil(total/page_size),
                'exact_identifier':identifier,'excluded_by':excluded_by,'category_required':not bool(categories),
                'query':query,'match':match,'sort':sort,'ranking_method':'exact_id_then_question_phrase_then_word_matches' if sort=='relevance' else 'source_number'}
