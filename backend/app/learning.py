"""Persistent anonymous learning. Reads and writes never accept a client identity."""
import hashlib,json
from uuid import uuid4
from .modes import TestMode,question_view,option_view
from .categories import category_codes
from .repository import QuestionNotFound
from .answers import InvalidOption
from .models import RunType
from .exam_state import ExamClosed,settle_exam
from .study_protocol import research_scope


class LearningConflict(Exception):pass
class RunNotFound(Exception):pass

# Reserve 100% for completion, including large category pools.
PROGRESS_PERCENT = '''CASE WHEN count(*)=0 THEN 0
    WHEN count(*) FILTER(WHERE correct_count>0)=count(*) THEN 100
    ELSE least(99,round(100.0*count(*) FILTER(WHERE correct_count>0)/nullif(count(*),0))) END'''


def study_source(submission):
    if submission.mode!='practice':
        return None
    if submission.run_type in (RunType.random,RunType.search):
        return submission.run_type.value
    if submission.topic_id:
        return 'topic'
    if submission.study_source in ('topic','saved','mistakes','difficult','author','random'):
        return submission.study_source
    return None


class LearningStore:
    def __init__(self,pool,repository,edition,analytics_origin='unclassified',accounts_enabled=False,*,research_account_ids=frozenset()):
        if analytics_origin not in {'unclassified','learner','test'}:raise ValueError('Unknown analytics origin')
        self.pool=pool;self.repository=repository;self.edition=edition;self.analytics_origin=analytics_origin
        self.accounts_enabled=accounts_enabled
        self.research_account_ids=research_account_ids

    def profile(self,digest):
        with self.pool.connection() as conn:
            query='SELECT id FROM anonymous_profile WHERE token_sha256=%s AND expires_at>now()'
            if self.accounts_enabled:query+=' AND NOT EXISTS (SELECT 1 FROM learner_account WHERE id=anonymous_profile.id)'
            return conn.execute(query,(digest,)).fetchone()

    def create_profile(self,identity,digest,expires):
        with self.pool.connection() as conn:
            conn.execute('INSERT INTO anonymous_profile(id,token_sha256,expires_at) VALUES(%s,%s,%s)',(identity,digest,expires))

    def scope(self,profile,categories,mode,topic_id=None,*,cutoff=None,pilot=False):
        # Aggregation is per identity + question, independent of category selection.
        before=' AND answered_at<%s' if cutoff is not None else ''
        before+=' AND '+research_scope(pilot,run='learning_attempt.run_id')
        attempt_args=(profile,cutoff) if cutoff is not None else (profile,)
        query=f'''WITH attempts AS (
            SELECT question_id,count(*) AS attempt_count,count(*) FILTER(WHERE NOT is_correct) AS mistake_count,
                   count(*) FILTER(WHERE is_correct) AS correct_count
            FROM learning_attempt WHERE profile_id=%s{before} GROUP BY question_id
        ), latest AS (
            SELECT DISTINCT ON(question_id) question_id,id,is_correct,answered_at FROM learning_attempt WHERE profile_id=%s{before}
            ORDER BY question_id,answered_at DESC,id DESC
        ), scoped AS MATERIALIZED (
            SELECT q.id,q.release_id,coalesce(st.topic_id,q.topic_id) AS topic_id,q.source_key,coalesce(a.attempt_count,0) AS attempt_count,
                   coalesce(a.mistake_count,0) AS mistake_count,coalesce(a.correct_count,0) AS correct_count,
                   l.is_correct AS latest_correct,l.id AS latest_attempt_row,l.answered_at AS latest_answered_at,(b.question_id IS NOT NULL) AS bookmarked
            FROM {question_view(mode)} q JOIN bank_release r ON r.id=q.release_id
            LEFT JOIN question_study_topic st ON st.question_id=q.id
            JOIN learning_question_ref ref ON ref.question_id=q.id AND ref.release_id=q.release_id
            JOIN topic_category_scope category_scope ON category_scope.topic_id=q.topic_id
            JOIN source_document category_source ON category_source.id=category_scope.source_document_id
                AND category_source.release_id=q.release_id AND category_source.kind='questions'
            LEFT JOIN attempts a ON a.question_id=q.id LEFT JOIN latest l ON l.question_id=q.id
            LEFT JOIN learning_bookmark b ON b.question_id=q.id AND b.profile_id=%s
            WHERE r.edition=%s AND (category_scope.scope='common' OR (category_scope.scope='specific' AND q.id IN
                (SELECT question_id FROM practice_question_category WHERE category_code=ANY(%s::text[]))))
            AND (%s::bigint IS NULL OR q.topic_id=%s OR st.topic_id=%s)
        )'''
        return query,attempt_args+attempt_args+(profile,self.edition,list(categories),topic_id,topic_id,topic_id)

    @staticmethod
    def predicate(selection):
        return {'all':'true','mistakes':'mistake_count>0','new':'attempt_count=0','correct':'latest_correct IS TRUE','saved':'bookmarked'}[selection]

    def topics(self,profile,categories,mode=TestMode.practice):
        query,args=self.scope(profile,categories,mode)
        with self.pool.connection() as conn:
            return conn.execute(query+f''' SELECT t.id,t.code,t.title,count(*) AS question_count,
                count(*) FILTER(WHERE s.attempt_count>0) AS answered_unique,
                count(*) FILTER(WHERE s.correct_count>0) AS correct_unique,
                count(*) FILTER(WHERE s.latest_correct IS FALSE) AS current_mistakes,
                {PROGRESS_PERCENT} AS progress_percent,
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
        with self.pool.connection() as conn,conn.transaction():
            identity=self.create_run_in(conn,profile,submission)
        return self.run(profile,identity)

    def create_run_in(self,conn,profile,submission):
        categories=category_codes(submission.categories)
        # Preserve request fingerprints for retries of standard runs created before 007.
        excluded=set() if submission.run_type==RunType.search else {'search_query','search_match','search_sort','focus_question_id'}
        if submission.search_material=='all':excluded.add('search_material')
        if submission.run_type==RunType.standard:excluded.add('run_type')
        if submission.study_source is None:excluded.add('study_source')
        data=submission.model_dump(mode='json',exclude=excluded);data['categories']=categories
        digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
        # Also serializes concurrent retries of the first POST /runs.
        conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,)).fetchone()
        self.ensure_request_not_cleared(conn,profile,submission.request_id)
        if conn.execute("SELECT 1 FROM exam_attempt WHERE profile_id=%s AND status='active'",(profile,)).fetchone():raise LearningConflict('Завершіть іспит перед початком навчального тесту')
        old=conn.execute('SELECT id,request_sha256 FROM learning_run WHERE profile_id=%s AND request_id=%s',(profile,submission.request_id)).fetchone()
        if old:
            if old['request_sha256']!=digest:raise LearningConflict('Ключ початку тесту вже використано з іншими налаштуваннями')
            identity=old['id']
        else:
            query,args=self.scope(profile,categories,submission.mode,submission.topic_id)
            ordering='random(),id' if submission.run_type==RunType.random else "string_to_array(split_part(source_key,':',1),'.')::integer[],split_part(source_key,':',2)::integer"
            source='scoped';predicate=self.predicate(submission.selection_filter)
            if submission.run_type==RunType.search:
                from .search import search_selection
                query,args,ordering=search_selection(self,profile,categories,submission.selection_filter,submission.search_query,submission.search_match,submission.search_sort,submission.focus_question_id,submission.search_material)
                source='search_matches';predicate='true'
            rows=conn.execute(query+f''' SELECT id,release_id FROM {source} WHERE {predicate}
                AND (%s::bigint[] IS NULL OR id=ANY(%s::bigint[]))
                ORDER BY {ordering} LIMIT %s''',args+(submission.question_ids,submission.question_ids,submission.size)).fetchall()
            if not rows:raise LearningConflict('Немає доступних запитань за вибраним фільтром')
            if submission.question_ids and set(submission.question_ids)!={q['id'] for q in rows}:raise QuestionNotFound()
            if submission.question_ids and submission.run_type==RunType.standard:
                positions={qid:i for i,qid in enumerate(submission.question_ids)}
                rows.sort(key=lambda q:positions[q['id']])
            identity=uuid4()
            source=study_source(submission)
            conn.execute('''INSERT INTO learning_run(id,profile_id,request_id,request_sha256,release_id,mode,category_codes,
                selection_filter,run_type,analytics_origin,study_source,study_topic_id)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,CASE WHEN EXISTS(
                    SELECT 1 FROM study_pilot_participant p WHERE p.account_id=%s) THEN 'test' ELSE %s END,%s,%s)''',
                (identity,profile,submission.request_id,digest,rows[0]['release_id'],submission.mode,categories,
                 submission.selection_filter,submission.run_type,profile,self.analytics_origin,source,submission.topic_id))
            for pos,q in enumerate(rows,1):conn.execute('INSERT INTO learning_run_question(run_id,position,question_id) VALUES(%s,%s,%s)',(identity,pos,q['id']))
            if (self.accounts_enabled and submission.mode=='practice' and submission.run_type=='standard'
                and submission.topic_id and not submission.question_ids):
                full_query,full_args=self.scope(profile,categories,submission.mode,submission.topic_id)
                full_ids=sorted(q['id'] for q in conn.execute(full_query+' SELECT id FROM scoped',full_args))
                if full_ids and full_ids==sorted(q['id'] for q in rows):
                    conn.execute('UPDATE learning_run SET ranking_topic_id=%s,ranking_topic_questions=%s WHERE id=%s',
                                 (submission.topic_id,full_ids,identity))
        return identity

    def run_record(self,conn,profile,identity):
        run=conn.execute('''SELECT r.id,r.mode,r.run_type,r.run_type AS session_type,r.category_codes,r.selection_filter,
            r.started_at,r.finished_at,r.study_source,
            CASE WHEN t.id IS NOT NULL THEN jsonb_build_object('id',t.id,'code',t.code,'title',t.title) END AS study_topic
            FROM learning_run r LEFT JOIN topic t ON t.id=r.study_topic_id
            WHERE r.id=%s AND r.profile_id=%s''',(identity,profile)).fetchone()
        if not run:raise RunNotFound()
        ids=[r['question_id'] for r in conn.execute('SELECT question_id FROM learning_run_question WHERE run_id=%s ORDER BY position',(identity,))]
        answers=conn.execute('SELECT * FROM learning_attempt WHERE run_id=%s AND profile_id=%s ORDER BY answered_at,id',(identity,profile)).fetchall()
        bookmarks={r['question_id'] for r in conn.execute('SELECT question_id FROM learning_bookmark WHERE profile_id=%s AND question_id=ANY(%s)',(profile,ids))}
        return {'run':run,'ids':ids,'bookmarks':bookmarks,'answers':[self.result(conn,a) for a in answers]}

    def public_run(self,record,page=1,page_size=20):
        run=record['run'];ids=record['ids']
        if run['run_type']=='search':ids=ids[(page-1)*page_size:page*page_size]
        questions=self.repository.public_questions(ids,run['mode'])
        if len(questions)!=len(ids):raise LearningConflict('Набір запитань більше недоступний')
        for q in questions:q['bookmarked']=q['id'] in record['bookmarks']
        payload={**run,'questions':questions,'answers':record['answers']}
        if run['run_type']=='search':payload.update(question_ids=record['ids'],question_count=len(record['ids']),question_page=page,question_page_size=page_size)
        return payload

    @staticmethod
    def guard_active_review(conn,profile,identity,allowed):
        if not allowed and conn.execute('''SELECT 1 FROM review_plan p JOIN learning_run r ON r.id=p.run_id
                WHERE p.run_id=%s AND p.account_id=%s AND r.finished_at IS NULL''',(identity,profile)).fetchone():
            from .identity import school_access_required
            raise school_access_required()

    def run(self,profile,identity,page=1,page_size=20,*,review_allowed=True):
        with self.pool.connection() as conn:
            self.guard_pilot_run(conn,identity)
            self.guard_active_review(conn,profile,identity,review_allowed)
            record=self.run_record(conn,profile,identity)
        return self.public_run(record,page,page_size)

    @staticmethod
    def guard_pilot_run(conn,identity):
        if conn.execute('SELECT 1 FROM study_pilot_run WHERE run_id=%s',(identity,)).fetchone():
            raise RunNotFound()

    def completed_runs(self,profile,page,page_size):
        with self.pool.connection() as conn:
            return self.completed_runs_in(conn,profile,page,page_size)

    @staticmethod
    def completed_runs_in(conn,profile,page,page_size):
        runs=conn.execute('''SELECT r.id,r.mode,r.study_source,r.run_type,r.finished_at,
                coalesce(topic.title,b.title,p.decision#>>'{thematic_material,title}',l.section_title) AS title,
                (SELECT count(*) FROM learning_attempt a WHERE a.run_id=r.id) AS answered,
                (SELECT count(*) FROM learning_run_question q WHERE q.run_id=r.id) AS total
                FROM learning_run r LEFT JOIN review_plan p ON p.run_id=r.id
                LEFT JOIN review_pilot_block b ON b.block_id=p.block_id
                LEFT JOIN review_lesson l ON l.id=p.lesson_id
                LEFT JOIN topic topic ON topic.id=coalesce(r.study_topic_id,r.ranking_topic_id)
                WHERE r.profile_id=%s AND r.finished_at IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM study_pilot_run s WHERE s.run_id=r.id)
                ORDER BY r.finished_at DESC,r.id DESC LIMIT %s OFFSET %s''',
                (profile,page_size+1,(page-1)*page_size)).fetchall()
        return {'items':runs[:page_size],'has_more':len(runs)>page_size}

    def completed_review(self,profile,identity,page,page_size,*,pilot=False):
        with self.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            if not pilot:self.guard_pilot_run(conn,identity)
            run=conn.execute('''SELECT r.id,r.mode,r.study_source,r.run_type,r.started_at,r.finished_at,
                coalesce(t.title,b.title,p.decision#>>'{thematic_material,title}',l.section_title) AS title,t.code AS topic_code,
                x.status AS exam_status,x.finish_reason,x.elapsed_seconds
                FROM learning_run r LEFT JOIN review_plan p ON p.run_id=r.id
                LEFT JOIN review_pilot_block b ON b.block_id=p.block_id
                LEFT JOIN review_lesson l ON l.id=p.lesson_id
                LEFT JOIN topic t ON t.id=coalesce(r.study_topic_id,r.ranking_topic_id)
                LEFT JOIN exam_attempt x ON x.run_id=r.id WHERE r.id=%s AND r.profile_id=%s''',(identity,profile)).fetchone()
            if not run:raise RunNotFound()
            if not run['finished_at']:raise LearningConflict('Розбір доступний після завершення тесту')
            if conn.execute("SELECT 1 FROM exam_attempt WHERE profile_id=%s AND status='active'",(profile,)).fetchone():
                raise LearningConflict('Завершіть активний іспит перед переглядом відповідей')
            rows=conn.execute('''SELECT q.question_id,a.attempt_id,a.selected_ordinal,a.correct_ordinal,a.is_correct,a.answered_at
                FROM learning_run_question q LEFT JOIN learning_attempt a ON a.run_id=q.run_id AND a.question_id=q.question_id
                WHERE q.run_id=%s ORDER BY q.position''',(identity,)).fetchall()
            ids=[row['question_id'] for row in rows]
            current=rows[(page-1)*page_size:page*page_size]
            keys={row['question_id']:row['ordinal'] for row in conn.execute(
                f'SELECT question_id,ordinal FROM {option_view(run["mode"])} WHERE is_correct AND question_id=ANY(%s)',
                ([row['question_id'] for row in current],))}
        questions=self.repository.public_questions([row['question_id'] for row in current],run['mode'])
        facts={row['question_id']:row for row in current}
        for question in questions:
            row=facts[question['id']]
            question['correct_ordinal']=row['correct_ordinal'] or keys.get(question['id'])
        answers=[{**row,'history_saved':True} for row in rows if row['selected_ordinal'] is not None]
        return {**run,'question_ids':ids,'questions':questions,'answers':answers,
                'page':page,'page_size':page_size}

    @staticmethod
    def ensure_request_not_cleared(conn,profile,request_id):
        if conn.execute('SELECT 1 FROM cleared_run_request WHERE profile_id=%s AND request_id=%s',(profile,request_id)).fetchone():
            raise LearningConflict('Цю сесію було видалено під час очищення прогресу. Почніть новий тест.')

    @staticmethod
    def result(conn,attempt):
        answer=conn.execute('''SELECT o.ordinal,bank_display_text(q.release_id,q.source_key,o.ordinal,o.body) AS body
            FROM practice_answer_option o JOIN learning_question_ref q ON q.question_id=o.question_id
            WHERE o.question_id=%s AND o.ordinal=%s''',(attempt['question_id'],attempt['correct_ordinal'])).fetchone()
        if not answer:raise LearningConflict('Підтверджений варіант більше недоступний')
        result={'question_id':attempt['question_id'],'selected_ordinal':attempt['selected_ordinal'],'is_correct':attempt['is_correct'],
                'correct_ordinal':attempt['correct_ordinal'],'correct_answer':answer,'history_saved':True,
                'run_id':attempt['run_id'],'attempt_id':attempt['attempt_id'],'answered_at':attempt['answered_at']}
        if conn.execute("SELECT 1 FROM exam_attempt WHERE profile_id=%s AND status='active'",(attempt['profile_id'],)).fetchone():
            result.pop('correct_ordinal');result.pop('correct_answer')
        return result

    def answer(self,profile,submission,categories,mode,*,review_allowed=True):
        if not submission.run_id or not submission.attempt_id:raise LearningConflict('Почніть тест і передайте ідентифікатор спроби')
        with self.pool.connection() as conn,conn.transaction():
            result=self._answer(conn,profile,submission,categories,mode,review_allowed=review_allowed)
        # Raise only after a timeout transition has committed.
        if isinstance(result,ExamClosed):raise result
        return result

    def _answer(self,conn,profile,submission,categories,mode,*,review_allowed=True,pilot=False,practice_recorded_at=None,exam_recorded_at=None):
        conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,)).fetchone()
        run=conn.execute('SELECT * FROM learning_run WHERE id=%s AND profile_id=%s FOR UPDATE',(submission.run_id,profile)).fetchone()
        if not run:raise RunNotFound()
        if not pilot:self.guard_pilot_run(conn,submission.run_id)
        if run['mode']=='practice' and not run['finished_at']:
            self.guard_active_review(conn,profile,submission.run_id,review_allowed)
        if run['mode']!=mode or (categories and set(categories)!=set(run['category_codes'])):raise LearningConflict('Фільтри не відповідають початковим налаштуванням тесту')
        if mode=='practice' and conn.execute("SELECT 1 FROM exam_attempt WHERE profile_id=%s AND status='active'",(profile,)).fetchone():raise LearningConflict('Навчальні відповіді недоступні під час активного іспиту')
        prior=conn.execute('SELECT * FROM learning_attempt WHERE profile_id=%s AND attempt_id=%s',(profile,submission.attempt_id)).fetchone()
        if prior:
            if (prior['run_id'],prior['question_id'],prior['selected_ordinal'])!=(submission.run_id,submission.question_id,submission.selected_ordinal):raise LearningConflict('Ідентифікатор спроби вже використано')
            return self.result(conn,prior)
        existing=conn.execute('SELECT * FROM learning_attempt WHERE run_id=%s AND question_id=%s',(submission.run_id,submission.question_id)).fetchone()
        if existing:
            if existing['selected_ordinal']!=submission.selected_ordinal:raise LearningConflict('Відповідь у цьому проходженні вже збережена')
            return self.result(conn,existing)
        if run['mode']=='exam':
            exam=settle_exam(conn,run,now=exam_recorded_at)
            if exam and exam['status']!='active':return ExamClosed('Іспит уже завершено')
        if run['finished_at']:raise LearningConflict('Проходження вже завершене')
        if not conn.execute('SELECT 1 FROM learning_run_question WHERE run_id=%s AND question_id=%s',(submission.run_id,submission.question_id)).fetchone():raise QuestionNotFound()
        options=conn.execute(f'''SELECT o.ordinal,o.body,o.is_correct FROM {question_view(mode)} q JOIN {option_view(mode)} o ON o.question_id=q.id
             WHERE q.id=%s AND question_matches_categories(q.id,%s::text[]) ORDER BY o.ordinal''',(submission.question_id,run['category_codes'])).fetchall()
        if not options:raise QuestionNotFound()
        if submission.selected_ordinal not in {o['ordinal'] for o in options}:raise InvalidOption()
        correct=[o for o in options if o['is_correct']]
        if len(correct)!=1:raise RuntimeError('Invalid answer cardinality')
        accepted_at=practice_recorded_at if mode=='practice' else None
        if run['mode']=='exam':
            accepted_at=exam_recorded_at or conn.execute('SELECT clock_timestamp() AS now').fetchone()['now']
            exam=settle_exam(conn,run,now=accepted_at)
            if exam and exam['status']!='active':return ExamClosed('Час іспиту завершився')
        attempt=conn.execute('''INSERT INTO learning_attempt(profile_id,attempt_id,run_id,question_id,selected_ordinal,correct_ordinal,elapsed_ms,answered_at)
            VALUES(%s,%s,%s,%s,%s,%s,%s,coalesce(%s,clock_timestamp())) RETURNING *''',(profile,submission.attempt_id,submission.run_id,submission.question_id,submission.selected_ordinal,correct[0]['ordinal'],None if self.accounts_enabled else submission.elapsed_ms,accepted_at)).fetchone()
        if self.accounts_enabled:
            from .rating import award_question
            award_question(conn,profile,run,attempt)
        if run['mode']=='exam':settle_exam(conn,run,now=accepted_at)
        return self.result(conn,attempt)


    def finish(self,profile,identity,*,review_allowed=True):
        review=None
        with self.pool.connection() as conn,conn.transaction():
            conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,))
            run=conn.execute('SELECT * FROM learning_run WHERE id=%s AND profile_id=%s FOR UPDATE',(identity,profile)).fetchone()
            if not run:raise RunNotFound()
            self.guard_pilot_run(conn,identity)
            if run['mode']=='practice' and not run['finished_at']:
                self.guard_active_review(conn,profile,identity,review_allowed)
            exam=settle_exam(conn,run,voluntary=True) if run['mode']=='exam' else None
            if exam is None:
                if self.accounts_enabled:
                    from .personal_review import finish_review
                    review=finish_review(conn,profile,identity)
                conn.execute('UPDATE learning_run SET finished_at=coalesce(finished_at,clock_timestamp()) WHERE id=%s',(identity,))
            if exam is None and self.accounts_enabled:
                from .rating import award_topic
                award_topic(conn,run)
        return {'finished':True,**({'review':review} if review else {})}

    def bookmark(self,profile,question_id,saved,categories,mode):
        with self.pool.connection() as conn,conn.transaction():
            conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,))
            if not conn.execute(f'SELECT 1 FROM {question_view(mode)} q JOIN bank_release r ON r.id=q.release_id WHERE q.id=%s AND r.edition=%s AND question_matches_categories(q.id,%s::text[])',(question_id,self.edition,list(categories))).fetchone():raise QuestionNotFound()
            if saved:conn.execute('INSERT INTO learning_bookmark(profile_id,question_id) VALUES(%s,%s) ON CONFLICT DO NOTHING',(profile,question_id))
            else:conn.execute('DELETE FROM learning_bookmark WHERE profile_id=%s AND question_id=%s',(profile,question_id))
        return {'question_id':question_id,'bookmarked':saved}

    def history(self,profile,page,page_size,categories,mode):
        # Filter the indexed history first; computing statistics for the whole
        # question bank here can exceed the request timeout on longer histories.
        prefix=f"""WITH visible_questions AS MATERIALIZED (
            SELECT id,source_key,topic_id,release_id FROM {question_view(mode)}),
            category_questions AS MATERIALIZED (
            SELECT DISTINCT question_id FROM practice_question_category WHERE category_code=ANY(%s::text[])) """
        scoped="""FROM learning_attempt a JOIN visible_questions q ON q.id=a.question_id
            JOIN bank_release b ON b.id=q.release_id JOIN topic_category_scope s ON s.topic_id=q.topic_id
            JOIN source_document d ON d.id=s.source_document_id AND d.release_id=q.release_id AND d.kind='questions'
            WHERE a.profile_id=%s AND b.edition=%s AND NOT EXISTS (SELECT 1 FROM study_pilot_run p WHERE p.run_id=a.run_id)
            AND (s.scope='common' OR
                (s.scope='specific' AND q.id IN (SELECT question_id FROM category_questions)))"""
        args=(list(categories),profile,self.edition)
        with self.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            total=conn.execute(prefix+'SELECT count(*) AS n '+scoped,args).fetchone()['n']
            items=conn.execute(prefix+'SELECT a.run_id,a.attempt_id,a.question_id,q.source_key,a.selected_ordinal,a.is_correct,a.answered_at,'
                '(SELECT run_type FROM learning_run WHERE id=a.run_id) AS run_type,'
                '(SELECT mode FROM learning_run WHERE id=a.run_id) AS mode '+scoped+
                ' ORDER BY a.answered_at DESC,a.id DESC LIMIT %s OFFSET %s',args+(page_size,(page-1)*page_size)).fetchall()
        return {'items':items,'total':total,'page':page,'page_size':page_size}
