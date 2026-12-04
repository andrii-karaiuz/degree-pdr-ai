"""Explicit projections prevent correct options and source metadata leaking into GETs."""
from typing import Protocol
from .modes import TestMode,question_view,option_view


class QuestionNotFound(Exception):pass
class TopicNotFound(Exception):pass


class Repository(Protocol):
    def health(self)->None:...
    def categories(self,mode=TestMode.practice)->list[dict]:...
    def topics(self,categories=(),mode=TestMode.practice)->list[dict]:...
    def questions(self,topic_id:int,page:int,page_size:int,categories=(),mode=TestMode.practice)->tuple[int,list[dict]]:...
    def answer_options(self,question_id:int,categories=(),mode=TestMode.practice)->tuple[int,list[dict]]:...
    def image(self,media_id:int)->dict|None:...


class PostgresRepository:
    def __init__(self,pool,edition):self.pool=pool;self.edition=edition

    def health(self):
        with self.pool.connection() as conn:
            conn.execute('SELECT 1').fetchone()
            # Readiness includes the required view and the configured bank.
            row=conn.execute('SELECT EXISTS(SELECT 1 FROM active_question q JOIN bank_release r ON r.id=q.release_id WHERE r.edition=%s) AS ready',(self.edition,)).fetchone()
            if not row['ready']:raise RuntimeError('Configured active bank unavailable')

    def categories(self,mode=TestMode.practice):
        from .categories import VehicleCategory
        with self.pool.connection() as conn:
            rows=conn.execute(f'''WITH eligible AS (
                  SELECT q.id,coalesce(st.topic_id,q.topic_id) AS topic_id,s.scope FROM {question_view(mode)} q
                  LEFT JOIN question_study_topic st ON st.question_id=q.id
                  JOIN topic_category_scope s ON s.topic_id=q.topic_id
                  JOIN source_document d ON d.id=s.source_document_id AND d.release_id=q.release_id AND d.kind='questions'
                  JOIN bank_release r ON r.id=q.release_id WHERE r.edition=%s
                ), common AS (
                  SELECT count(*) AS questions,count(DISTINCT topic_id) AS topics FROM eligible WHERE scope='common'
                ), specific AS (
                  SELECT c.category_code,count(*) AS questions,count(DISTINCT q.topic_id) AS topics
                  FROM eligible q JOIN practice_question_category c ON c.question_id=q.id WHERE q.scope='specific' GROUP BY c.category_code
                )
                SELECT c.code,common.topics+coalesce(s.topics,0) AS topic_count,
                  common.questions+coalesce(s.questions,0) AS question_count
                FROM vehicle_category c CROSS JOIN common LEFT JOIN specific s ON s.category_code=c.code''',(self.edition,)).fetchall()
            bycode={r['code']:r for r in rows}
            return [bycode[c.value] for c in VehicleCategory if c.value in bycode]

    def topics(self,categories=(),mode=TestMode.practice):
        with self.pool.connection() as conn:
            # Resolve category evidence as a set, as in the personal topic list.
            # Calling question_matches_categories for every row reopens the bank views.
            return conn.execute(f'''WITH eligible AS MATERIALIZED (
                SELECT q.id,q.topic_id FROM {question_view(mode)} q
                JOIN bank_release r ON r.id=q.release_id
                JOIN topic_category_scope s ON s.topic_id=q.topic_id
                JOIN source_document d ON d.id=s.source_document_id AND d.release_id=q.release_id AND d.kind='questions'
                WHERE r.edition=%s AND (s.scope='common' OR (s.scope='specific' AND q.id IN (
                    SELECT question_id FROM practice_question_category WHERE category_code=ANY(%s::text[]))))
                ) SELECT t.id,t.code,t.title,count(q.id) AS question_count
                FROM eligible q
                LEFT JOIN question_study_topic st ON st.question_id=q.id
                JOIN topic t ON t.id=coalesce(st.topic_id,q.topic_id)
                GROUP BY t.id ORDER BY string_to_array(t.code,'.')::integer[]''',(self.edition,list(categories))).fetchall()

    def questions(self,topic_id,page,page_size,categories=(),mode=TestMode.practice):
        with self.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            topic=conn.execute('''SELECT EXISTS(SELECT 1 FROM study_subtopic s WHERE s.topic_id=t.id) AS is_child
                FROM topic t JOIN bank_release r ON r.id=t.release_id WHERE t.id=%s AND r.edition=%s''',(topic_id,self.edition)).fetchone()
            if not topic:raise TopicNotFound()
            # The source parent ID remains a supported aggregate for old links/runs.
            # Separate predicates retain index use for the 64 unchanged topics.
            scope=('q.id IN (SELECT question_id FROM question_study_topic WHERE topic_id=%s)' if topic['is_child'] else 'q.topic_id=%s')+' AND question_matches_categories(q.id,%s::text[])'
            args=(topic_id,list(categories))
            total=conn.execute(f'SELECT count(*) AS n FROM {question_view(mode)} q WHERE '+scope,args).fetchone()['n']
            rows=conn.execute(f'''SELECT q.id,coalesce(st.topic_id,q.topic_id) AS topic_id,q.source_key,
                bank_display_text(q.release_id,q.source_key,0,q.body) AS body FROM {question_view(mode)} q
                LEFT JOIN question_study_topic st ON st.question_id=q.id
                WHERE {scope}
                ORDER BY split_part(source_key,':',2)::integer,id LIMIT %s OFFSET %s''',
                args+(page_size,(page-1)*page_size)).fetchall()
            byid={q['id']:{**q,'options':[],'images':[]} for q in rows}
            if byid:
                ids=list(byid)
                for o in self.display_options(conn,ids,mode):
                    byid[o['question_id']]['options'].append({'ordinal':o['ordinal'],'body':o['body']})
                for image in conn.execute('''SELECT qm.question_id,qm.ordinal,m.id,m.local_path,m.sha256
                    FROM question_media qm JOIN media_asset m ON m.id=qm.media_id AND m.release_id=qm.release_id
                    WHERE qm.question_id=ANY(%s) ORDER BY qm.question_id,qm.ordinal''',(ids,)):
                    byid[image['question_id']]['images'].append(image)
            return total,list(byid.values())

    def answer_options(self,question_id,categories=(),mode=TestMode.practice):
        with self.pool.connection() as conn:
            rows=conn.execute(f'''SELECT q.release_id,o.ordinal,bank_display_text(q.release_id,q.source_key,o.ordinal,o.body) AS body,o.is_correct
                FROM {question_view(mode)} q JOIN bank_release r ON r.id=q.release_id
                JOIN {option_view(mode)} o ON o.question_id=q.id WHERE q.id=%s AND r.edition=%s
                AND question_matches_categories(q.id,%s::text[]) ORDER BY o.ordinal''',
                (question_id,self.edition,list(categories))).fetchall()
            if not rows:raise QuestionNotFound()
            return rows[0]['release_id'],rows

    def public_questions(self,ids,mode=TestMode.practice):
        if not ids:return []
        with self.pool.connection() as conn:
            rows=conn.execute(f'''SELECT q.id,coalesce(st.topic_id,q.topic_id) AS topic_id,q.source_key,
                bank_display_text(q.release_id,q.source_key,0,q.body) AS body
                FROM {question_view(mode)} q LEFT JOIN question_study_topic st ON st.question_id=q.id
                WHERE q.id=ANY(%s) ORDER BY array_position(%s::bigint[],q.id)''',(ids,ids)).fetchall()
            byid={q['id']:{**q,'options':[],'images':[]} for q in rows}
            for option in self.display_options(conn,ids,mode):
                if option['question_id'] in byid:byid[option['question_id']]['options'].append({'ordinal':option['ordinal'],'body':option['body']})
            for asset in conn.execute('''SELECT qm.question_id,qm.ordinal,m.id,m.local_path,m.sha256
                FROM question_media qm JOIN media_asset m ON m.id=qm.media_id AND m.release_id=qm.release_id
                WHERE qm.question_id=ANY(%s) ORDER BY qm.question_id,qm.ordinal''',(ids,)):
                if asset['question_id'] in byid:byid[asset['question_id']]['images'].append(asset)
            return list(byid.values())

    @staticmethod
    def display_options(conn,ids,mode):
        return conn.execute(f'''SELECT o.question_id,o.ordinal,bank_display_text(q.release_id,q.source_key,o.ordinal,o.body) AS body
            FROM {option_view(mode)} o JOIN learning_question_ref q ON q.question_id=o.question_id
            WHERE o.question_id=ANY(%s) ORDER BY o.question_id,o.ordinal''',(ids,))

    def image(self,media_id):
        with self.pool.connection() as conn:
            return conn.execute('''SELECT m.id,m.local_path,m.sha256 FROM media_asset m WHERE m.id=%s AND EXISTS(
                SELECT 1 FROM question_media qm JOIN active_question q ON q.id=qm.question_id AND q.release_id=qm.release_id
                JOIN bank_release r ON r.id=q.release_id WHERE qm.media_id=m.id AND qm.release_id=m.release_id AND r.edition=%s)''',
                (media_id,self.edition)).fetchone()
