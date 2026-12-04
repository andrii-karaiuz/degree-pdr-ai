"""Time-bounded, explainable learner state for the existing review planner."""
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
from itertools import groupby
from statistics import median, quantiles

from .adaptive_review import block_knowledge
from .analytics_consent import active, consent_row, interaction_policy
from .study_protocol import research_scope


VERSION='review-learning-state-v1'
WINDOW=90
MIN_COMPARABLE=5
MIN_ACTIVE_MS=1000
ACTIVE_RATIO=(3,4)
TEXT_BAND_SIZE=200
RECURRENCE_MINIMUM=2
GUIDED_IMAGE_THRESHOLD=4
OPTIONAL_CONTEXT=('wall_time','backwards','image_zoom','mouse','theory_video')


def question_history(conn, owner, ids, cutoff, *, pilot=False):
    rows=conn.execute(f'''WITH recent AS (
        SELECT a.question_id,a.is_correct,a.answered_at,a.id,p.id IS NOT NULL AS review,
            row_number() OVER(PARTITION BY a.question_id ORDER BY a.answered_at DESC,a.id DESC) AS recency
        FROM learning_attempt a LEFT JOIN review_plan p ON p.run_id=a.run_id AND p.account_id=a.profile_id
        WHERE a.profile_id=%s AND a.question_id=ANY(%s) AND a.answered_at<%s
          AND a.answered_at>=%s
          AND {research_scope(pilot,run='a.run_id')}
    )
    SELECT question_id,count(*) AS attempts,count(*) FILTER(WHERE NOT is_correct) AS errors,
        greatest(count(*) FILTER(WHERE NOT is_correct)-1,0) AS repeated_errors,
        avg(is_correct::int) FILTER(WHERE recency<=5)::float8 AS recent_accuracy,
        max(answered_at) FILTER(WHERE review) AS last_review,
        (array_agg(is_correct ORDER BY recency) FILTER(WHERE recency<=5)) AS outcomes
    FROM recent GROUP BY question_id''',(owner,list(ids),cutoff,cutoff-timedelta(days=WINDOW)))
    return {row['question_id']:row for row in rows}


def scope_state(conn,owner,cutoff,*,pilot=False):
    result=conn.execute(f"""WITH past AS (
        SELECT count(DISTINCT question_id) AS questions,
            count(DISTINCT ((answered_at AT TIME ZONE 'Europe/Kyiv')-interval '2 hours')::date) AS days
        FROM learning_attempt WHERE profile_id=%s AND answered_at<%s AND answered_at>=%s
          AND {research_scope(pilot,run='learning_attempt.run_id')}
    ), lessons AS (
        SELECT l.id,count(a.id) AS answers,count(a.id) FILTER(WHERE a.is_correct) AS correct,l.completed_at
        FROM review_lesson l JOIN review_plan p ON p.lesson_id=l.id
        LEFT JOIN learning_attempt a ON a.run_id=p.run_id AND a.profile_id=l.account_id AND a.answered_at<%s
        WHERE l.account_id=%s AND l.completed_at<%s AND l.completed_at>=%s
          AND {research_scope(pilot,lesson='l.id')}
        GROUP BY l.id ORDER BY l.completed_at DESC,l.id LIMIT 6
    )
    SELECT past.*,coalesce((SELECT jsonb_agg(jsonb_build_object('answers',answers,'correct',correct)
        ORDER BY completed_at DESC,id) FROM lessons),'[]'::jsonb) AS recent_lessons FROM past""",
        (owner,cutoff,cutoff-timedelta(days=WINDOW),cutoff,owner,cutoff,cutoff-timedelta(days=WINDOW))).fetchone()
    lessons=[row['correct']/row['answers'] for row in result.pop('recent_lessons') if row['answers']]
    sufficient=result['questions']>=30 or (result['questions']>=12 and result['days']>=2)
    trend='insufficient'
    if len(lessons)>=4:
        difference=median(lessons[:2])-median(lessons[2:4])
        trend='improving' if difference>=.10 else 'declining' if difference<=-.10 else 'steady'
    stable=sufficient and result['questions']>=30 and result['days']>=4 and trend in ('improving','steady')
    confidence='stable' if stable else 'mixed' if trend=='declining' and sufficient else 'sufficient' if sufficient else 'insufficient'
    return {**result,'confidence':confidence,'completed_sample':len(lessons),'trend':trend}


def rule_state(history,reviews,questions):
    result=block_knowledge(history,reviews)
    linked={key for key in (row['id'] for row in history) if key in questions}
    repeated=sum(questions[key]['repeated_errors'] for key in linked)
    recent=[questions[key]['recent_accuracy'] for key in linked]
    confidence=('stable' if result['state']=='confident' else 'sufficient' if result['state']=='difficult'
                else 'insufficient' if result['observed']<4 else 'mixed')
    return {**result,'confidence':confidence,'repeated_events':repeated,
            'recent_accuracy':round(sum(recent)/len(recent),3) if recent else None}


