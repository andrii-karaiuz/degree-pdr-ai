"""Read-only projections over learning history and optional interaction events."""
from fastapi import HTTPException

from .personal_review import current_links

PAGE_SIZE = 20
MODE = """CASE WHEN r.mode='exam' THEN 'exam' WHEN p.id IS NOT NULL THEN 'adaptive'
    WHEN r.study_source IS NOT NULL THEN r.study_source WHEN r.run_type<>'standard' THEN r.run_type
    WHEN r.selection_filter IN ('mistakes','saved') THEN r.selection_filter ELSE 'practice' END"""

METRICS = """observed AS (
    SELECT e.run_id,e.question_id,count(*) FILTER(WHERE kind='view') AS views,
        bool_or(mouse_supported) AS mouse_supported,sum(e.wall_ms) AS wall_ms,sum(e.active_ms) AS active_ms,
        count(*) FILTER(WHERE kind='explanation') AS explanations,sum(e.explanation_ms) AS explanation_ms,
        count(*) FILTER(WHERE kind='image') AS images,sum(e.image_ms) AS image_ms,
        array_agg(DISTINCT media.ordinal ORDER BY media.ordinal) FILTER(WHERE media.ordinal IS NOT NULL) AS image_ordinals,
        count(*) FILTER(WHERE kind='theory') AS theory_opens,count(*) FILTER(WHERE kind='leave') AS interruptions,
        count(*) FILTER(WHERE kind='move') AS navigations,
        count(*) FILTER(WHERE kind='move' AND (a.id IS NULL OR a.answered_at>e.observed_at)) AS skips,
        min(e.observed_at) FILTER(WHERE kind='move' AND (a.id IS NULL OR a.answered_at>e.observed_at)) AS first_skip,
        max(e.observed_at) FILTER(WHERE kind='view') AS last_view,
        count(*) FILTER(WHERE kind='move' AND d.position<q.position) AS backwards,
        sum(e.hover_ms) AS hover_ms,sum(e.hovers) AS hovers,sum(e.switches) AS switches,sum(e.hover_returns) AS hover_returns
    FROM learning_interaction e
    JOIN learning_run_question q ON q.run_id=e.run_id AND q.question_id=e.question_id
    LEFT JOIN learning_run_question d ON d.run_id=e.run_id AND d.question_id=e.destination_id
    LEFT JOIN learning_attempt a ON a.run_id=e.run_id AND a.question_id=e.question_id
    LEFT JOIN LATERAL (SELECT ordinal FROM question_media
        WHERE question_id=e.question_id AND media_id=e.image_media_id ORDER BY ordinal LIMIT 1) media ON true
    WHERE e.account_id=%(owner)s AND e.expires_at>now()
        AND (%(run)s::uuid IS NULL OR e.run_id=%(run)s::uuid)
    GROUP BY e.run_id,e.question_id
)"""


def rules(conn):
    result={}
    for link in current_links(conn):
        result.setdefault(link['question_id'],[]).append(link['block_id'])
    return result


def overview(conn,owner,page):
    count=conn.execute('''WITH questions AS (
        SELECT question_id,count(*) AS attempts,count(*) FILTER(WHERE is_correct) AS correct
        FROM learning_attempt WHERE profile_id=%s GROUP BY question_id
    )
    SELECT (SELECT count(*) FROM learning_run WHERE profile_id=%s) AS sessions,
        coalesce(sum(attempts),0)::bigint AS answers,coalesce(sum(correct),0)::bigint AS correct,
        coalesce(sum(greatest(attempts-correct-1,0)),0)::bigint AS repeated_errors FROM questions''',
        (owner,owner)).fetchone()
    optional=conn.execute('WITH '+METRICS+''' SELECT count(*) AS observed_questions,
        count(*) FILTER(WHERE o.views>0) AS viewed_questions,
        count(*) FILTER(WHERE a.id IS NOT NULL AND active_ms IS NOT NULL) AS timed_answers,
        round(avg(active_ms) FILTER(WHERE a.id IS NOT NULL))::bigint AS avg_active_ms,
        round(percentile_cont(0.5) WITHIN GROUP(ORDER BY active_ms)
            FILTER(WHERE a.id IS NOT NULL))::bigint AS median_active_ms,
        sum(skips)::bigint AS skips,sum(backwards)::bigint AS backwards,
        sum(greatest(views-1,0))::bigint AS revisits,sum(explanations)::bigint AS explanations,
        sum(images)::bigint AS images,bool_or(mouse_supported) AS mouse_supported,
        CASE WHEN bool_or(mouse_supported) THEN coalesce(sum(hovers),0)::bigint END AS hovers,
        CASE WHEN bool_or(mouse_supported) THEN coalesce(sum(switches),0)::bigint END AS switches,
        CASE WHEN bool_or(mouse_supported) THEN coalesce(sum(hover_ms),0)::bigint END AS hover_ms,
        CASE WHEN bool_or(mouse_supported) THEN coalesce(sum(hover_returns),0)::bigint END AS hover_returns
        FROM observed o LEFT JOIN learning_attempt a ON a.run_id=o.run_id AND a.question_id=o.question_id''',
        {'owner':owner,'run':None}).fetchone()
    sessions=conn.execute(f'''SELECT r.id,{MODE} AS mode,r.started_at,r.finished_at,t.title AS topic,
        l.algorithm_version,x.finish_reason,(SELECT count(*) FROM learning_run_question q WHERE q.run_id=r.id) AS questions,
        (SELECT count(*) FROM learning_attempt a WHERE a.run_id=r.id) AS answers
        FROM learning_run r LEFT JOIN review_plan p ON p.run_id=r.id LEFT JOIN review_lesson l ON l.id=p.lesson_id
        LEFT JOIN topic t ON t.id=coalesce(r.study_topic_id,r.ranking_topic_id)
        LEFT JOIN exam_attempt x ON x.run_id=r.id
        WHERE r.profile_id=%s ORDER BY r.started_at DESC,r.id DESC LIMIT %s OFFSET %s''',
        (owner,PAGE_SIZE,(page-1)*PAGE_SIZE)).fetchall()
    topics=conn.execute('''SELECT t.id,t.title,count(*) AS answers,count(*) FILTER(WHERE a.is_correct) AS correct
        FROM learning_attempt a JOIN learning_question_ref q ON q.question_id=a.question_id
        JOIN topic t ON t.id=q.topic_id WHERE a.profile_id=%s GROUP BY t.id,t.title ORDER BY t.code''',(owner,)).fetchall()
    mapping=rules(conn)
    pairs=[(qid,rule) for qid,rule_ids in mapping.items() for rule in rule_ids]
    per_rule=conn.execute('''SELECT b.id,p.title,count(*) AS answers,count(*) FILTER(WHERE a.is_correct) AS correct
        FROM unnest(%s::bigint[],%s::bigint[]) AS m(question_id,block_id)
        JOIN regulation_block b ON b.id=m.block_id JOIN review_pilot_block p ON p.block_id=b.id
        JOIN learning_attempt a ON a.profile_id=%s AND a.question_id=m.question_id
        GROUP BY b.id,p.title ORDER BY b.id''',([q for q,_ in pairs],[rule for _,rule in pairs],owner)).fetchall()
    return {'summary':count,'behavior':optional,'sessions':sessions,'topics':topics,'rules':per_rule,
            'page':page,'has_more':page*PAGE_SIZE<count['sessions']}


