"""Read-only research projection. Retained observations supplement saved decisions."""
from collections import Counter, defaultdict
from datetime import datetime

from .review_learning_state import (ACTIVE_RATIO, GUIDED_IMAGE_THRESHOLD, MIN_ACTIVE_MS, MIN_COMPARABLE,
                                    RECURRENCE_MINIMUM, TEXT_BAND_SIZE, WINDOW, behavior_context,
                                    behavior_visits, retained_behavior)
from .study_protocol import FIXED_VERSION, VERSION


def release_period(start,finish,release,now,existed=False):
    if not release:
        return 'deployment_unrecorded'
    cutover=release['azure_completed_at']
    if finish and finish<cutover:
        return 'before'
    if existed or start and start<cutover:
        return 'spans_deployment' if (finish or now)>=cutover else 'before'
    return 'after' if start else 'start_unrecorded'


def coverage(answers, events, release, now, review_release=None):
    runs={}
    for answer in answers:
        row=runs.setdefault(answer['run_id'],{key:answer[key] for key in ('alias','topic_code','phase',
            'protocol_version','run_id','started_at','finished_at')})
        if 'questions' not in row:
            row.update(questions=0,answers=0,answers_with_active_time=0,answers_with_elapsed_time=0,
                       version_counts=Counter(),completed_review_version_counts=Counter(),event_counts=Counter())
        row['questions']+=1
        row['answers']+=answer['answered_at'] is not None
        row['answers_with_active_time']+=answer['pre_answer_active_ms'] is not None
        row['answers_with_elapsed_time']+=answer['elapsed_ms'] is not None
    for event in events:
        if row:=runs.get(event['run_id']):
            field='version_counts' if event['learning_stage']=='in_test' else 'completed_review_version_counts'
            row[field][str(event['telemetry_version'])]+=1
            row['event_counts'][event['learning_stage']+':'+event['kind']]+=1
    for row in runs.values():
        row['run_period']=release_period(row['started_at'],row['finished_at'],release,now)
        if row['phase']=='review' and row['protocol_version']==FIXED_VERSION:
            row['review_presentation_period']=release_period(row['started_at'],row['finished_at'],review_release,now)
        row['mixed_in_test_capture_versions']=len(row['version_counts'])>1
        row['behavior_coverage']='observed' if row['version_counts'] else 'no_retained_in_test_events'
    return list(runs.values())


