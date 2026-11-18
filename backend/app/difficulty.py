"""Historical video priors and first independent-profile practice answers."""
from datetime import datetime,timezone
import math,re
from fastapi import HTTPException

MINIMUM_PROFILES=20
MAX_QUESTIONS=100


class DifficultyRanking:
    def __init__(self,pool,repository,edition):self.pool=pool;self.repository=repository;self.edition=edition

    def questions(self,categories,profile=None,view='current',sort='score',collection='main'):
        if collection not in ('main','author'):raise ValueError('Unknown collection')
        if view not in ('current','historical') or sort not in ('score','errors','attempts','initial'):raise ValueError('Unknown ranking selection')
        ordering={'score':'current_score DESC,learner_profiles DESC,initial_rank NULLS LAST,question_id',
            'errors':'error_percent DESC NULLS LAST,learner_profiles DESC,current_score DESC,question_id',
            'attempts':'learner_profiles DESC,current_score DESC,question_id',
            'initial':'initial_rank NULLS LAST,current_score DESC,question_id'}[sort]
        if view=='historical':ordering='initial_rank,question_id'
        with self.pool.connection() as conn:
            if profile and conn.execute("SELECT 1 FROM exam_attempt WHERE profile_id=%s AND status='active'",(profile,)).fetchone():
                raise HTTPException(403,'Рейтинг недоступний під час активного іспиту')
            has_collections=bool(conn.execute("SELECT to_regclass('public.hardest_collection_state') AS name").fetchone()['name'])
            if has_collections:
                sort='initial' if collection=='author' else 'score'
                rows,seed_count=self._collection_rows(conn,categories,view,sort,collection)
            elif collection=='author':
                return {'items':[],'total':0,'max_questions':MAX_QUESTIONS,'minimum_profiles':MINIMUM_PROFILES,
                    'source':'reviewed_video_prior_and_local_history','method':'smoothed_first_answer_blend_v1',
                    'status':'insufficient_data','calculated_at':datetime.now(timezone.utc)}
            else:
                rows=conn.execute('''WITH eligible AS MATERIALIZED (
                    SELECT r.*,s.initial_rank,s.initial_score FROM hardest_question_rating r
                    LEFT JOIN hardest_question_seed s ON s.question_id=r.question_id
                    WHERE (s.question_id IS NOT NULL OR (r.real_attempts>=%s AND r.wrong_answers>0))
                     AND (%s<>'historical' OR s.question_id IS NOT NULL)
                ), top_questions AS MATERIALIZED (
                    SELECT r.question_id,r.initial_rank,r.initial_score,r.real_attempts AS learner_profiles,
                      r.wrong_answers AS first_errors,round(r.error_rate*100,1) AS error_percent,r.current_score,
                      round(r.smoothed_error_rate*100,1) AS smoothed_error_percent,r.evidence_weight,r.calculated_at
                    FROM eligible r JOIN practice_question q ON q.id=r.question_id JOIN bank_release b ON b.id=q.release_id
                    WHERE b.edition=%s AND question_matches_categories(q.id,%s::text[])
                    ORDER BY CASE WHEN %s='historical' THEN r.initial_score ELSE r.current_score END DESC,
                        r.initial_rank NULLS LAST,r.question_id LIMIT %s
                ) SELECT * FROM top_questions ORDER BY '''+ordering,(MINIMUM_PROFILES,view,self.edition,list(categories),view,MAX_QUESTIONS)).fetchall()
                seed_count=conn.execute('SELECT count(*) AS n FROM hardest_question_seed').fetchone()['n']
        if has_collections:return self._publish_collection(rows,seed_count,view,sort,collection)
        questions=self.repository.public_questions([r['question_id'] for r in rows])
        byid={q['id']:q for q in questions}
        ranked=sorted(rows,key=lambda r:(-float(r['current_score']),-r['learner_profiles'],r['initial_rank'] or 10**9,r['question_id']))
        positions={r['question_id']:i for i,r in enumerate(ranked,1)};items=[]
        for row in rows:
            if row['question_id'] not in byid:continue
            detail={k:(float(v) if k in ('error_percent','current_score','smoothed_error_percent','evidence_weight') and v is not None else v)
                for k,v in row.items() if k!='question_id'}
            items.append({**byid[row['question_id']],'ranking':{'position':positions[row['question_id']],**detail}})
        return {'items':items,'total':len(items),'max_questions':MAX_QUESTIONS,'seed_count':seed_count,
            'minimum_profiles':MINIMUM_PROFILES,'source':'reviewed_video_prior_and_local_history',
            'method':'smoothed_first_answer_blend_v1','view':view,'sort':sort,
            'status':'ready' if items else 'insufficient_data','calculated_at':datetime.now(timezone.utc)}

    def _collection_rows(self,conn,categories,view,sort,collection):
        from .categories import VehicleCategory
        # Both linked hundreds have global membership and visibility. Retain
        # the legacy parameters for old clients, but never apply their category
        # or sorting preferences to these two lists.
        categories=[category.value for category in VehicleCategory]
        historical=view=='historical' and collection=='main'
        where="s.question_id IS NOT NULL" if historical else 'state.collection=%s'
        position='s.initial_rank' if historical else 'state.school_position' if collection=='author' else 'state.position'
        ordering={'score':'r.current_score DESC,r.real_attempts DESC,coalesce(s.initial_rank,e.initial_rank) NULLS LAST,r.question_id',
            'errors':'r.error_rate DESC NULLS LAST,r.real_attempts DESC,r.current_score DESC,r.question_id',
            'attempts':'r.real_attempts DESC,r.current_score DESC,r.question_id',
            'initial':'coalesce(s.initial_rank,e.initial_rank) NULLS LAST,r.current_score DESC,r.question_id'}[sort]
        ordering='s.initial_rank' if historical else 'state.school_position' if collection=='author' else 'state.position'
        args=(() if historical else (collection,))+(self.edition,list(categories))
        rows=conn.execute('''SELECT r.question_id,'''+position+''' AS position,
            coalesce(s.initial_rank,e.initial_rank) AS initial_rank,coalesce(s.initial_score,e.initial_score) AS initial_score,
            r.real_attempts AS learner_profiles,r.wrong_answers AS first_errors,
            round(r.error_rate*100,1) AS error_percent,r.current_score,
            round(r.smoothed_error_rate*100,1) AS smoothed_error_percent,r.evidence_weight,r.calculated_at,
            CASE WHEN e.question_id IS NOT NULL THEN 'editorial_addition'
                 WHEN s.question_id IS NOT NULL THEN 'video_seed' ELSE 'statistics' END AS selection_source
            FROM hardest_question_rating r JOIN practice_question q ON q.id=r.question_id
            JOIN bank_release b ON b.id=q.release_id
            LEFT JOIN hardest_question_seed s ON s.question_id=r.question_id
            LEFT JOIN hardest_editorial_member e ON e.question_id=r.question_id
            LEFT JOIN hardest_collection_state state ON state.question_id=r.question_id
            WHERE '''+where+''' AND b.edition=%s AND question_matches_categories(q.id,%s::text[])
            ORDER BY '''+ordering,args).fetchall()
        seed_count=conn.execute('SELECT count(*) AS n FROM hardest_question_seed').fetchone()['n']
        return rows,seed_count

    def _publish_collection(self,rows,seed_count,view,sort,collection):
        historical=view=='historical' and collection=='main'
        # Both membership and visibility are global. Training uses the same
        # exact IDs with all categories without changing saved preferences.
        byid={q['id']:q for q in self.repository.public_questions([r['question_id'] for r in rows])}
        items=[]
        for row in rows:
            if row['question_id'] not in byid:continue
            detail={k:(float(v) if k in ('error_percent','current_score','smoothed_error_percent','evidence_weight') and v is not None else v)
                for k,v in row.items() if k!='question_id'}
            items.append({**byid[row['question_id']],'ranking':detail})
        return {'items':items,'total':len(items),'max_questions':MAX_QUESTIONS,
            'seed_count':seed_count,'minimum_profiles':MINIMUM_PROFILES,'collection':collection,
            'source':'reviewed_video_prior_and_local_history','method':'smoothed_first_answer_blend_v1',
            'view':'historical' if historical else 'current','sort':sort,
            'status':'ready' if items else 'insufficient_data','calculated_at':datetime.now(timezone.utc)}

