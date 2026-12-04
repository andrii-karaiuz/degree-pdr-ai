"""History-based review eligibility and current, source-bound rule links."""
from datetime import timedelta

from .models import VehicleCategory
from .modes import TestMode
from .review_blocks import stage_rules
from .review_evidence import verified_links
from .review_thematic import approved_materials
from .study_protocol import research_scope

INTERVALS=(1,3,7,14,30)


def history_rows(conn,store,owner,categories,section=None,*,diagnostics=False,pilot=False):
    query,args=store.scope(owner,[item.value for item in VehicleCategory] if diagnostics else categories,TestMode.practice,pilot=pilot)
    return conn.execute(query+f''', history AS (
        SELECT q.*,split_part(split_part(q.source_key,':',1),'.',1)::integer AS section_number
        FROM scoped q
    ), locked AS (
        SELECT DISTINCT unnest(p.question_ids) AS question_id FROM review_plan p
        LEFT JOIN review_lesson l ON l.id=p.lesson_id
        WHERE p.account_id=%s AND {research_scope(pilot,lesson='l.id')}
            AND (l.id IS NOT NULL AND l.completed_at IS NULL
            OR l.id IS NULL AND p.run_id IS NOT NULL AND p.completed_at IS NULL)
    )
    SELECT q.id,q.source_key,q.topic_id,q.latest_correct,q.latest_answered_at,q.latest_attempt_row,
        q.attempt_count,q.mistake_count,q.correct_count,q.section_number,
        coalesce(s.title,t.title,current_topic.title) AS section_title,
        ((q.latest_answered_at AT TIME ZONE 'Europe/Kyiv')-interval '2 hours')::date AS latest_study_day,
        schedule.due_on AS saved_due,schedule.attempt_row AS scheduled_attempt,prior.is_correct AS scheduled_correct,
        locked.question_id IS NOT NULL AS reserved,
        CASE WHEN %s THEN cardinality(%s::text[])>0 AND question_matches_categories(q.id,%s::text[])
            ELSE true END AS in_categories
    FROM history q LEFT JOIN topic t ON t.release_id=q.release_id AND t.code=q.section_number::text
    JOIN topic current_topic ON current_topic.id=q.topic_id
    LEFT JOIN regulation_revision r ON r.is_current
    LEFT JOIN regulation_section s ON s.revision_id=r.id AND s.number=q.section_number
    LEFT JOIN review_question_schedule schedule ON schedule.question_id=q.id AND schedule.account_id=%s AND NOT %s
    LEFT JOIN learning_attempt prior ON prior.id=schedule.attempt_row
    LEFT JOIN locked ON locked.question_id=q.id
    WHERE (%s::integer IS NULL OR q.section_number=%s) AND (NOT %s OR q.latest_attempt_row IS NOT NULL)
    ORDER BY q.section_number,q.id''',args+(owner,diagnostics,categories,categories,owner,bool(pilot),section,section,diagnostics)).fetchall()


def due_date(row,legacy):
    answered=row['latest_study_day']
    if answered is None:
        return None
    next_day=answered+timedelta(days=1)
    if row['latest_attempt_row']==row['scheduled_attempt']:
        return max(next_day,row['saved_due'])
    if row['latest_correct'] is False:
        return next_day
    if row['scheduled_correct']:
        return max(next_day,row['saved_due'])
    if row['scheduled_attempt'] is None and legacy is not None:
        return max(next_day,legacy)
    return None