def session_details(conn,owner,identity,page):
    run=conn.execute(f'''SELECT r.id,{MODE} AS mode,r.started_at,r.finished_at,l.algorithm_version,x.finish_reason,
        (SELECT count(*) FROM learning_run_question q WHERE q.run_id=r.id) AS questions,
        (SELECT count(*) FROM learning_attempt a WHERE a.run_id=r.id) AS answers
        FROM learning_run r LEFT JOIN review_plan p ON p.run_id=r.id LEFT JOIN review_lesson l ON l.id=p.lesson_id
        LEFT JOIN exam_attempt x ON x.run_id=r.id WHERE r.id=%s AND r.profile_id=%s''',(identity,owner)).fetchone()
    if not run:
        raise HTTPException(404,'Навчальну сесію не знайдено')
    rows=conn.execute('WITH '+METRICS+''' SELECT q.position,q.question_id,ref.source_key,ref.topic_id,t.title AS topic,
        a.selected_ordinal,a.is_correct,a.answered_at,history.attempts AS prior_attempts,
        history.errors AS prior_errors,coalesce(history.correct,false) AS was_correct,
        o.views,o.mouse_supported,o.wall_ms,o.active_ms,o.skips,o.backwards,o.navigations,
        greatest(o.views-1,0) AS revisits,o.explanations,o.explanation_ms,o.images,o.image_ms,o.image_ordinals,o.hover_ms,
        CASE WHEN o.mouse_supported THEN coalesce(o.hovers,0) END AS hovers,
        CASE WHEN o.mouse_supported THEN coalesce(o.switches,0) END AS switches,
        CASE WHEN o.mouse_supported THEN coalesce(o.hover_returns,0) END AS hover_returns,
        o.theory_opens,o.interruptions,
        coalesce(o.last_view>o.first_skip,false) AS returned_after_skip,
        EXISTS(SELECT 1 FROM learning_interaction v WHERE v.run_id=q.run_id AND v.question_id=q.question_id
            AND v.kind='view' AND v.expires_at>now() AND v.observed_at>o.first_skip
            AND v.observed_at<=a.answered_at) AS answered_after_skip
        FROM learning_run_question q JOIN learning_question_ref ref ON ref.question_id=q.question_id
        JOIN topic t ON t.id=ref.topic_id LEFT JOIN observed o ON o.run_id=q.run_id AND o.question_id=q.question_id
        LEFT JOIN learning_attempt a ON a.run_id=q.run_id AND a.question_id=q.question_id
        LEFT JOIN LATERAL (SELECT count(*) AS attempts,count(*) FILTER(WHERE NOT h.is_correct) AS errors,
            bool_or(h.is_correct) AS correct FROM learning_attempt h WHERE h.profile_id=%(owner)s
            AND h.question_id=q.question_id AND (h.answered_at,h.id)<(a.answered_at,a.id)
        ) history ON a.id IS NOT NULL
        WHERE q.run_id=%(run)s ORDER BY q.position LIMIT %(limit)s OFFSET %(offset)s''',
        {'owner':owner,'run':identity,'limit':PAGE_SIZE,'offset':(page-1)*PAGE_SIZE}).fetchall()
    mapping=rules(conn)
    for row in rows:
        row['rule_ids']=mapping.get(row['question_id'],[])
    return {**run,'items':rows,'page':page,'has_more':page*PAGE_SIZE<run['questions']}