def question_sources(c,question):
    if not c.execute("SELECT to_regclass('public.hardest_question_source') AS name").fetchone()['name']:return []
    rows=c.execute('SELECT * FROM hardest_question_source WHERE question_id=%s ORDER BY youtube_id,start_seconds',(question['id'],)).fetchall()
    selected=[{'youtube_id':r['youtube_id'],'title':r['video_title'],'start_seconds':r['start_seconds']}
        for r in rows if r['evidence'].get('question_sha256')==question['sha256'] and r['evidence'].get('mapping_reviewed') is True]
    # Editorial video provenance stays in the immutable approval record. It
    # must not be inserted into the historical seed-only source table.
    if c.execute("SELECT to_regclass('public.hardest_editorial_member') AS name").fetchone()['name']:
        member=c.execute('SELECT question_sha256,evidence FROM hardest_editorial_member WHERE question_id=%s',(question['id'],)).fetchone()
        if member and member['question_sha256']==question['sha256']:
            for source in member['evidence'].get('candidate',{}).get('sources',[]):
                proof=source.get('mapping_review',{});at=source.get('start_seconds');video=source.get('youtube_id','')
                if (not isinstance(video,str) or not re.fullmatch(r'[A-Za-z0-9_-]{11}',video)
                    or type(at) not in (int,float) or not math.isfinite(at) or not 0<=at<86400
                    or proof.get('question_sha256')!=question['sha256'] or proof.get('status')!='verified'
                    or proof.get('method')!='frame_text_and_bank_image_review'
                    or any(proof.get(k) is not True for k in ('question_text_checked','bank_record_checked','image_checked'))):continue
                selected.append({'youtube_id':video,'title':source.get('video_title') or video,'start_seconds':int(at)})
    unique={(s['youtube_id'],s['start_seconds']):s for s in selected}
    return [{'youtube_id':r['youtube_id'],'title':r['title'],'start_seconds':r['start_seconds'],
        'url':f"https://www.youtube.com/watch?v={r['youtube_id']}&t={r['start_seconds']}s",
        'note':'Відеоджерело добірки. Відповідність запитання перевірено; правильність усіх порад автора не засвідчена. Орієнтуйтеся на чинне пояснення вище.'}
        for r in unique.values()]
