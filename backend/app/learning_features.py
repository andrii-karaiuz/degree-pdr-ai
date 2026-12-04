"""Prospective ML features and a consent-scoped, pseudonymous research projection."""
from hashlib import sha256
import hmac

from .analytics_consent import interaction_policy, research_policy

VERSION = 'learning-features-v1'
SOURCES = {
    'prior_attempts': 'learning_attempt before session start',
    'prior_accuracy': 'learning_attempt before session start',
    'prior_repeated_errors': 'learning_attempt before session start',
    'prior_topic_accuracy': 'learning_attempt and learning_question_ref before session start',
    'prior_active_ms': 'learning_interaction sample v1 before session start',
    'prior_skips': 'learning_interaction move v1 before session start',
    'prior_returns': 'learning_interaction view v1 before session start',
    'prior_explanations': 'learning_interaction explanation v1 before session start',
    'prior_images': 'learning_interaction image v1 before session start',
    'prior_mouse_switches': 'learning_interaction sample v1 before session start',
}


def example(row,secret,study):
    subject=hmac.new(secret.encode(),f"{study}:{row['account_id']}".encode(),sha256).hexdigest()
    features={key:row[key] for key in SOURCES}
    return {'format_version':VERSION,'study_version':study,'subject':subject,
            'sequence':row['sequence'],'question_id':row['question_id'],'topic_id':row['topic_id'],
            'outcome_correct':row['is_correct'],
            'features':{key:{'value':value,'available':value is not None,'source':SOURCES[key]}
                        for key,value in features.items()}}


def export_examples(conn,settings):
    options=research_policy(settings)
    approved=interaction_policy(settings)
    if not options or not approved:
        raise ValueError('Current interaction and research policies and a separate pseudonymization key are required')
    # Only prospective events from explicitly marked real learner runs are
    # eligible. Features use a conservative cutoff at the next run's start.
    rows=conn.execute('''WITH eligible AS (
        SELECT a.id AS account_id,g.granted_at AS interaction_grant,c.granted_at AS research_grant
        FROM learner_account a JOIN analytics_consent g ON g.account_id=a.id
        JOIN learning_research_consent c ON c.account_id=a.id
        WHERE a.deleted_at IS NULL AND NOT a.is_test AND g.granted AND g.policy_version=%s AND c.version=%s
    ), targets AS (
        SELECT a.profile_id AS account_id,a.id,a.question_id,q.topic_id,a.is_correct,r.started_at,
            e.research_grant,e.interaction_grant,
            row_number() OVER(PARTITION BY a.profile_id ORDER BY r.started_at,a.answered_at,a.id) AS sequence
        FROM eligible e JOIN learning_run r ON r.profile_id=e.account_id AND r.analytics_origin='learner'
        JOIN learning_attempt a ON a.run_id=r.id AND a.profile_id=r.profile_id
        JOIN learning_question_ref q ON q.question_id=a.question_id
        WHERE r.started_at>=greatest(e.interaction_grant,e.research_grant)
    )
    SELECT t.*,
        h.attempts AS prior_attempts,h.accuracy AS prior_accuracy,greatest(h.errors-1,0) AS prior_repeated_errors,
        h.topic_accuracy AS prior_topic_accuracy,b.active_ms AS prior_active_ms,b.skips AS prior_skips,
        b.revisits AS prior_returns,b.explanations AS prior_explanations,b.images AS prior_images,b.switches AS prior_mouse_switches
    FROM targets t
    CROSS JOIN LATERAL (SELECT count(*) FILTER(WHERE a.question_id=t.question_id) AS attempts,
        (avg(a.is_correct::int) FILTER(WHERE a.question_id=t.question_id))::float8 AS accuracy,
        count(*) FILTER(WHERE a.question_id=t.question_id AND NOT a.is_correct) AS errors,
        avg(a.is_correct::int)::float8 AS topic_accuracy
        FROM learning_attempt a
        JOIN learning_run r ON r.id=a.run_id AND r.analytics_origin='learner' AND r.started_at>=t.research_grant
        JOIN learning_question_ref q ON q.question_id=a.question_id AND q.topic_id=t.topic_id
        WHERE a.profile_id=t.account_id AND a.answered_at<t.started_at) h
    CROSS JOIN LATERAL (SELECT round(avg(s.active_ms))::bigint AS active_ms,
        CASE WHEN sum(s.views)>0 THEN sum(s.skips)::bigint END AS skips,
        CASE WHEN sum(s.views)>0 THEN sum(greatest(s.views-1,0))::bigint END AS revisits,
        CASE WHEN sum(s.views)>0 THEN sum(s.explanations)::bigint END AS explanations,
        CASE WHEN sum(s.views)>0 THEN sum(s.images)::bigint END AS images,
        CASE WHEN bool_or(s.mouse_supported) THEN coalesce(sum(s.switches),0)::bigint END AS switches
        FROM (
            SELECT sum(e.active_ms) AS active_ms,count(*) FILTER(WHERE e.kind='view') AS views,
                count(*) FILTER(WHERE e.kind='move' AND (p.id IS NULL OR p.answered_at>e.observed_at)) AS skips,
                count(*) FILTER(WHERE e.kind='explanation') AS explanations,count(*) FILTER(WHERE e.kind='image') AS images,
                bool_or(e.mouse_supported) AS mouse_supported,sum(e.switches) AS switches
            FROM learning_interaction e JOIN learning_run r ON r.id=e.run_id AND r.analytics_origin='learner'
            LEFT JOIN learning_attempt p ON p.run_id=e.run_id AND p.question_id=e.question_id AND p.answered_at<t.started_at
            WHERE e.account_id=t.account_id AND e.question_id=t.question_id AND e.policy_version=%s
                AND r.started_at>=greatest(t.research_grant,t.interaction_grant)
                AND e.observed_at<t.started_at AND e.received_at<t.started_at AND e.expires_at>now()
                AND r.finished_at<t.started_at GROUP BY e.run_id
        ) s) b
    ORDER BY t.account_id,t.sequence''',
        (approved['version'],options['version'],approved['version']))
    for row in rows:
        yield example(row,settings.learning_research_secret.get_secret_value(),options['version'])