def consent_for_review(conn,owner,settings,cutoff,*,pilot=False):
    from .learning_interactions import capture_state
    if pilot:
        from .study_pilot import behavior_policy
        approved=behavior_policy(settings)
    else:
        approved=interaction_policy(settings)
    if not settings.behavior_review_enabled or not approved:
        return 'disabled',None,None
    _,grant=capture_state(conn,owner,settings)
    if not active(grant,approved) or grant['granted_at']>=cutoff:
        return 'not_authorized',None,None
    return 'available',approved,grant['granted_at']


def behavior_visits(conn,owner,approved,grant,cutoff,*,pilot=False):
    """One record per completed run/question known before the decision."""
    # The reviewed bank is a complex view. Read it once so a nested-loop plan
    # cannot repeat its validation for every observed question on Azure.
    return conn.execute(f'''WITH questions AS MATERIALIZED (
        SELECT id,body FROM practice_question
    ), visits AS (
        SELECT r.id AS run_id,e.question_id,a.id AS attempt_row,a.is_correct,a.answered_at,
            count(*) FILTER(WHERE e.kind='view' AND (a.id IS NULL OR e.observed_at<=a.answered_at)) AS views,
            count(*) FILTER(WHERE e.kind='leave' AND (a.id IS NULL OR e.observed_at<=a.answered_at)) AS interruptions,
            sum(e.active_ms) FILTER(WHERE e.observed_at<=a.answered_at) AS active_ms,
            sum(e.wall_ms) FILTER(WHERE e.observed_at<=a.answered_at) AS wall_ms,
            bool_or(e.kind='move' AND (a.id IS NULL OR e.observed_at+interval '1 second'<a.answered_at)) AS skipped,
            bool_or(e.kind='explanation' AND e.observed_at>=a.answered_at) AS explanation,
            min(e.expires_at) AS expires_at
        FROM learning_interaction e JOIN learning_run r ON r.id=e.run_id AND r.profile_id=e.account_id
        LEFT JOIN learning_attempt a ON a.run_id=r.id AND a.profile_id=r.profile_id
            AND a.question_id=e.question_id AND a.answered_at<%s
        WHERE e.account_id=%s AND e.policy_version=%s AND e.version=1 AND r.mode='practice' AND e.learning_stage IS NULL
            AND r.started_at>=%s AND r.finished_at<%s
            AND e.observed_at>=%s AND e.observed_at<%s AND e.received_at<%s AND e.expires_at>now()
            AND e.observed_at>=r.started_at AND e.received_at>=e.observed_at-interval '5 seconds'
            AND {research_scope(pilot,run='r.id')}
        GROUP BY r.id,e.question_id,a.id,a.is_correct,a.answered_at
    )
    SELECT v.*,EXISTS(SELECT 1 FROM question_media WHERE question_id=v.question_id) AS illustrated,
        (SELECT count(*) FROM practice_answer_option WHERE question_id=q.id) AS options,
        char_length(q.body)+coalesce((SELECT sum(char_length(body)) FROM practice_answer_option
            WHERE question_id=q.id),0) AS text_length
    FROM visits v JOIN questions q ON q.id=v.question_id
    ORDER BY v.question_id,v.answered_at NULLS LAST,v.run_id''',
    (cutoff,owner,approved['version'],grant,cutoff,max(grant,cutoff-timedelta(days=WINDOW)),cutoff,cutoff)).fetchall()