def queue(conn,store,owner,categories,day,section=None,*,diagnostics=False,pilot=False,session_questions=None):
    if not categories and not diagnostics:
        return [],[],False
    rows=history_rows(conn,store,owner,categories,section,diagnostics=diagnostics,pilot=pilot)
    if session_questions is not None:
        rows=[row for row in rows if row['id'] in session_questions]
    by_id={row['id']:row for row in rows}
    answered=[row['id'] for row in rows if row['latest_attempt_row'] is not None]
    legacy={} if pilot else {row['block_id']:row['due_on'] for row in conn.execute(
        'SELECT block_id,due_on FROM review_schedule WHERE account_id=%s',(owner,))}
    candidates=answered if diagnostics else [row['id'] for row in rows if row['latest_correct'] is False
        or row['scheduled_attempt'] is not None]
    reinforcement=session_questions is not None and not candidates
    if reinforcement:
        candidates=answered
    links=verified_links(conn,questions=candidates,blocks=legacy)
    primary={}
    for link in links:
        row=by_id.get(link['question_id'])
        if row:
            primary.setdefault(row['id'],link['block_id'])
    materials, thematic = approved_materials(conn) if candidates else ({}, {})
    groups={}
    details=[]

    def group_key(row, block):
        section = None if session_questions is not None and block is not None else row['section_number']
        return section,block

    for row in rows:
        key=row['id']
        rule=primary.get(key)
        block=rule if rule is not None else thematic.get(key)
        due=due_date(row,legacy.get(rule))
        if session_questions is not None and (row['latest_correct'] is False or reinforcement):
            due=day
        reason=('categories' if not row['in_categories'] else 'active_lesson' if row['reserved'] else
                'no_answer' if row['latest_correct'] is None else ('corrected' if row['mistake_count'] else 'no_schedule') if due is None else
                'not_due' if due>day else 'due_mistake' if row['latest_correct'] is False else 'due_reinforcement')
        if diagnostics:
            details.append({**row,'question_id':key,'block_id':rule,'due_on':due,'due':due is not None and due<=day,
                'stage_type':'thematic' if block in materials else 'theory' if rule else 'questions','reason':reason})
        if reason not in ('due_mistake','due_reinforcement'):
            continue
        group=groups.setdefault(group_key(row,block),{
            'section_number':row['section_number'],'section_title':row['section_title'],
            'block_id':block,'rows':[],'due_on':due,
        })
        if block in materials:
            group['thematic_material']=materials[block]
        group['due_on']=min(group['due_on'],due)
        group['rows'].append({**row,'queue_kind':reason})
    theory={key:group for key,group in groups.items() if group['block_id'] is not None
        and any(row['queue_kind']=='due_mistake' for row in group['rows'])}
    # Controls come from the same verified rule, never from another current
    # mistake, another active lesson, or the fallback topic alone.
    used={row['id'] for group in groups.values() for row in group['rows']}
    rules={block for _,block in theory if block>0}
    control_links=verified_links(conn,blocks=rules) if rules and not diagnostics else []
    if theory and not diagnostics:
        control_links=[*control_links, *({'question_id':key,'block_id':block}
            for key,block in sorted(thematic.items()) if key not in primary)]
    for link in control_links:
        row=by_id.get(link['question_id'])
        if not row or row['id'] in used or row['reserved'] or row['latest_correct'] is False:
            continue
        group=theory.get(group_key(row,link['block_id']))
        if group is None or not row['in_categories']:
            continue
        used.add(row['id'])
        group['rows'].append({**row,'queue_kind':'control'})
    return list(groups.values()),details,bool(answered)


def schedule_questions(conn,owner,plan,day):
    rows=conn.execute('''SELECT a.id,a.question_id,a.is_correct,s.step FROM learning_attempt a
        LEFT JOIN review_question_schedule s ON s.account_id=a.profile_id AND s.question_id=a.question_id
        WHERE a.profile_id=%s AND a.run_id=%s
        AND NOT EXISTS (SELECT 1 FROM learning_attempt newer WHERE newer.profile_id=a.profile_id
            AND newer.question_id=a.question_id AND (newer.answered_at,newer.id)>(a.answered_at,a.id))''',
        (owner,plan['run_id'])).fetchall()
    dates=[]
    decision=plan['decision'] or {}
    mapping=stage_rules(plan)
    mastery=(decision.get('curriculum') or {}).get('mastery',{})
    progress={}
    if decision.get('strategy')=='adaptive':
        for row in rows:
            progress.setdefault(mapping[row['question_id']],[]).append(row['is_correct'])
    inherited={row['block_id']:row['step'] for row in conn.execute(
        'SELECT block_id,step FROM review_schedule WHERE account_id=%s AND block_id=ANY(%s)',
        (owner,list({value for value in mapping.values() if value is not None})))}
    for row in rows:
        rule=mapping[row['question_id']]
        step=row['step'] if row['step'] is not None else inherited.get(rule,-1)
        answers=progress.get(rule,[])
        strong=mastery.get(str(rule))=='high' and len(answers)>=3 and all(answers)
        step=min(step+(2 if strong else 1),len(INTERVALS)-1) if row['is_correct'] else max(-1,step-1)
        due=day+timedelta(days=INTERVALS[step] if row['is_correct'] else 1)
        conn.execute('''INSERT INTO review_question_schedule(account_id,question_id,attempt_row,due_on,step)
            VALUES(%s,%s,%s,%s,%s) ON CONFLICT(account_id,question_id) DO UPDATE SET
            attempt_row=excluded.attempt_row,due_on=excluded.due_on,step=excluded.step''',
            (owner,row['question_id'],row['id'],due,step))
        dates.append(due)
    return min(dates,default=None)
