"""Server-owned, category-specific timed training exams with durable snapshots."""
import hashlib,json,math,secrets
from uuid import uuid4
from datetime import timedelta
from .categories import VehicleCategory
from .exam_groups import group_for_topic,QUOTAS,MAPPING_VERSION
from .exam_state import settle_exam
from .learning import LearningConflict,RunNotFound


class ExamStore:
    def __init__(self,learning):self.learning=learning;self.pool=learning.pool

    def catalogue(self,conn):
        # Equivalent verified category evidence to question_matches_categories,
        # evaluated once instead of reopening the bank view for every question.
        return conn.execute('''SELECT t.code,t.title,q.id,q.release_id,s.scope,
            ARRAY(SELECT category_code FROM question_category c WHERE c.question_id=q.id) AS categories
            FROM active_question q JOIN topic t ON t.id=q.topic_id JOIN bank_release r ON r.id=q.release_id
            JOIN topic_category_scope s ON s.topic_id=q.topic_id
            JOIN source_document d ON d.id=s.source_document_id AND d.release_id=q.release_id AND d.kind='questions'
            WHERE r.edition=%s AND s.scope IN ('common','specific') ORDER BY q.id''',(self.learning.edition,)).fetchall()

    def pools(self,conn,category,catalogue=None):
        topics=catalogue if catalogue is not None else self.catalogue(conn)
        groups={g:[] for g in QUOTAS};unknown=[]
        for row in topics:
            if row['scope']!='common' and category not in row['categories']:continue
            group=group_for_topic(row['code'],row['title'])
            if group:groups[group].append(row)
            else:unknown.append(row['id'])
        return groups,unknown

    def options(self):
        with self.pool.connection() as conn:
            categories=[];catalogue=self.catalogue(conn)
            for category in VehicleCategory:
                groups,unknown=self.pools(conn,category.value,catalogue)
                categories.append({'code':category.value,'groups':{g:len(v) for g,v in groups.items()},'unassigned':len(unknown),
                                   'available':all(len(groups[g])>=count for g,count in QUOTAS.items())})
        return {'categories':categories,'quotas':QUOTAS,'duration_seconds':1200,'maximum_errors':2,
                'mapping_version':MAPPING_VERSION,'official_classifier_verified':False,
                'notice':'Тренувальний іспит. Добір за тематичними блоками PDF не гарантує точного алгоритму ГСЦ МВС; змішані блоки виключено.'}

    def start(self,profile,submission):
        digest=hashlib.sha256(json.dumps({'kind':'timed-exam-v1','category':submission.category.value,'request_id':str(submission.request_id)},sort_keys=True).encode()).hexdigest()
        with self.pool.connection() as conn,conn.transaction():
            conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,))
            self.learning.ensure_request_not_cleared(conn,profile,submission.request_id)
            old=conn.execute('SELECT r.id,r.request_sha256,e.category_code FROM learning_run r LEFT JOIN exam_attempt e ON e.run_id=r.id WHERE r.profile_id=%s AND r.request_id=%s',(profile,submission.request_id)).fetchone()
            if old:
                if old['request_sha256']!=digest or old['category_code']!=submission.category.value:raise LearningConflict('Ключ початку вже використано з іншими налаштуваннями')
                identity=old['id']
            else:
                existing=conn.execute("SELECT r.* FROM learning_run r JOIN exam_attempt e ON e.run_id=r.id WHERE e.profile_id=%s AND e.status='active' FOR UPDATE OF r",(profile,)).fetchone()
                if existing and settle_exam(conn,existing)['status']=='active':raise LearningConflict('Відновіть або завершіть поточний іспит')
                chosen=self.choose(conn,submission.category.value)
                identity=self.create_in(conn,profile,submission.request_id,digest,submission.category.value,chosen)
        return self.get(profile,identity)

    def choose(self,conn,category,catalogue=None):
        groups,_=self.pools(conn,category,catalogue)
        if any(len(groups[g])<count for g,count in QUOTAS.items()):
            raise LearningConflict('Недостатньо запитань із підтверджених тематичних блоків для цієї категорії')
        random=secrets.SystemRandom()
        chosen=[q for group,count in QUOTAS.items() for q in random.sample(groups[group],count)]
        random.shuffle(chosen)
        if len(chosen)!=20 or len({r['id'] for r in chosen})!=20:
            raise RuntimeError('Invalid exam cardinality')
        return chosen

    def create_in(self,conn,profile,request_id,digest,category,chosen,*,started_at=None):
        identity=uuid4()
        conn.execute('''INSERT INTO learning_run(id,profile_id,request_id,request_sha256,release_id,mode,category_codes,selection_filter,run_type,analytics_origin,started_at)
            VALUES(%s,%s,%s,%s,%s,'exam',%s,'all','standard',CASE WHEN EXISTS(
                SELECT 1 FROM study_pilot_participant p WHERE p.account_id=%s) THEN 'test' ELSE %s END,coalesce(%s,now()))''',
            (identity,profile,request_id,digest,chosen[0]['release_id'],[category],profile,self.learning.analytics_origin,started_at))
        for pos,row in enumerate(chosen,1):
            conn.execute('INSERT INTO learning_run_question(run_id,position,question_id) VALUES(%s,%s,%s)',(identity,pos,row['id']))
        conn.execute("INSERT INTO exam_attempt(run_id,profile_id,category_code,deadline_at,mapping_version) SELECT id,profile_id,%s,started_at+interval '20 minutes',%s FROM learning_run WHERE id=%s",(category,MAPPING_VERSION,identity))
        return identity

    def get(self,profile,identity,*,finish=False):
        with self.pool.connection() as conn,conn.transaction():
            conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,))
            run=conn.execute('SELECT r.* FROM learning_run r JOIN exam_attempt e ON e.run_id=r.id WHERE r.id=%s AND r.profile_id=%s FOR UPDATE OF r',(identity,profile)).fetchone()
            if not run:raise RunNotFound()
            exam=settle_exam(conn,run,voluntary=finish)
            raw=self.learning.run_record(conn,profile,identity)
            now=conn.execute('SELECT clock_timestamp() AS now').fetchone()['now']
        payload=self.learning.public_run(raw)
        return {**payload,'exam':{**{k:v for k,v in exam.items() if k not in {'profile_id'}},'server_now':now,
                    'remaining_seconds':max(0,math.ceil((exam['deadline_at']-now).total_seconds())) if exam['status']=='active' else 0,
                    'official_classifier_verified':False}}

    def current(self,profile):
        with self.pool.connection() as conn:
            row=conn.execute("SELECT run_id FROM exam_attempt WHERE profile_id=%s AND status='active'",(profile,)).fetchone()
        return self.get(profile,row['run_id']) if row else None

    def history(self,profile):
        with self.pool.connection() as conn:
            rows=conn.execute('SELECT e.run_id,e.category_code,e.status,e.finish_reason,e.correct_count,e.incorrect_count,e.unanswered_count,e.elapsed_seconds,r.started_at,e.ended_at FROM exam_attempt e JOIN learning_run r ON r.id=e.run_id WHERE e.profile_id=%s ORDER BY r.started_at DESC LIMIT 50',(profile,)).fetchall()
        return rows

    def expire_due(self):
        with self.pool.connection() as conn:
            due=conn.execute("SELECT run_id,profile_id FROM exam_attempt WHERE status='active' AND deadline_at<=clock_timestamp() ORDER BY deadline_at LIMIT 25").fetchall()
        for row in due:
            with self.pool.connection() as conn,conn.transaction():
                if not conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE SKIP LOCKED',(row['profile_id'],)).fetchone():continue
                run=conn.execute('SELECT * FROM learning_run WHERE id=%s FOR UPDATE',(row['run_id'],)).fetchone()
                if run:settle_exam(conn,run)
