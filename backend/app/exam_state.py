"""All terminal decisions use database time while the profile/run are locked."""
from datetime import timedelta


class ExamClosed(Exception):pass


def settle_exam(conn,run,*,voluntary=False,now=None):
    exam=conn.execute('SELECT * FROM exam_attempt WHERE run_id=%s FOR UPDATE',(run['id'],)).fetchone()
    if not exam:return None
    if exam['status']!='active':return exam
    now=now or conn.execute('SELECT clock_timestamp() AS now').fetchone()['now']
    counts=conn.execute('SELECT count(*) AS answered,count(*) FILTER(WHERE is_correct) AS correct,count(*) FILTER(WHERE NOT is_correct) AS errors FROM learning_attempt WHERE run_id=%s',(run['id'],)).fetchone()
    reason='timeout' if now>=exam['deadline_at'] else 'third_error' if counts['errors']>=3 else 'completed' if counts['answered']==20 else 'voluntary' if voluntary else None
    ended=exam['deadline_at'] if reason=='timeout' else now if reason else None
    status='passed' if reason=='completed' and counts['errors']<=2 else 'failed' if reason else 'active'
    elapsed=min(1200,max(0,int(((ended or now)-run['started_at']).total_seconds())))
    exam=conn.execute('''UPDATE exam_attempt SET status=%s,finish_reason=%s,ended_at=%s,
              correct_count=%s,incorrect_count=%s,unanswered_count=%s,elapsed_seconds=%s
              WHERE run_id=%s RETURNING *''',(status,reason,ended,counts['correct'],counts['errors'],20-counts['answered'],elapsed,run['id'])).fetchone()
    if ended:conn.execute('UPDATE learning_run SET finished_at=%s WHERE id=%s',(ended,run['id']))
    if status=='passed':
        from .rating import award_exam
        award_exam(conn,exam)
    return exam
