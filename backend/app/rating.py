"""Server-owned award events. Unique keys arbitrate retries and concurrent requests."""


def award_question(conn,profile,run,attempt):
    if run['analytics_origin']=='test':return
    conn.execute('''INSERT INTO account_rating_event(account_id,kind,subject,points,source_run,earned_at)
        SELECT id,'question',%s,1,%s,%s FROM learner_account WHERE id=%s AND deleted_at IS NULL
        ON CONFLICT DO NOTHING''',(str(attempt['question_id']),run['id'],attempt['answered_at'],profile))


def award_exam(conn,exam):
    if exam['status']!='passed':return
    conn.execute('''INSERT INTO account_rating_event(account_id,kind,subject,points,source_run,earned_at)
        SELECT a.id,'passed_exam',%s,3,r.id,%s FROM learner_account a
        JOIN learning_run r ON r.profile_id=a.id WHERE r.id=%s AND a.deleted_at IS NULL AND r.analytics_origin<>'test'
        ON CONFLICT DO NOTHING''',(str(exam['run_id']),exam['ended_at'],exam['run_id']))


def award_topic(conn,run):
    if not run.get('ranking_topic_id') or not run.get('ranking_topic_questions') or run['analytics_origin']=='test':return
    answers=conn.execute('SELECT question_id,is_correct FROM learning_attempt WHERE run_id=%s',(run['id'],)).fetchall()
    expected=run['ranking_topic_questions']
    if sorted(a['question_id'] for a in answers)!=expected or not all(a['is_correct'] for a in answers):return
    conn.execute('''INSERT INTO account_rating_event(account_id,kind,subject,points,source_run,earned_at,evidence)
        SELECT a.id,'perfect_topic',%s,5,r.id,r.finished_at,jsonb_build_object('question_ids',r.ranking_topic_questions)
        FROM learner_account a JOIN learning_run r ON r.profile_id=a.id
        WHERE r.id=%s AND a.deleted_at IS NULL AND r.finished_at IS NOT NULL ON CONFLICT DO NOTHING''',
        (str(run['ranking_topic_id']),run['id']))
