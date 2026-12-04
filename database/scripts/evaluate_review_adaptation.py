"""Read-only, conditional replay of A/B/C on archived review rosters."""
import argparse
import json
from pathlib import Path
from statistics import mean
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from backend.app.config import Settings
from backend.app.learning import LearningStore
from backend.app.personal_review import plan_stages
from backend.app.review_blocks import stage_rules
from local_postgres import ProjectPostgres


def archived_lessons(conn):
    return conn.execute("""SELECT l.id,l.account_id,l.section_number,l.section_title,l.study_day,l.completed_at,
        coalesce(first.started_at,l.completed_at) AS first_run,
        least(coalesce((first.decision#>>'{learning_state,as_of}')::timestamptz,
            (l.study_day::timestamp+interval '2 hours') AT TIME ZONE 'Europe/Kyiv'),first.started_at) AS cutoff
        FROM review_lesson l JOIN learner_account a ON a.id=l.account_id
        JOIN LATERAL (
            SELECT r.started_at,p.decision FROM review_plan p JOIN learning_run r ON r.id=p.run_id
            WHERE p.lesson_id=l.id ORDER BY r.started_at LIMIT 1
        ) first ON true
        WHERE l.completed_at IS NOT NULL AND a.deleted_at IS NULL AND NOT a.is_test
          AND l.material_revision_id=(SELECT id FROM regulation_revision WHERE is_current)
        ORDER BY l.study_day,l.section_number,l.id""").fetchall()


def fixed_roster(conn,store,lesson,plans):
    owner,cutoff=lesson['account_id'],lesson['cutoff']
    categories=list(dict.fromkeys(category for plan in plans for category in plan['category_codes']))
    assignment={key:rule for plan in plans for key,rule in stage_rules(plan).items()}
    snapshots={rule:plan['decision']['thematic_material'] for plan in plans
        for rule in stage_rules(plan).values() if rule is not None and rule<0 and (plan['decision'] or {}).get('thematic_material')}
    scope,params=store.scope(owner,categories,'practice',cutoff=cutoff)
    rows=conn.execute(scope+""" SELECT id,topic_id,attempt_count,mistake_count,correct_count,latest_correct,
        ((latest_answered_at AT TIME ZONE 'Europe/Kyiv')-interval '2 hours')::date AS latest_study_day
        FROM scoped WHERE id=ANY(%s) ORDER BY id""",params+(list(assignment),)).fetchall()
    if len(rows)!=len(assignment):
        return categories,[],{}
    groups={}
    for row in rows:
        key=assignment[row['id']]
        group=groups.setdefault(key,{'block_id':key,'section_number':lesson['section_number'],
            'section_title':lesson['section_title'],'due_on':lesson['study_day'],'rows':[]})
        if key in snapshots:
            group['thematic_material']=snapshots[key]
        # The archived roster is fixed. Classify observed mistakes strictly
        # from preceding attempts, never from this lesson's answers.
        group['rows'].append({**row,'queue_kind':'due_mistake' if row['latest_correct'] is False else 'due_reinforcement'})
    return categories,list(groups.values()),{row['id']:row for row in rows}


def structure(stages):
    return [(stage.question_ids,list(stage.decision['curriculum']['rules'])) for stage in stages]


def metrics(stages):
    sizes=[len(stage.question_ids) for stage in stages]
    return {'stages':len(sizes),'sizes':sizes,
        'theory_transitions':sum(stage.decision['theory']!='none' for stage in stages),
        'singleton_without_split_reason':sum(len(stage.question_ids)==1
            and not stage.decision['curriculum'].get('separation') for stage in stages),
        'adjacent_size_delta':round(mean(abs(left-right) for left,right in zip(sizes,sizes[1:])),3) if len(sizes)>1 else None,
        'behavior_changed':sum(bool(detail.get('priority_changed') or detail.get('guided_theory'))
            for stage in stages if (detail:=stage.decision.get('behavior'))),
        'behavior_without_change':sum(not detail['priority_changed'] and not detail['guided_theory']
            for stage in stages if (detail:=stage.decision.get('behavior')))}


def outcomes(conn,lesson,history):
    rows=conn.execute('''SELECT a.question_id,a.is_correct,
        (SELECT after.is_correct FROM learning_attempt after WHERE after.profile_id=a.profile_id
           AND after.question_id=a.question_id AND after.answered_at>l.completed_at
           AND after.answered_at<=l.completed_at+interval '30 days' ORDER BY after.answered_at,after.id LIMIT 1) AS later_correct
        FROM review_lesson l JOIN review_plan p ON p.lesson_id=l.id
        JOIN learning_attempt a ON a.run_id=p.run_id AND a.profile_id=l.account_id WHERE l.id=%s''',(lesson['id'],)).fetchall()
    repeated=[row for row in rows if history[row['question_id']]['latest_correct'] is False]
    later=[row for row in rows if row['later_correct'] is not None]
    needed=[row for row in repeated if row['later_correct'] is not None]
    return {'answered_in_review':len(rows),'correct_in_review':sum(row['is_correct'] for row in rows),
            'prior_misses_reviewed':len(repeated),'misses_repeated':sum(not row['is_correct'] for row in repeated),
            'later_observed':len(later),'later_correct':sum(row['later_correct'] for row in later),
            'prior_misses_with_follow_up':len(needed),'prior_miss_correct_at_follow_up':sum(row['later_correct'] for row in needed)}


def evaluate(conn,store,settings):
    examples=[]
    for lesson in archived_lessons(conn):
        plans=conn.execute('SELECT * FROM review_plan WHERE lesson_id=%s ORDER BY lesson_position',(lesson['id'],)).fetchall()
        categories,groups,history=fixed_roster(conn,store,lesson,plans)
        if not groups:
            continue
        strategies={}
        for name,adaptive,behavior in (('A',False,False),('B',True,False),('C',True,True)):
            strategies[name]=plan_stages(conn,store,lesson['account_id'],categories,lesson['study_day'],groups,settings,adaptive,
                coaching=adaptive,behavior=behavior,cutoff=lesson['cutoff'])
        assert all(sorted(key for stage in stages for key in stage.question_ids)==sorted(history) for stages in strategies.values())
        examples.append({'section':lesson['section_number'],'questions':len(history),
            'cutoff':lesson['cutoff'].isoformat(),'same_layout_bc':structure(strategies['B'])==structure(strategies['C']),
            'outcomes_observed_on_original_review':outcomes(conn,lesson,history),
            'strategies':{name:metrics(stages) for name,stages in strategies.items()}})
    return {'schema':'review-replay-v1','design':'conditional_on_archived_roster',
            'lesson_count':len(examples),'results':examples,
            'limits':['Observed answers are outcomes of historical sessions, never counterfactual outcomes for A/B/C.',
                      'Old plans without an exact decision timestamp use the start of the saved learning day.',
                      'Only the current source revision is replayed. Current verified semantic groups are an experimental treatment.',
                      'Optional telemetry needs an active matching grant and must have arrived before the historical cutoff.']}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'database/generated/review-learning-state/replay.json')
    args=parser.parse_args()
    settings=Settings()
    store=LearningStore(None,None,settings.edition)
    with ProjectPostgres().connect() as conn,conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        report=evaluate(conn,store,settings)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'Historical lessons: {report["lesson_count"]}')