def behavior_context(visits, concepts, *, audit=None):
    """Evaluate optional context without changing mastery or scheduling evidence."""
    comparable=defaultdict(dict)
    timed=[]
    for visit in visits:
        wall,active_ms=visit['wall_ms'],visit['active_ms']
        # Interrupted and multi-visit measurements can be incomplete. Even
        # a valid foreground measurement is a conservative checkpoint sum.
        if (visit['views']!=1 or visit['interruptions'] or wall is None or active_ms is None or active_ms<MIN_ACTIVE_MS
                or active_ms*ACTIVE_RATIO[1]<wall*ACTIVE_RATIO[0]):
            continue
        band=(visit['illustrated'],visit['options'],visit['text_length']//TEXT_BAND_SIZE)
        timed.append((visit,band))
        if visit['is_correct']:
            comparable[band][visit['question_id']]=active_ms
    by_question=defaultdict(list)
    for visit in visits:
        by_question[visit['question_id']].append(visit)
    slow=defaultdict(list)
    for visit,band in timed:
        if visit['is_correct'] is not False:
            continue
        reference=[value for key,value in comparable[band].items() if key!=visit['question_id']]
        threshold=None
        if len(reference)>=MIN_COMPARABLE:
            first,_,third=quantiles(reference,n=4,method='inclusive')
            threshold=third+(third-first)
            if visit['active_ms']>threshold:
                slow[visit['question_id']].append(visit)
        if audit is not None:
            audit['incorrect_timing'].append({'run_id':visit['run_id'],'question_id':visit['question_id'],
                'active_ms':visit['active_ms'],'wall_ms':visit['wall_ms'],'band':band,
                'reference_active_ms':reference,'threshold_ms':threshold,
                'exceeds_threshold':threshold is not None and visit['active_ms']>threshold})

    def recurring(rows):
        return (len({row['run_id'] for row in rows})>=RECURRENCE_MINIMUM
                and len({row['question_id'] for row in rows})>=RECURRENCE_MINIMUM)

    result={}
    for rule,ids in concepts.items():
        relevant=[visit for key in ids for visit in by_question[key]]
        if not relevant:
            continue
        flags=[]
        if recurring([visit for key in ids for visit in slow[key]]):
            flags.append('slow_wrong')
        if recurring([row for row in relevant if row['views'] and row['skipped']]):
            flags.append('repeated_skips')
        if recurring([row for row in relevant if row['is_correct'] is False and row['explanation']]):
            flags.append('explanations_after_errors')
        result[rule]={'flags':flags,'observations':len(relevant),
            'valid_timing':sum(visit['question_id'] in ids for visit,_ in timed)}
    if audit is not None:
        audit.update(valid_timing=len(timed),observations=len(visits))
    return result


def assess_behavior(conn,owner,settings,cutoff,concepts,*,pilot=False):
    status,approved,grant=consent_for_review(conn,owner,settings,cutoff,pilot=pilot)
    if not approved:
        return status,{},None,None
    visits=behavior_visits(conn,owner,approved,grant,cutoff,pilot=pilot)
    context=behavior_context(visits,concepts)
    return ('available' if context else 'insufficient_samples'),context,(
        min(row['expires_at'] for row in visits).isoformat() if context else None),grant


def retained_behavior(decision, scope, now, granted_at=None):
    detail=(decision or {}).get('behavior')
    if (scope=='available' and detail and granted_at and datetime.fromisoformat(detail['grant'])==granted_at
            and datetime.fromisoformat(detail['expires_at'])>now):
        return detail
    return None


def apply_behavior(stages,status,context,expires,grant,facts):
    """Only confirmed difficulty can use optional evidence. Keep whole families together."""
    if not context:
        return stages
    annotated=[]
    for stage in stages:
        decision=stage.decision
        coverage={key:context[key] for key in decision['coaching']['rules'] if key in context}
        supported={key:item for key,item in coverage.items() if decision['coaching']['rules'][key]['state']=='difficult'}
        priority=any(set(item['flags']) & {'slow_wrong','repeated_skips'} for item in supported.values())
        gallery=sum(facts.get(rule,{}).get('images',0) for rule in decision['curriculum']['rules'])
        guided=gallery>GUIDED_IMAGE_THRESHOLD and any('explanations_after_errors' in item['flags'] for item in supported.values())
        behavior={'mode':'expert_behavior','status':status,'grant':grant.isoformat(),'expires_at':expires,'rules':coverage,
                  'priority_supported':priority,'guided_theory':guided,'priority_changed':False}
        annotated.append(replace(stage,decision={**decision,'behavior':behavior}) if coverage else stage)

    def family(stage):
        relation=stage.decision['curriculum'].get('family')
        return tuple(relation['rules']) if relation else (stage.block_id,)

    cohorts=[list(group) for _,group in groupby(annotated,key=family)]
    def band(cohort):
        head=cohort[0]
        detail=head.decision
        return (detail['coaching']['state']=='difficult',-sum(len(stage.mistake_ids) for stage in cohort),
                detail['learning_state']['due_on'])

    final=[]
    for rank,rows in groupby(cohorts,key=band):
        original=list(rows)
        ordered=sorted(original,key=lambda items:not any(stage.decision.get('behavior',{}).get('priority_supported')
            for stage in items)) if rank[0] else original
        positions={id(cohort):index for index,cohort in enumerate(original)}
        for index,cohort in enumerate(ordered):
            for stage in cohort:
                if index<positions[id(cohort)] and (behavior:=stage.decision.get('behavior')) and behavior['priority_supported']:
                    stage=replace(stage,decision={**stage.decision,'behavior':{**behavior,'priority_changed':True}})
                final.append(stage)
    return final
