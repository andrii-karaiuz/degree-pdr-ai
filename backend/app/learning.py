"""Persistent anonymous learning. Reads and writes never accept a client identity."""
import hashlib,json
from uuid import uuid4
from .modes import TestMode,question_view,option_view
from .categories import category_codes
from .repository import QuestionNotFound
from .answers import InvalidOption


class LearningConflict(Exception):pass
class RunNotFound(Exception):pass


class LearningStore:
    def __init__(self,pool,repository,edition):self.pool=pool;self.repository=repository;self.edition=edition

    def profile(self,digest):
        with self.pool.connection() as conn:
            return conn.execute('SELECT id FROM anonymous_profile WHERE token_sha256=%s AND expires_at>now()',(digest,)).fetchone()

    def create_profile(self,identity,digest,expires):
        with self.pool.connection() as conn:
            conn.execute('INSERT INTO anonymous_profile(id,token_sha256,expires_at) VALUES(%s,%s,%s)',(identity,digest,expires))

    def scope(self,profile,categories,mode,topic_id=None):
        # Aggregation is per identity + question, independent of category selection.
        query=f'''WITH attempts AS (
            SELECT question_id,count(*) AS attempt_count,count(*) FILTER(WHERE NOT is_correct) AS mistake_count,
                   count(*) FILTER(WHERE is_correct) AS correct_count
            FROM learning_attempt WHERE profile_id=%s GROUP BY question_id
        ), latest AS (
            SELECT DISTINCT ON(question_id) question_id,is_correct FROM learning_attempt WHERE profile_id=%s
            ORDER BY question_id,answered_at DESC,id DESC
        ), scoped AS (
            SELECT q.id,q.release_id,q.topic_id,q.source_key,coalesce(a.attempt_count,0) AS attempt_count,
                   coalesce(a.mistake_count,0) AS mistake_count,coalesce(a.correct_count,0) AS correct_count,
                   l.is_correct AS latest_correct,(b.question_id IS NOT NULL) AS bookmarked
            FROM {question_view(mode)} q JOIN bank_release r ON r.id=q.release_id
            JOIN learning_question_ref ref ON ref.question_id=q.id AND ref.release_id=q.release_id
            LEFT JOIN attempts a ON a.question_id=q.id LEFT JOIN latest l ON l.question_id=q.id
            LEFT JOIN learning_bookmark b ON b.question_id=q.id AND b.profile_id=%s
            WHERE r.edition=%s AND question_matches_categories(q.id,%s::text[])
            AND (%s::bigint IS NULL OR q.topic_id=%s)
        )'''
        return query,(profile,profile,profile,self.edition,list(categories),topic_id,topic_id)

    @staticmethod
    def predicate(selection):
        return {'all':'true','mistakes':'mistake_count>0','new':'attempt_count=0','correct':'latest_correct IS TRUE','saved':'bookmarked'}[selection]

    def topics(self,profile,categories,mode=TestMode.practice):
        query,args=self.scope(profile,categories,mode)
        with self.pool.connection() as conn:
            return conn.execute(query+''' SELECT t.id,t.code,t.title,count(*) AS question_count,
                count(*) FILTER(WHERE s.attempt_count>0) AS answered_unique,
                round(100.0*count(*) FILTER(WHERE s.attempt_count>0)/count(*),1) AS progress_percent,
                sum(s.correct_count) AS correct_answers,sum(s.mistake_count) AS incorrect_answers,
                jsonb_build_object('all',count(*),'mistakes',count(*) FILTER(WHERE mistake_count>0),
                    'new',count(*) FILTER(WHERE attempt_count=0),'correct',count(*) FILTER(WHERE latest_correct IS TRUE),
                    'saved',count(*) FILTER(WHERE bookmarked)) AS filter_counts
                FROM scoped s JOIN topic t ON t.id=s.topic_id GROUP BY t.id ORDER BY string_to_array(t.code,'.')::integer[]''',args).fetchall()

    def questions(self,profile,categories,mode,selection,topic_id,page,page_size):
        query,args=self.scope(profile,categories,mode,topic_id);predicate=self.predicate(selection)
        with self.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            total=conn.execute(query+f' SELECT count(*) AS n FROM scoped WHERE {predicate}',args).fetchone()['n']
            rows=conn.execute(query+f''' SELECT * FROM scoped WHERE {predicate}
                ORDER BY string_to_array(split_part(source_key,':',1),'.')::integer[],split_part(source_key,':',2)::integer
                LIMIT %s OFFSET %s''',args+(page_size,(page-1)*page_size)).fetchall()
        public=self.repository.public_questions([q['id'] for q in rows],mode)
        metadata={q['id']:q for q in rows}
        for q in public:q.update({k:metadata[q['id']][k] for k in ['attempt_count','mistake_count','bookmarked']})
        return total,public

    def create_run(self,profile,submission):
        categories=category_codes(submission.categories)
        data=submission.model_dump(mode='json');data['categories']=categories
        digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
        with self.pool.connection() as conn,conn.transaction():
            # Also serializes concurrent retries of the first POST /runs.
            conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,)).fetchone()
            old=conn.execute('SELECT id,request_sha256 FROM learning_run WHERE profile_id=%s AND request_id=%s',(profile,submission.request_id)).fetchone()
            if old:
                if old['request_sha256']!=digest:raise LearningConflict('Ключ початку тесту вже використано з іншими налаштуваннями')
                identity=old['id']
            else:
                query,args=self.scope(profile,categories,submission.mode,submission.topic_id)
                rows=conn.execute(query+f''' SELECT id,release_id FROM scoped WHERE {self.predicate(submission.selection_filter)}
                    AND (%s::bigint[] IS NULL OR id=ANY(%s::bigint[]))
                    ORDER BY string_to_array(split_part(source_key,':',1),'.')::integer[],split_part(source_key,':',2)::integer LIMIT %s''',args+(submission.question_ids,submission.question_ids,submission.size)).fetchall()
                if not rows:raise LearningConflict('Немає доступних запитань за вибраним фільтром')
                if submission.question_ids and set(submission.question_ids)!={q['id'] for q in rows}:raise QuestionNotFound()
                identity=uuid4()
                conn.execute('''INSERT INTO learning_run(id,profile_id,request_id,request_sha256,release_id,mode,category_codes,selection_filter)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s)''',(identity,profile,submission.request_id,digest,rows[0]['release_id'],submission.mode,categories,submission.selection_filter))
                for pos,q in enumerate(rows,1):conn.execute('INSERT INTO learning_run_question(run_id,position,question_id) VALUES(%s,%s,%s)',(identity,pos,q['id']))
        return self.run(profile,identity)

    def run(self,profile,identity):
        with self.pool.connection() as conn:
            run=conn.execute('SELECT id,mode,category_codes,selection_filter,started_at,finished_at FROM learning_run WHERE id=%s AND profile_id=%s',(identity,profile)).fetchone()
            if not run:raise RunNotFound()
            ids=[r['question_id'] for r in conn.execute('SELECT question_id FROM learning_run_question WHERE run_id=%s ORDER BY position',(identity,))]
            answers=conn.execute('SELECT * FROM learning_attempt WHERE run_id=%s AND profile_id=%s ORDER BY answered_at,id',(identity,profile)).fetchall()
            bookmarks={r['question_id'] for r in conn.execute('SELECT question_id FROM learning_bookmark WHERE profile_id=%s AND question_id=ANY(%s)',(profile,ids))}
            results=[self.result(conn,a) for a in answers]
        questions=self.repository.public_questions(ids,run['mode'])
        if len(questions)!=len(ids):raise LearningConflict('Набір запитань більше недоступний')
        for q in questions:q['bookmarked']=q['id'] in bookmarks
        return {**run,'questions':questions,'answers':results}

    @staticmethod
    def result(conn,attempt):
        answer=conn.execute('SELECT ordinal,body FROM practice_answer_option WHERE question_id=%s AND ordinal=%s',(attempt['question_id'],attempt['correct_ordinal'])).fetchone()
        if not answer:raise LearningConflict('Підтверджений варіант більше недоступний')
        return {'question_id':attempt['question_id'],'selected_ordinal':attempt['selected_ordinal'],'is_correct':attempt['is_correct'],
                'correct_ordinal':attempt['correct_ordinal'],'correct_answer':answer,'history_saved':True,
                'run_id':attempt['run_id'],'attempt_id':attempt['attempt_id'],'answered_at':attempt['answered_at']}

    def answer(self,profile,submission,categories,mode):
        if not submission.run_id or not submission.attempt_id:raise LearningConflict('Почніть тест і передайте ідентифікатор спроби')
        with self.pool.connection() as conn,conn.transaction():
            conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,)).fetchone()
            run=conn.execute('SELECT * FROM learning_run WHERE id=%s AND profile_id=%s FOR UPDATE',(submission.run_id,profile)).fetchone()
            if not run:raise RunNotFound()
            if run['mode']!=mode or (categories and set(categories)!=set(run['category_codes'])):raise LearningConflict('Фільтри не відповідають початковим налаштуванням тесту')
            prior=conn.execute('SELECT * FROM learning_attempt WHERE profile_id=%s AND attempt_id=%s',(profile,submission.attempt_id)).fetchone()
            if prior:
                if (prior['run_id'],prior['question_id'],prior['selected_ordinal'])!=(submission.run_id,submission.question_id,submission.selected_ordinal):raise LearningConflict('Ідентифікатор спроби вже використано')
                return self.result(conn,prior)
            existing=conn.execute('SELECT * FROM learning_attempt WHERE run_id=%s AND question_id=%s',(submission.run_id,submission.question_id)).fetchone()
            if existing:
                if existing['selected_ordinal']!=submission.selected_ordinal:raise LearningConflict('Відповідь у цьому проходженні вже збережена')
                return self.result(conn,existing)
            if run['finished_at']:raise LearningConflict('Проходження вже завершене')
            if not conn.execute('SELECT 1 FROM learning_run_question WHERE run_id=%s AND question_id=%s',(submission.run_id,submission.question_id)).fetchone():raise QuestionNotFound()
            options=conn.execute(f'''SELECT o.ordinal,o.body,o.is_correct FROM {question_view(mode)} q JOIN {option_view(mode)} o ON o.question_id=q.id
                 WHERE q.id=%s AND question_matches_categories(q.id,%s::text[]) ORDER BY o.ordinal''',(submission.question_id,run['category_codes'])).fetchall()
            if not options:raise QuestionNotFound()
            if submission.selected_ordinal not in {o['ordinal'] for o in options}:raise InvalidOption()
            correct=[o for o in options if o['is_correct']]
            if len(correct)!=1:raise RuntimeError('Invalid answer cardinality')
            attempt=conn.execute('''INSERT INTO learning_attempt(profile_id,attempt_id,run_id,question_id,selected_ordinal,correct_ordinal,elapsed_ms)
                VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING *''',(profile,submission.attempt_id,submission.run_id,submission.question_id,submission.selected_ordinal,correct[0]['ordinal'],submission.elapsed_ms)).fetchone()
            return self.result(conn,attempt)

    def finish(self,profile,identity):
        with self.pool.connection() as conn:
            if not conn.execute('UPDATE learning_run SET finished_at=coalesce(finished_at,now()) WHERE id=%s AND profile_id=%s RETURNING id',(identity,profile)).fetchone():raise RunNotFound()
        return {'finished':True}

    def bookmark(self,profile,question_id,saved,categories,mode):
        with self.pool.connection() as conn,conn.transaction():
            if not conn.execute(f'SELECT 1 FROM {question_view(mode)} q JOIN bank_release r ON r.id=q.release_id WHERE q.id=%s AND r.edition=%s AND question_matches_categories(q.id,%s::text[])',(question_id,self.edition,list(categories))).fetchone():raise QuestionNotFound()
            if saved:conn.execute('INSERT INTO learning_bookmark(profile_id,question_id) VALUES(%s,%s) ON CONFLICT DO NOTHING',(profile,question_id))
            else:conn.execute('DELETE FROM learning_bookmark WHERE profile_id=%s AND question_id=%s',(profile,question_id))
        return {'question_id':question_id,'bookmarked':saved}

    def history(self,profile,page,page_size,categories,mode):
        query,args=self.scope(profile,categories,mode)
        with self.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            total=conn.execute(query+' SELECT count(*) AS n FROM learning_attempt a JOIN scoped s ON s.id=a.question_id WHERE a.profile_id=%s',args+(profile,)).fetchone()['n']
            items=conn.execute(query+''' SELECT a.run_id,a.attempt_id,a.question_id,s.source_key,a.selected_ordinal,a.is_correct,a.answered_at
                FROM learning_attempt a JOIN scoped s ON s.id=a.question_id WHERE a.profile_id=%s
                ORDER BY a.answered_at DESC,a.id DESC LIMIT %s OFFSET %s''',args+(profile,page_size,(page-1)*page_size)).fetchall()
        return {'items':items,'total':total,'page':page,'page_size':page_size}