def review_plans(conn, settings, policy, now, review_release):
    rows=conn.execute('''WITH links AS (
        SELECT account_id,topic_code,lesson_id,assigned,actual,review_reason AS reason,%s AS protocol_version
        FROM study_pilot_assignment WHERE lesson_id IS NOT NULL
        UNION ALL
        SELECT f.account_id,f.topic_code,f.lesson_id,a.assigned,f.actual,f.reason,f.protocol_version
        FROM study_pilot_full_review f JOIN study_pilot_assignment a
          ON a.account_id=f.account_id AND a.topic_code=f.assignment_topic_code
    ) SELECT p.alias,p.admission,p.withdrawn_at,p.participation_version,f.account_id,f.topic_code,
        f.lesson_id,f.protocol_version,f.assigned,f.actual,f.reason,l.study_day,l.completed_at,
        l.algorithm_version,l.question_budget,l.material_revision_id,c.granted,c.policy_version,c.granted_at,
        stage.id AS plan_id,stage.lesson_position+1 AS position,stage.block_id,stage.question_ids,stage.mistake_ids,
        stage.category_codes,stage.reason AS plan_reason,stage.run_id,stage.completed_at AS stage_completed_at,
        stage.outcome,stage.next_day,stage.unresolved_at_completion,stage.decision,run.started_at AS run_started_at,
        presentation.existed_at_migration,presentation.first_normative_context_at,presentation.first_compact_navigation_at
        FROM links f JOIN review_lesson l ON l.id=f.lesson_id AND l.account_id=f.account_id
        JOIN study_pilot_participant p ON p.account_id=f.account_id
        LEFT JOIN analytics_consent c ON c.account_id=f.account_id
        LEFT JOIN review_plan stage ON stage.lesson_id=f.lesson_id AND stage.account_id=f.account_id
        LEFT JOIN learning_run run ON run.id=stage.run_id AND run.profile_id=f.account_id
        LEFT JOIN pilot_web_review_presentation presentation ON presentation.lesson_id=f.lesson_id
        ORDER BY p.alias,f.protocol_version,f.topic_code,stage.lesson_position''',(VERSION,)).fetchall()
    plans={}
    observations={}
    for row in rows:
        lesson=plans.setdefault(row['lesson_id'],{**{key:row[key] for key in ('alias','topic_code','protocol_version',
            'lesson_id','assigned','actual','reason','study_day','completed_at','algorithm_version','question_budget',
            'material_revision_id')},'stages':[],'behavior_input_reconstruction':None,'behavior_scope':{},'run_starts':[]})
        if row['protocol_version']==FIXED_VERSION:
            lesson['web_review_presentation']={key:row[key] for key in ('first_normative_context_at','first_compact_navigation_at')}
            lesson['web_review_presentation']['existed_at_migration']=bool(row['existed_at_migration'])
            if row['run_started_at']:
                lesson['run_starts'].append(row['run_started_at'])
        if row['plan_id'] is None:
            continue
        decision=dict(row['decision'] or {})
        consent=(policy and row['granted'] and row['admission']=='active' and not row['withdrawn_at']
                 and row['participation_version']==settings.pilot_terms_version==row['policy_version'])
        saved=retained_behavior(decision,'available',now,row['granted_at']) if consent else None
        decision.pop('behavior',None)
        scope=decision.pop('research_behavior_scope',{})
        queue=decision.pop('research_question_sources',{})
        question_sources=[{'question_id':question,'reason':queue.get(str(question)) or (
            'due_mistake' if question in row['mistake_ids'] else None)} for question in row['question_ids']]
        behavior=None
        if saved:
            behavior={key:value for key,value in saved.items() if key not in ('grant','expires_at')}
            lesson['behavior_scope'].update(scope)
            cutoff=decision.get('learning_state',{}).get('as_of')
            if row['protocol_version']==FIXED_VERSION and cutoff:
                observations[row['lesson_id']]=(row['account_id'],row['granted_at'],datetime.fromisoformat(cutoff))
        lesson['stages'].append({**{key:row[key] for key in ('plan_id','position','block_id','question_ids','mistake_ids',
            'category_codes','plan_reason','run_id','stage_completed_at','outcome','next_day','unresolved_at_completion')},
            'question_selection':question_sources,'theory_selection':{
                'mode':decision.get('theory'),'reason':decision.get('learning_state',{}).get('theory_reason')
                or decision.get('curriculum',{}).get('reason'),
                'rule_ids':decision.get('curriculum',{}).get('rules'),'material':decision.get('thematic_material')},
            'decision':decision or None,'behavior_used_at_decision':behavior})
    for lesson_id,lesson in plans.items():
        lesson['fallback_reason']=lesson['reason'] if lesson['assigned']=='C' and lesson['actual']=='B' else None
        starts=lesson.pop('run_starts')
        if presentation:=lesson.get('web_review_presentation'):
            starts.extend(value for key,value in presentation.items() if key.startswith('first_') and value)
            presentation['period']=release_period(min(starts,default=None),lesson['completed_at'],review_release,now,
                existed=presentation['existed_at_migration'])
        scope=lesson.pop('behavior_scope')
        if lesson_id not in observations:
            continue
        account,grant,cutoff=observations[lesson_id]
        visits=behavior_visits(conn,account,policy,grant,cutoff,pilot=FIXED_VERSION)
        evidence={'incorrect_timing':[]}
        context=behavior_context(visits,scope,audit=evidence)
        saved_rules={key:value for stage in lesson['stages'] if stage['behavior_used_at_decision']
                     for key,value in stage['behavior_used_at_decision']['rules'].items()}
        lesson['behavior_input_reconstruction']={**evidence,'cutoff':cutoff,'source':'retained_events_at_decision_cutoff',
            'recorded_rule_scope':scope or None,'matches_saved_rule_summaries':context==saved_rules if scope else None,
            'visits':[{key:visit[key] for key in ('run_id','question_id','is_correct','views','interruptions','active_ms',
                'wall_ms','skipped','explanation','illustrated','options','text_length')} for visit in visits]}
    return list(plans.values())


def research_export(conn, settings, policy, answers, events):
    release=conn.execute('SELECT * FROM pilot_web_telemetry_release WHERE version=2').fetchone()
    review_release=conn.execute('SELECT * FROM pilot_web_review_release WHERE version=1').fetchone()
    now=conn.execute('SELECT transaction_timestamp() AS now').fetchone()['now']
    return {'export_schema_version':2,'web_telemetry_release':release,
        'web_review_release':{**review_release,'normative_context_version':1,'navigation_version':1} if review_release else None,
        'telemetry_versions':{'1':'legacy_or_unmarked','2':'web_queue_preserved'},
        'behavior_thresholds':{'window_days':WINDOW,'min_active_ms':MIN_ACTIVE_MS,'active_wall_ratio':ACTIVE_RATIO,
            'required_views':1,'permitted_interruptions':0,'min_comparable_correct_questions':MIN_COMPARABLE,
            'text_band_characters':TEXT_BAND_SIZE,'slow_wrong_threshold':'active_ms > Q3 + (Q3 - Q1)',
            'quantiles_method':'inclusive','manual_skip_min_gap_seconds':1,'recurrence_min_runs':RECURRENCE_MINIMUM,
            'recurrence_min_questions':RECURRENCE_MINIMUM,'guided_theory_image_threshold_exclusive':GUIDED_IMAGE_THRESHOLD,
            'completed_review_events_used_by_c':False},
        'telemetry_coverage':coverage(answers,events,release,now,review_release),
        'review_plans':review_plans(conn,settings,policy,now,review_release)}
