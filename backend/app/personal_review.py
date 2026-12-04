"""Admin pilot for reviewed point-based practice and spaced repetition."""
from datetime import timedelta
from random import Random, SystemRandom
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .accounts import lock_member, session_in, verified_member
from .adaptive_review import ANALYTICAL_VERSION, ADAPTIVE_VERSION, Stage, assess, block_knowledge, select_history_questions
from .analytics_consent import active as has_analytics_consent, consent_row, policy as analytics_policy
from .categories import category_codes
from .explanations import question_snapshot, question_snapshots, text_sha
from .identity import has_school_access, school_access_required
from .learning import LearningConflict
from .media import public_images
from .models import RunRequest, VehicleCategory
from .modes import TestMode
from .review_blocks import SEMANTIC_POLICY, adapt_blocks, coaching_decision, curriculum, prediction_hints, revise_unstarted, rule_workload, semantic_blocks, stage_identity, stage_rules, strategy_for
from .review_evidence import editorial_proof, link_evidence
from .review_learning_state import (OPTIONAL_CONTEXT, VERSION as LEARNING_STATE_VERSION, apply_behavior, assess_behavior, consent_for_review,
                                    question_history, retained_behavior, rule_state, scope_state)
from .review_mapping import checked_clips, detail as mapping_detail, quality_queue, rule_artwork, rule_details, searchable_rules, video_records
from .review_queue import INTERVALS, queue, schedule_questions, verified_links
from .review_semantic import install_semantic_routes, semantic_families
from .review_thematic import install_thematic_routes, public_material
from .theory_illustrations import public_illustrations
from .study_protocol import FIXED_VERSION, research_scope
from .review_regulation_context import web_regulation_context

MAX_MISTAKES = 4
RANDOM = SystemRandom()

BLOCK_SQL = """SELECT p.block_id,p.title,CASE WHEN s.number=33 THEN b.number END AS sign,b.locator,s.number AS section_number,
    s.title AS section_title,gp.title AS group_title,
    CASE WHEN v.id IS NOT NULL THEN jsonb_build_object('video_id',v.id,'title',g.title,
        'start_seconds',g.start_seconds,'end_seconds',g.end_seconds) END AS video
    FROM review_pilot_block p JOIN regulation_block b ON b.id=p.block_id
    JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current
    JOIN regulation_section s ON s.id=b.section_id
    LEFT JOIN regulation_group gp ON gp.section_id=s.id AND gp.code=b.group_code
    LEFT JOIN regulation_video_segment sv ON sv.block_id=p.block_id AND sv.segment_id=p.segment_id
    LEFT JOIN video_segment g ON g.id=sv.segment_id AND g.review_status='verified'
        AND g.end_seconds>g.start_seconds
    LEFT JOIN video_lecture v ON v.id=g.video_id AND v.metadata_status='youtube'
        AND v.embedding_status='allowed' AND g.end_seconds<=v.duration_seconds"""

QUESTIONS_TITLE='Повторення запитань'


def lesson_block(conn, lesson, block_id=None):
    block=conn.execute("""SELECT b.id AS block_id,
        coalesce(p.title,CASE WHEN b.kind='clause' THEN 'Пункт '||b.number END,
                 left(btrim(split_part(b.body,' - ',1)),90)) AS title,
        CASE WHEN s.number=33 THEN b.number END AS sign,b.locator,s.number AS section_number,s.title AS section_title,
        gp.title AS group_title,clip.video
        FROM regulation_block b JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current
        JOIN regulation_section s ON s.id=b.section_id
        LEFT JOIN review_pilot_block p ON p.block_id=b.id
        LEFT JOIN regulation_group gp ON gp.section_id=s.id AND gp.code=b.group_code
        LEFT JOIN LATERAL (
            SELECT jsonb_build_object('video_id',v.id,'title',g.title,
                'start_seconds',g.start_seconds,'end_seconds',g.end_seconds) AS video
            FROM regulation_video_segment sv JOIN video_segment g ON g.id=sv.segment_id AND g.review_status='verified'
            JOIN video_lecture v ON v.id=g.video_id AND v.metadata_status='youtube' AND v.embedding_status='allowed'
            WHERE sv.block_id=b.id AND g.end_seconds>g.start_seconds AND g.end_seconds<=v.duration_seconds
            ORDER BY (g.id IS NOT DISTINCT FROM p.segment_id) DESC,g.id LIMIT 1
        ) clip ON true WHERE b.id=%s""",(block_id,)).fetchone() if block_id is not None else None
    return {**block,'stage_type':'theory'} if block else {
        'block_id':None,'title':QUESTIONS_TITLE,'sign':None,'locator':None,
        'section_number':lesson['section_number'],'section_title':lesson['section_title'],
        'group_title':None,'video':None,'stage_type':'questions',
    }


def thematic_block(conn, lesson, material, ids, difficult=False):
    return {**lesson_block(conn,lesson),'title':material['title'],'stage_type':'thematic',
            'material':None,'rule_refs':[],'question_rules':{},'videos':[],
            'thematic_material':public_material(material,ids,detailed=difficult)}

# These supplemental blocks were checked against the original pilot situations.
CONTEXT = {
    'n2028': ({
        'n2027': 1376, 'n2036': 1360, 'n2384': 1453,
    }, 'Спочатку визначте місце обов’язкової зупинки, потім перевірте, кому треба дати дорогу. Зупинка за попутною машиною не замінює зупинку перед стоп-лінією. Знак «Дати дорогу» сам по собі не вимагає обов’язкової зупинки.'),
    'n2043': ({
        'n2325': 1927,
    }, 'Розрізняйте причіп і буксирування іншого механічного транспортного засобу. Для заборони руху з причепом важливий тип тягача. За наявності таблички зверніть увагу на напрямок дії знака.'),
    'n2054': ({
        'n2313': 1891,
    }, 'Порівнюйте зі значенням на знаку загальну фактичну масу машини або всього состава. Табличка з відстанню показує, де обмеження почнеться.'),
    'n311': ({}, 'Розрізняйте світлоповертачі та ліхтарі. Для руху в темряві й за недостатньої видимості пункт 7.3 визначає і бік встановлення ліхтарів, і колір світла спереду та ззаду.'),
    'n332': ({}, 'Попереджувальні знаки повідомляють, до якої небезпеки наближається водій. Завчасно оцініть умови й оберіть безпечний спосіб проїзду.'),
}
PILOT_IDS = frozenset((1360,1372,1373,1374,1376,1453,1382,1383,1384,1927,1332,1333,1891,1894,2261,2262,
                       219,220,315))


class PilotLinkWrite(BaseModel):
    model_config = ConfigDict(extra='forbid')
    question_id: int = Field(gt=0,le=9223372036854775807)
    kind: Literal['primary','additional']
    status: Literal['verified','candidate','excluded']
    rationale: str = Field(min_length=12,max_length=1500)
    question_sha256: str | None = Field(default=None,pattern='^[a-f0-9]{64}$')
    block_sha256: str | None = Field(default=None,pattern='^[a-f0-9]{64}$')
    content_checked: bool = False


class DemoAnswer(BaseModel):
    model_config = ConfigDict(extra='forbid')
    question_id: int = Field(gt=0,le=9223372036854775807)
    ordinal: int = Field(ge=1,le=20)


class ReviewPosition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    position: int = Field(strict=True,ge=0,le=7)


def study_day(conn, at=None):
    return conn.execute("""SELECT ((coalesce(%s::timestamptz,clock_timestamp())
        AT TIME ZONE 'Europe/Kyiv')-interval '2 hours')::date AS day""",(at,)).fetchone()['day']


def pick(rows, random=RANDOM):
    """Errors use the latest answer. Keep additional questions in this exact point."""
    mistakes=[row['id'] for row in rows if row['latest_correct'] is False]
    others=[row['id'] for row in rows if row['latest_correct'] is not False]
    if mistakes:
        selected=mistakes[:MAX_MISTAKES]
        return 'mistakes', selected+random.sample(others,min(4,len(others))), selected
    return ('practice' if any(row['latest_correct'] for row in rows) else 'new',
            random.sample(others,min(2,len(others))), [])


def current_links(conn, block_id=None):
    """The checked facts must still match the question, options, art and current point."""
    links=conn.execute("""SELECT l.block_id,l.question_id,l.question_sha256
        FROM review_pilot_link l JOIN practice_question p ON p.id=l.question_id
        JOIN regulation_block b ON b.id=l.block_id
        JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current
        WHERE l.status='verified' AND (%s::bigint IS NULL OR l.block_id=%s)
          AND l.block_sha256=encode(sha256(convert_to(b.body,'UTF8')),'hex')
        ORDER BY l.block_id,p.id""",(block_id,block_id)).fetchall()
    # Pilot is intentionally small. Do not enumerate every question on a learning request.
    return [link for link in links if link['question_id'] in PILOT_IDS
            and question_snapshot(conn,link['question_id'])['sha256']==link['question_sha256']]


def material_in(conn, block):
    context, explanation=CONTEXT.get(block['locator'],({},''))
    anchors=[block['locator']]
    for locator,identity in context.items():
        reference=conn.execute("""SELECT 1 FROM regulation_question m JOIN regulation_block b ON b.id=m.block_id
                JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current
                WHERE m.question_id=%s AND b.locator=%s AND m.revision_id=r.id AND m.review_status='verified'
                AND m.block_sha256=encode(sha256(convert_to(b.body,'UTF8')),'hex')""",(identity,locator)).fetchone()
        if reference:
            anchors.append(locator)
    rows=conn.execute("""SELECT b.*,s.number AS section_number FROM regulation_block b
        JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current JOIN regulation_section s ON s.id=b.section_id
        WHERE b.locator=ANY(%s) ORDER BY array_position(%s::text[],b.locator)""",(anchors,anchors)).fetchall()
    art=public_illustrations(conn.execute(
        'SELECT * FROM regulation_illustration WHERE block_id=ANY(%s) ORDER BY id',([row['id'] for row in rows],)).fetchall())
    for row in rows:
        row['illustrations']=art.get(row['id'],[])
    return {'rules':rows,'explanation':explanation}


def question_rows(conn, store, owner, categories, links):
    if not links or not categories:
        return {}
    query,args=store.scope(owner,categories,TestMode.practice)
    known={row['id']:row for row in conn.execute(query+""" SELECT id,source_key,topic_id,latest_correct,
        latest_answered_at,attempt_count,mistake_count,correct_count,
        ((latest_answered_at AT TIME ZONE 'Europe/Kyiv')-interval '2 hours')::date AS latest_study_day
        FROM scoped WHERE id=ANY(%s) ORDER BY mistake_count DESC,id""",
        args+([link['question_id'] for link in links],))}
    result={}
    for link in links:
        if (row:=known.get(link['question_id'])) is not None:
            result.setdefault(link['block_id'],[]).append(row)
    for rows in result.values():
        rows.sort(key=lambda row:(-row['mistake_count'],row['id']))
    return result


PLAN_COLUMNS = 'id,study_day,reason,question_ids,mistake_ids,run_id,completed_at,outcome,next_day,category_codes,lesson_id'


def pilot_plan(conn, store, owner, categories, block_id=None, *, day=None, preview=False, section_number=None,
               with_candidates=False):
    day=day if day is not None else study_day(conn)
    blocks=conn.execute(BLOCK_SQL+''' WHERE (%s::bigint IS NULL OR p.block_id=%s)
        AND (%s::integer IS NULL OR s.number=%s) ORDER BY s.number,b.position''',
        (block_id,block_id,section_number,section_number)).fetchall()
    if block_id is not None and not blocks:
        raise HTTPException(404,'Підпункт пілотного повторення недоступний')
    if section_number is None:
        links=current_links(conn,block_id)
    else:
        block_ids={block['block_id'] for block in blocks}
        links=[link for link in current_links(conn) if link['block_id'] in block_ids]
    questions=question_rows(conn,store,owner,categories,links)
    schedule={row['block_id']:row for row in conn.execute(
        '''SELECT s.block_id,s.due_on,(SELECT max(p.completed_at) FROM review_plan p
            WHERE p.account_id=s.account_id AND p.block_id=s.block_id AND p.next_day IS NOT NULL) AS last_review
            FROM review_schedule s WHERE s.account_id=%s''',(owner,))}
    seen={row['block_id'] for row in conn.execute(
        'SELECT block_id FROM review_theory_seen WHERE account_id=%s',(owner,))}
    plans={row['block_id']:row for row in conn.execute(
        f'''WITH active_lessons AS (SELECT id FROM review_lesson WHERE account_id=%s AND completed_at IS NULL)
        SELECT DISTINCT ON(block_id) block_id,{PLAN_COLUMNS} FROM review_plan
        WHERE account_id=%s AND decision IS NULL AND (study_day=%s OR (study_day<%s AND run_id IS NOT NULL AND completed_at IS NULL)
             OR lesson_id IN (SELECT id FROM active_lessons))
        ORDER BY block_id,coalesce(lesson_id IN (SELECT id FROM active_lessons),false) DESC,
            (run_id IS NOT NULL AND completed_at IS NULL) DESC,study_day DESC''',(owner,owner,day,day))}
    result=[]
    eligible=False
    for block in blocks:
        identity=block['block_id']
        rows=questions.get(identity,[])
        plan=plans.get(identity)
        timing=schedule.get(identity,{})
        due=timing.get('due_on')
        continuing=plan and plan['run_id'] and not plan['completed_at']
        if not continuing and (not rows or (identity not in seen and not any(row['latest_correct'] is not None for row in rows))):
            continue
        eligible=True
        errors=[row for row in rows if row['latest_correct'] is False]
        mistakes_now=[row['id'] for row in errors[:MAX_MISTAKES]]
        last_review=timing.get('last_review')
        new_mistake=last_review is not None and any(row['latest_answered_at']>last_review for row in errors)
        if plan and not plan['lesson_id'] and not plan['run_id'] and (plan['category_codes']!=categories
                or plan['reason']=='new' or plan['mistake_ids']!=mistakes_now
                or not set(plan['question_ids']).issubset({row['id'] for row in rows})):
            if not preview:
                conn.execute('DELETE FROM review_plan WHERE id=%s',(plan['id'],))
            plan=None
        if not plan and (due is None or due<=day or new_mistake):
            reason, selected, mistakes=pick(rows,Random(f'{owner}:{day}:{identity}'))
            reason='practice' if reason=='new' else reason
            if preview:
                plan={'reason':reason,'question_ids':selected,'mistake_ids':mistakes,'completed_at':None}
            else:
                plan=conn.execute(f'''INSERT INTO review_plan(id,account_id,study_day,block_id,reason,question_ids,mistake_ids,category_codes)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {PLAN_COLUMNS}''',
                    (uuid4(),owner,day,identity,reason,selected,mistakes,categories)).fetchone()
        if block_id is not None or plan:
            item={**block,'plan':plan,'due_on':due}
            if block_id is not None:
                item['material']=material_in(conn,block)
                if plan and plan['completed_at'] and plan['next_day']:
                    item['result']=result_counts(conn,owner,plan['run_id'])
            if with_candidates:
                item['rows']=rows
            if preview and plan and not with_candidates:
                by_id={row['id']:row for row in conn.execute('SELECT id,source_key,bank_display_text(release_id,source_key,0,body) AS body FROM practice_question WHERE id=ANY(%s)',
                                                            (plan['question_ids'],))}
                item['selected']=[{**by_id[key],'mistake':key in plan['mistake_ids']}
                                  for key in plan['question_ids']]
            result.append(item)
    result.sort(key=lambda item:(
        not item['plan'] or bool(item['plan']['completed_at']),
        not item['plan'] or not item['plan'].get('run_id'),
        not item['plan'] or item['plan']['reason']!='mistakes',
        -(len(item['plan']['mistake_ids']) if item['plan'] else 0),
        item['due_on'] or day,item['block_id']))
    return {'study_day':day,'has_history':eligible,'blocks':result}


def result_counts(conn,owner,run_id):
    return conn.execute('''SELECT count(*) FILTER(WHERE is_correct) AS correct,
        count(*) FILTER(WHERE NOT is_correct) AS incorrect FROM learning_attempt
        WHERE run_id=%s AND profile_id=%s''',(run_id,owner)).fetchone()


def latest_result(conn,owner,block_id):
    block=conn.execute(BLOCK_SQL+' WHERE p.block_id=%s',(block_id,)).fetchone()
    plan=conn.execute(f'''SELECT {PLAN_COLUMNS} FROM review_plan WHERE account_id=%s AND block_id=%s
        AND next_day IS NOT NULL ORDER BY completed_at DESC,study_day DESC LIMIT 1''',(owner,block_id)).fetchone()
    if not block or not plan:
        return None
    return {'blocks':[{**block,'plan':plan,'result':result_counts(conn,owner,plan['run_id'])}]}


def review_timing_consent(conn,owner,settings):
    if not settings.adaptive_review_timing_enabled:
        return None
    approved=analytics_policy(settings)
    if not approved:
        return None
    consent=consent_row(conn,owner)
    return consent if has_analytics_consent(consent,approved) else None


def adaptive_candidates(conn,store,owner,categories,day,blocks,cutoff,*,pilot=False):
    if not blocks:
        return []
    block_ids=[block['block_id'] for block in blocks]
    reading={} if pilot else {row['block_id']:row['last_seen_at'] for row in conn.execute('''SELECT block_id,
        ((last_seen_at AT TIME ZONE 'Europe/Kyiv')-interval '2 hours')::date AS last_seen_at
        FROM review_theory_seen WHERE account_id=%s AND block_id=ANY(%s) AND last_seen_at<%s''',(owner,block_ids,cutoff))}
    reviews={}
    for row in conn.execute(f'''WITH rule_results AS (
        SELECT CASE WHEN p.decision ? 'curriculum'
                    THEN (p.decision#>>ARRAY['curriculum','question_rules',a.question_id::text])::bigint
                    ELSE p.block_id END AS block_id,p.study_day,p.completed_at,a.is_correct
        FROM review_plan p JOIN learning_attempt a ON a.run_id=p.run_id AND a.profile_id=p.account_id
        WHERE p.account_id=%s AND p.completed_at<%s AND a.answered_at<%s
            AND {research_scope(pilot,run='a.run_id')}
    ), daily AS (
        SELECT block_id,study_day,max(completed_at) AS finished,count(*) AS answered,
               count(*) FILTER(WHERE NOT is_correct) AS wrong
    FROM rule_results WHERE block_id=ANY(%s) GROUP BY block_id,study_day
    ), ranked AS (SELECT *,row_number() OVER(PARTITION BY block_id ORDER BY finished DESC) AS recency FROM daily)
    SELECT block_id,answered,wrong FROM ranked WHERE recency<=3 ORDER BY block_id,recency''',(owner,cutoff,cutoff,block_ids)):
        reviews.setdefault(row['block_id'],[]).append({'answered':row['answered'],'wrong':row['wrong']})
    exam={'completed':0,'passed':0} if pilot else conn.execute('''SELECT count(*) AS completed,count(*) FILTER(WHERE status='passed') AS passed
        FROM (SELECT status FROM exam_attempt WHERE profile_id=%s AND category_code=ANY(%s)
              AND finish_reason<>'voluntary' AND ended_at<%s ORDER BY ended_at DESC LIMIT 5) recent''',(owner,categories,cutoff)).fetchone()
    query,args=store.scope(owner,categories,TestMode.practice,cutoff=cutoff,pilot=pilot)
    topics_ids={row['topic_id'] for block in blocks for row in block['rows']}
    by_topic={row['topic_id']:row for row in conn.execute(query+''' SELECT topic_id,
        sum(correct_count)::bigint AS correct,sum(mistake_count)::bigint AS wrong FROM scoped
        WHERE topic_id=ANY(%s) GROUP BY topic_id''',args+(list(topics_ids),))}
    result=[]
    for block in blocks:
        identity=block['block_id']
        topics=[by_topic[key] for key in {row['topic_id'] for row in block['rows']} if key in by_topic]
        correct=sum(row['correct'] for row in topics)
        wrong=sum(row['wrong'] for row in topics)
        evidence={'correct':correct,'wrong':wrong,'accuracy':correct/(correct+wrong) if correct+wrong else None}
        decision=assess(block['rows'],day,identity in reading,reading.get(identity),reviews.get(identity,[]),evidence,exam)
        result.append({**block,'decision':decision,'due_on':block['due_on'] or day})
    return result


def strategy_evidence(conn,owner):
    evidence=conn.execute("""SELECT count(DISTINCT question_id) AS unique_questions,
        count(DISTINCT ((answered_at AT TIME ZONE 'Europe/Kyiv')-interval '2 hours')::date) AS study_days
        FROM learning_attempt WHERE profile_id=%s""",(owner,)).fetchone()
    strategy,reason=strategy_for(evidence['unique_questions'],evidence['study_days'])
    return {**evidence,'strategy':strategy,'reason':reason}


def coaching_history(conn,store,owner,categories,day,blocks,cutoff,*,pilot=False):
    scope,args=store.scope(owner,categories,TestMode.practice,cutoff=cutoff,pilot=pilot)
    recent=conn.execute(scope+''' SELECT id,latest_correct,latest_answered_at,latest_attempt_row,mistake_count,
        ((latest_answered_at AT TIME ZONE 'Europe/Kyiv')-interval '2 hours')::date AS latest_study_day,
        split_part(split_part(source_key,':',1),'.',1)::integer AS section
        FROM scoped WHERE latest_answered_at>=((%s::date-90)::timestamp AT TIME ZONE 'Europe/Kyiv')''',
        args+(day,)).fetchall()
    primary={}
    for edge in verified_links(conn,questions={row['id'] for row in recent}):
        primary.setdefault(edge['question_id'],edge['block_id'])
    for block in blocks:
        if material:=block.get('thematic_material'):
            for identity in material['concepts']:
                primary.setdefault(int(identity),block['block_id'])
    selected={block['block_id']:block for block in blocks}
    histories={key:[] for key in selected}
    for row in recent:
        rule=primary.get(row['id'])
        if rule in histories and (rule is not None or selected[rule]['section_number']==row['section']):
            histories[rule].append(row)
    return histories


def plan_stages(conn,store,owner,categories,day,blocks,settings,adaptive=True,*,reason='comparison',predictor=None,
                coaching=False,timing_collection=False,behavior=True,cutoff=None,pilot=False):
    cutoff=cutoff or conn.execute('SELECT clock_timestamp() AS cutoff').fetchone()['cutoff']
    candidates=adaptive_candidates(conn,store,owner,categories,day,blocks,cutoff,pilot=pilot)
    for item in candidates:
        if material:=item.get('thematic_material'):
            item['decision']['thematic_material']={**material,'key':item['block_id']}
    eligible={row['id'] for block in candidates for row in block['rows'] if row['queue_kind']=='due_mistake'}
    hints=prediction_hints(predictor,eligible) if adaptive and not coaching else frozenset()
    stages=select_history_questions(candidates,adaptive,hints)
    if not stages:
        return []
    facts=rule_workload(conn,{stage.block_id for stage in stages if stage.block_id and stage.block_id>0})
    families=[family for family in semantic_families(conn)
              if set(family['rules']).intersection(facts)] if facts and adaptive else []
    concepts={}
    if coaching:
        by_rule={block['block_id']:block for block in candidates}
        histories=coaching_history(conn,store,owner,categories,day,[by_rule[stage.block_id] for stage in stages],cutoff,pilot=pilot)
        overall=scope_state(conn,owner,cutoff,pilot=pilot)
        questions=question_history(conn,owner,{row['id'] for history in histories.values() for row in history},cutoff,pilot=pilot)
        for stage in stages:
            identity=stage.block_id
            key=str(identity) if identity is not None else 'none'
            data=stage.decision
            history=histories[identity]
            related={row['id'] for row in history}|set(stage.question_ids)
            if identity is not None:
                concepts[key]=related
            state=rule_state(history,data['evidence']['last_reviews'],questions)
            observed=[questions[question] for question in related if question in questions]
            data['learning_state']={'version':LEARNING_STATE_VERSION,'as_of':cutoff.isoformat(),
                'mode':'expert','overall':overall,'question_observations':len(observed),
                'questions_seen_in_review':sum(row['last_review'] is not None for row in observed),
                'primary_signals':['correctness','repeated_errors','review_results'],
                'context_only':OPTIONAL_CONTEXT,'optional_status':'disabled','due_on':by_rule[identity]['due_on'].isoformat()}
            data.update(coaching_decision(data,{key:state},{key:state},
                {'status':'disabled','collection_allowed':timing_collection}))
    result=semantic_blocks(stages,facts,families,strategy='adaptive' if adaptive else 'analytical',reason=reason)
    if pilot==FIXED_VERSION:
        queue_kinds={(block['block_id'],row['id']):row['queue_kind'] for block in candidates for row in block['rows']}
        for stage in result:
            rules=stage.decision['curriculum']['question_rules']
            stage.decision['research_question_sources']={str(question):queue_kinds.get((rules.get(str(question)),question))
                for question in stage.question_ids}
    if not (coaching and behavior):
        return result
    status,context,expires,grant=assess_behavior(conn,owner,settings,cutoff,concepts,pilot=pilot)
    for stage in result:
        stage.decision['learning_state']['optional_status']=status
        if pilot==FIXED_VERSION and status=='available':
            stage.decision['research_behavior_scope']={key:sorted(concepts[key])
                for key in stage.decision['coaching']['rules'] if key in concepts}
    return apply_behavior(result,status,context,expires,grant,facts)


def saved_review_layouts(conn, owner, optional_status, cutoff, grant):
    lessons=conn.execute('''SELECT id,section_number,study_day,completed_at,algorithm_version
        FROM review_lesson WHERE account_id=%s
        ORDER BY (completed_at IS NOT NULL),study_day DESC,id LIMIT 8''',(owner,)).fetchall()
    saved={}
    exact=set()
    for plan in conn.execute('''SELECT lesson_id,lesson_position,block_id,question_ids,next_day,decision
        FROM review_plan WHERE lesson_id=ANY(%s) ORDER BY lesson_position''',([lesson['id'] for lesson in lessons],)):
        assignments=stage_rules(plan)
        exact.update(key for key in assignments.values() if key and key>0)
        saved.setdefault(plan['lesson_id'],[]).append((plan,assignments))
    refs={row['id']:row for row in conn.execute("""SELECT b.id,b.locator,s.number AS section_number,
        coalesce(p.title,CASE WHEN b.kind='clause' THEN 'Пункт '||b.number END,
                 left(btrim(split_part(b.body,' - ',1)),90)) AS title
        FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id
        LEFT JOIN review_pilot_block p ON p.block_id=b.id WHERE b.id=ANY(%s)""",(list(exact),))}
    for lesson in lessons:
        plans=saved.get(lesson['id'],[])
        lesson['stages']=[{
            'position':plan['lesson_position']+1,'rules':[refs[rule] for rule in dict.fromkeys(assignments.values()) if rule in refs],
            'question_rules':assignments,'question_ids':plan['question_ids'],
            'next_day':plan['next_day'],'decision':visible_review_decision(plan['decision'],optional_status,cutoff,grant),
        } for plan,assignments in plans]
        lesson['policy_version']=next((policy for plan,_ in plans
            if (decision:=plan['decision']) and (policy:=decision.get('planner_policy')
                or (decision.get('coaching') or {}).get('version'))),None)
    return lessons


def visible_review_decision(decision,status,cutoff,grant):
    if not decision or not (decision.get('learning_state') or decision.get('behavior')):
        return decision
    detail={key:value for key,value in decision.items() if key!='behavior'}
    if optional:=retained_behavior(decision,status,cutoff,grant):
        detail['behavior']={key:value for key,value in optional.items() if key not in ('grant','expires_at')}
    elif detail.get('learning_state') and status!='available':
        detail['learning_state']={**detail['learning_state'],'optional_status':status}
    return detail


def tomorrow_preview(conn,store,owner,categories,settings):
    today=study_day(conn)
    day=today+timedelta(days=1)
    candidates,_,has_history=queue(conn,store,owner,categories,day)
    _,diagnostics,_=queue(conn,store,owner,categories,day,diagnostics=True)
    sections=sorted({group['section_number'] for group in candidates})
    selected=set()
    analytical,adaptive,behavioral={},{},{}
    cutoff=conn.execute('SELECT clock_timestamp() AS cutoff').fetchone()['cutoff']
    status,_,grant=consent_for_review(conn,owner,settings,cutoff)
    for section in sections:
        groups=[group for group in candidates if group['section_number']==section]
        for algorithm,is_adaptive,use_behavior in ((analytical,False,False),(adaptive,True,False),(behavioral,True,True)):
            for position,stage in enumerate(plan_stages(conn,store,owner,categories,day,groups,settings,is_adaptive,
                                                        coaching=is_adaptive,behavior=use_behavior,cutoff=cutoff),1):
                algorithm.setdefault((section,stage.block_id),[]).append((position,stage))
                selected.update(stage.question_ids)
    by_id={row['id']:row for row in conn.execute('SELECT id,source_key,bank_display_text(release_id,source_key,0,body) AS body FROM practice_question WHERE id=ANY(%s)',
                                               (sorted(selected),))}
    def public_questions(ids,mistakes):
        return [{**by_id[key],'mistake':key in mistakes} for key in ids]
    layouts={}
    for name,option in (('analytical',analytical),('adaptive',adaptive),('behavioral',behavioral)):
        layouts[name]=[]
        for (section,_),items in option.items():
            group=next(group for group in candidates if group['section_number']==section)
            for position,stage in items:
                data=curriculum(stage)
                refs=[lesson_block(conn,group,rule) for rule in data['rules'] if rule>0]
                material=stage.decision.get('thematic_material')
                label=material['title'] if material else data['title'] or (refs[0]['title'] if refs else QUESTIONS_TITLE)
                layouts[name].append({'position':position,'section':section,'title':label,
                    'rules':[{key:ref[key] for key in ('block_id','title','sign','section_number','locator')} for ref in refs],
                    'questions':[{**row,'rule':data['question_rules'][str(row['id'])]}
                                 for row in public_questions(stage.question_ids,stage.mistake_ids)],
                    'reason':data['reason'],'decision':visible_review_decision(stage.decision,status,cutoff,grant)})
        layouts[name].sort(key=lambda item:(item['section'],item['position']))
    blocks=[]
    for group in candidates:
        key=group['section_number'],group['block_id']
        analytical_stages=analytical.get(key,[])
        if not analytical_stages:
            continue
        block=thematic_block(conn,group,group['thematic_material'],[]) if group.get('thematic_material') else lesson_block(conn,group,group['block_id'])
        blocks.append({**block,'due_on':group['due_on'],
            'plan':{'reason':'mistakes' if any(stage.mistake_ids for _,stage in analytical_stages) else 'practice'},
            'selected':[row for _,stage in analytical_stages for row in public_questions(stage.question_ids,stage.mistake_ids)],
            'adaptive':[{'position':position,'decision':stage.decision,
                         'selected':public_questions(stage.question_ids,stage.mistake_ids)}
                        for position,stage in adaptive.get(key,[])]})
    fields=('question_id','source_key','section_number','latest_answered_at','latest_correct',
            'block_id','stage_type','due_on','due','reason')
    detail=[{**{key:row[key] for key in fields},'due_today':row['due_on'] is not None and row['due_on']<=today}
            for row in diagnostics]
    adjustments=conn.execute('''SELECT l.section_number,p.lesson_position+1 AS position,
        p.decision->'volume_change' AS volume,p.decision#>>'{adaptation,reason}' AS reason,p.decision->'coaching' AS coaching
        FROM review_plan p JOIN review_lesson l ON l.id=p.lesson_id WHERE p.account_id=%s
        AND p.decision ? 'volume_change' ORDER BY l.study_day DESC,l.id,p.lesson_position LIMIT 8''',(owner,)).fetchall()
    automatic=strategy_evidence(conn,owner)
    return {'study_day':day,'today':today,'has_history':has_history,'blocks':blocks,'queue':detail,
            'layouts':layouts,'automatic':{**automatic,'strategy':'adaptive'},'adjustments':adjustments,
            'categories':categories,'simulation':True,'policy_version':SEMANTIC_POLICY,
            'saved_lessons':saved_review_layouts(conn,owner,status,cutoff,grant),
            'comparison':{'as_of':cutoff,'optional_status':status,'strategies':{
                name:{'stages':len(layout),'theory_transitions':sum(bool(stage['rules'] or
                    stage['reason']=='thematic_material') for stage in layout),
                    'size_changes': [len(stage['questions']) for stage in layout],
                    'optional_changes':sum(bool((stage['decision'].get('behavior') or {}).get('priority_changed') or
                        (stage['decision'].get('behavior') or {}).get('guided_theory')) for stage in layout)}
                for name,layout in layouts.items()}},
            'algorithms':{'analytical':ANALYTICAL_VERSION,'adaptive':ADAPTIVE_VERSION}}


def lock_profile(conn, owner):
    conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(owner,))


def check_exam(conn, owner):
    if conn.execute("SELECT 1 FROM exam_attempt WHERE profile_id=%s AND status='active'",(owner,)).fetchone():
        raise HTTPException(409,'Завершіть іспит перед повторенням')


def visible_lessons(conn,owner,day,section=None):
    return conn.execute('''SELECT DISTINCT ON(section_number) id,section_number,section_title,study_day,
        CASE WHEN completed_at IS NULL THEN 'active' ELSE 'complete' END AS status
        FROM review_lesson WHERE account_id=%s AND (%s::integer IS NULL OR section_number=%s)
        AND NOT EXISTS(SELECT 1 FROM study_pilot_lesson_link s WHERE s.lesson_id=review_lesson.id)
        AND (completed_at IS NULL OR study_day=%s
             OR ((completed_at AT TIME ZONE 'Europe/Kyiv')-interval '2 hours')::date=%s)
        ORDER BY section_number,(completed_at IS NULL) DESC,study_day DESC''',(owner,section,section,day,day)).fetchall()


def lesson_sections(conn,store,owner,categories):
    day=study_day(conn)
    existing=visible_lessons(conn,owner,day)
    candidates,_,has_history=queue(conn,store,owner,categories,day)
    sections={row['section_number']:row for row in existing}
    for row in standalone_runs(conn,owner):
        identity=row['section_number']
        sections.setdefault(identity,{'id':None,'section_number':identity,
            'section_title':row['section_title'],'status':'active'})
    for group in candidates:
        identity=group['section_number']
        sections.setdefault(identity,{'id':None,'section_number':identity,
            'section_title':group['section_title'],'status':'new'})
    regulation={row['number'] for row in conn.execute('''SELECT s.number FROM regulation_section s
        JOIN regulation_revision r ON r.id=s.revision_id AND r.is_current''')}
    return {'sections':[{**row,'regulation_section':row['section_number'] in regulation}
                        for _,row in sorted(sections.items())],
            'has_history':has_history or bool(existing)}


def standalone_runs(conn,owner,section=None):
    return conn.execute('''SELECT p.id,s.number AS section_number,s.title AS section_title,p.category_codes
        FROM review_plan p JOIN regulation_block b ON b.id=p.block_id
        JOIN regulation_section s ON s.id=b.section_id
        WHERE p.account_id=%s AND p.lesson_id IS NULL AND p.completed_at IS NULL AND p.run_id IS NOT NULL
          AND (%s::integer IS NULL OR s.number=%s)
        ORDER BY s.number,b.position,p.study_day''',(owner,section,section)).fetchall()


def lesson_rules(conn,identity):
    return conn.execute('SELECT * FROM review_plan WHERE lesson_id=%s ORDER BY lesson_position',(identity,)).fetchall()


def save_stages(conn,identity,owner,day,categories,stages,offset=0):
    rows=[
        (uuid4(),owner,day,None if stage.decision.get('thematic_material') else stage.block_id,
         'mistakes' if stage.mistake_ids else 'practice',stage.question_ids,
         stage.mistake_ids,categories,identity,position,Jsonb(stage.decision))
        for position,stage in enumerate(stages,offset)
    ]
    with conn.cursor() as cursor:
        cursor.executemany('''INSERT INTO review_plan(id,account_id,study_day,block_id,reason,question_ids,
            mistake_ids,category_codes,lesson_id,lesson_position,decision)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''', rows)


def lesson_progress(lesson,plans,current):
    return {
        'total':len(lesson['question_budget']) if lesson['question_budget'] else sum(len(plan['question_ids']) for plan in plans),
        'before':sum(len(plan['question_ids']) for plan in plans if plan['lesson_position']<current['lesson_position']),
        'stage':current['lesson_position']+1,'stages':len(plans),
    }


def stage_material(conn,lesson,plan):
    decision=plan['decision'] or {}
    if material:=decision.get('thematic_material'):
        return thematic_block(conn,lesson,material,plan['question_ids'],
                              (decision.get('coaching') or {}).get('state')=='difficult')
    assigned=stage_rules(plan)
    data=(plan['decision'] or {}).get('curriculum')
    rule_ids=list(dict.fromkeys(rule for rule in assigned.values() if rule is not None))
    source_bound=lesson.get('material_revision_id') is not None and (plan['decision'] or {}).get('history_queue')
    if rule_ids and source_bound:
        current=conn.execute('SELECT id FROM regulation_revision WHERE is_current').fetchone()
        if not current or current['id']!=lesson['material_revision_id']:
            rule_ids=[]
    elif rule_ids and (plan['decision'] or {}).get('history_queue'):
        verified={(row['question_id'],row['block_id']) for row in verified_links(conn,questions=plan['question_ids'])}
        # An editorial decision applies to new plans. Retain the pair already
        # assigned in an active plan when the original source still matches.
        snapshots=question_snapshots(conn,plan['question_ids'])
        reviews, editorial, decisions=link_evidence(conn,snapshots,snapshots)
        for identity, snapshot in snapshots.items():
            for row in editorial_proof(snapshot,reviews.get(identity),editorial.get(identity,())):
                verified.add((identity,row['block_id']))
            for row in decisions.get(identity,()):
                if row['question_sha256']==snapshot['sha256'] and row['block_sha256']==text_sha(row['body']):
                    verified.add((identity,row['block_id']))
        rule_ids=[rule for rule in rule_ids if all((key,rule) in verified for key,value in assigned.items() if value==rule)]
    blocks=[lesson_block(conn,lesson,rule) for rule in rule_ids]
    blocks=[block for block in blocks if block['stage_type']=='theory']
    if not blocks:
        return {**lesson_block(conn,lesson),'material':None,'rule_refs':[],'question_rules':{},'videos':[]}
    rules={}
    notes=[]
    videos={}
    coaching=(plan['decision'] or {}).get('coaching')
    if data and (decision.get('planner_policy')==SEMANTIC_POLICY and data.get('group') or
            coaching and coaching['state']=='difficult' and data.get('family')):
        notes.append(data['family']['rationale'])
    if source_bound:
        source_art=rule_artwork(conn,rule_ids,for_learning=True)
        rows=conn.execute('''SELECT b.*,s.number AS section_number FROM regulation_block b
            JOIN regulation_section s ON s.id=b.section_id WHERE b.id=ANY(%s)''',(rule_ids,)).fetchall()
        by_rule={row['id']:row for row in rows}
        for identity in rule_ids:
            rules[identity]={**by_rule[identity],'illustrations':[item for item in source_art.get(identity,[]) if item['url']]}
        records=video_records(conn,plan['question_ids'])
        snapshots=question_snapshots(conn,records)
        reviews, editorial, _=link_evidence(conn,snapshots,snapshots)
        for identity, snapshot in snapshots.items():
            checked={row['block_id']:row for row in editorial_proof(snapshot,reviews.get(identity),editorial.get(identity,()))}
            for clip in checked_clips(conn,snapshot,checked,records[identity]):
                if clip['status']=='verified' and assigned[identity] in clip['verified_rule_ids']:
                    videos[clip['video_id'],clip['start_seconds'],clip['end_seconds']]=clip
    for block in blocks:
        if source_bound:
            continue
        material=material_in(conn,block)
        for rule in material['rules']:
            rules.setdefault(rule['id'],rule)
        if material['explanation']:
            notes.append(material['explanation'])
        if clip:=block['video']:
            videos[clip['video_id'],clip['start_seconds'],clip['end_seconds']]=clip
    lead={**blocks[0],'video':next(iter(videos.values()),None)} if source_bound else blocks[0]
    refs=[{key:block[key] for key in ('block_id','section_number','locator','title','sign')} for block in blocks]
    by_id={ref['block_id']:ref for ref in refs}
    if len(blocks)>1 and data and data['title']:
        lead={**lead,'title':data['title'],'locator':None,'sign':None,'group_title':None}
    return {**lead,'rule_refs':refs,'videos':list(videos.values()),
            'question_rules':{question:by_id[rule] for question,rule in assigned.items() if rule in by_id},
            'material':{'rules':list(rules.values()),'explanation':'\n\n'.join(dict.fromkeys(notes))}}


def completed_lesson_result(conn,owner,lesson,plans):
    rows=conn.execute('''SELECT a.run_id,a.question_id,a.is_correct,q.source_key FROM review_plan p
        JOIN learning_attempt a ON a.run_id=p.run_id AND a.profile_id=p.account_id
        JOIN learning_question_ref q ON q.question_id=a.question_id
        WHERE p.lesson_id=%s AND p.account_id=%s ORDER BY p.lesson_position,a.answered_at,a.id''',
        (lesson['id'],owner)).fetchall()
    by_run={}
    for row in rows:
        by_run.setdefault(row['run_id'],[]).append(row)
    labels={}
    attention={}
    stages=[]
    for plan in plans:
        assigned=stage_rules(plan)
        decision=plan['decision'] or {}
        grouping=decision.get('curriculum',{})
        material=decision.get('thematic_material')
        failed=[row for row in by_run.get(plan['run_id'],[]) if not row['is_correct']]
        for question in failed:
            key=assigned[question['question_id']]
            if key not in labels:
                labels[key]=thematic_block(conn,lesson,material,[]) if material else lesson_block(conn,lesson,key)
            block=labels[key]
            item=attention.setdefault(key,{'title':block['title'],'sign':block['sign'],'questions':[]})
            item['questions'].append({'id':question['question_id'],'source_key':question['source_key']})
        if not failed and plan['unresolved_at_completion'] and not grouping:
            block=lesson_block(conn,lesson,plan['block_id'])
            attention.setdefault(plan['block_id'],{'title':block['title'],'sign':block['sign'],'questions':[]})
        if plan['run_id']:
            first=next(iter(assigned.values()),None)
            title=material['title'] if material else grouping.get('title') or lesson_block(conn,lesson,first)['title']
            stages.append({'run_id':plan['run_id'],'title':title})
    correct=sum(row['is_correct'] for row in rows)
    return {'correct':correct,'incorrect':len(rows)-correct,'needs_review':list(attention.values()),'stages':stages,
            'next_day':min((row['next_day'] for row in plans if row['next_day']),default=None)}


def lesson_detail(conn,owner,identity,settings,*,pilot=False,web_theory=False):
    lesson=conn.execute('''SELECT id,section_number,section_title,study_day,completed_at,algorithm_version,question_budget,material_revision_id,
        EXISTS(SELECT 1 FROM regulation_section s JOIN regulation_revision r ON r.id=s.revision_id AND r.is_current
               WHERE s.number=l.section_number) AS regulation_section
        FROM review_lesson l WHERE id=%s AND account_id=%s''',(identity,owner)).fetchone()
    if not lesson:
        raise HTTPException(404,'Заняття не знайдено')
    plans=lesson_rules(conn,identity)
    if lesson['completed_at']:
        return {**lesson,'result':completed_lesson_result(conn,owner,lesson,plans)}
    current=next((plan for plan in plans if not plan['completed_at']),None)
    if not current:
        raise LearningConflict('Заняття більше недоступне. Оновіть список повторень.')
    block=stage_material(conn,lesson,current)
    revision=lesson['material_revision_id']
    if not revision and not pilot and web_theory and block.get('material'):
        revision=next((row.get('revision_id') for row in block['material']['rules'] if row.get('revision_id')),None)
    if web_theory and (context:=web_regulation_context(conn,block,revision,source_lists=not pilot)):
        block['web_theory']=context
    plan={key:current[key] for key in PLAN_COLUMNS.split(',')}
    attempts={row['question_id'] for row in conn.execute('''SELECT question_id FROM learning_attempt
        WHERE profile_id=%s AND run_id=%s''',(owner,current['run_id']))}
    progress=lesson_progress(lesson,plans,current)
    plan['first_unanswered']=next((i for i,key in enumerate(plan['question_ids']) if key not in attempts),None)
    decision=current['decision']
    if decision and (decision.get('thematic_material') or decision.get('planner_policy')==SEMANTIC_POLICY):
        public={'theory':decision['theory'],'coaching':{'state':decision['coaching']['state']} if decision.get('coaching') else None}
        if decision.get('behavior'):
            cutoff=conn.execute('SELECT clock_timestamp() AS cutoff').fetchone()['cutoff']
            status,_,grant=consent_for_review(conn,owner,settings,cutoff,pilot=pilot)
            behavior=retained_behavior(decision,status,cutoff,grant)
            if behavior and behavior['guided_theory'] and len({item['id'] for rule in (block.get('material') or {}).get('rules',[])
                    for item in rule.get('illustrations',[])})>4:
                public['guided_theory']=True
        decision=public
    return {**lesson,'progress':{**progress,'answered':progress['before']+len(attempts)},
            'current':{**block,'plan':plan,'decision':decision}}


def demo_blocks(conn, store, owner, categories, block_id):
    blocks=conn.execute(BLOCK_SQL+' WHERE (%s::bigint IS NULL OR p.block_id=%s) ORDER BY s.number,b.position',
                        (block_id,block_id)).fetchall()
    if block_id is not None and not blocks:
        raise HTTPException(404,'Правило демопілота недоступне')
    entries=question_rows(conn,store,owner,categories,current_links(conn,block_id))
    items=[]
    for block in blocks:
        ids=sorted(row['id'] for row in entries.get(block['block_id'],()))[:2]
        if ids:
            item={**block,'question_ids':ids}
            if block_id is not None:
                item['material']=material_in(conn,block)
            items.append(item)
    return items


def schedule_review(conn,owner,plan,day):
    previous=conn.execute('SELECT step,due_on FROM review_schedule WHERE account_id=%s AND block_id=%s',
                          (owner,plan['block_id'])).fetchone()
    step=previous['step'] if previous else -1
    outcome=plan['outcome']
    if outcome=='passed' and not plan['unresolved_at_completion']:
        step=min(step+1,len(INTERVALS)-1)
        interval=INTERVALS[step]
    else:
        step=max(-1,step-1) if outcome=='mistakes' else step
        interval=1
    due=day+timedelta(days=interval)
    # Carrying an old run across days must not rewind a newer result.
    newer=conn.execute('''SELECT 1 FROM review_plan WHERE account_id=%s AND block_id=%s
        AND study_day>%s AND next_day IS NOT NULL LIMIT 1''',(owner,plan['block_id'],plan['study_day'])).fetchone()
    if newer and previous:
        due=previous['due_on']
    else:
        conn.execute('''INSERT INTO review_schedule(account_id,block_id,due_on,step) VALUES(%s,%s,%s,%s)
            ON CONFLICT(account_id,block_id) DO UPDATE SET due_on=excluded.due_on,step=excluded.step''',
            (owner,plan['block_id'],due,step))
    conn.execute('UPDATE review_plan SET next_day=%s WHERE id=%s',(due,plan['id']))
    return due


def completed_observations(conn,owner,lesson,plans):
    results={}
    for row in conn.execute('''SELECT a.run_id,a.question_id,a.is_correct FROM review_plan p
        JOIN learning_attempt a ON a.run_id=p.run_id AND a.profile_id=p.account_id
        WHERE p.lesson_id=%s AND p.account_id=%s AND p.completed_at IS NOT NULL
        ORDER BY p.lesson_position,a.answered_at,a.id''',(lesson,owner)):
        results.setdefault(row['run_id'],[]).append(row)
    history,latest={},set()
    for plan in plans:
        if not plan['completed_at']:
            continue
        assignments=stage_rules(plan)
        mistakes=set(plan['mistake_ids'])
        batch={}
        for row in results.get(plan['run_id'],[]):
            identity=assignments[row['question_id']]
            key=str(identity) if identity is not None else 'none'
            event=batch.setdefault(key,{'answered':0,'wrong':0,'repeated':0,'pair_error':False})
            event['answered']+=1
            if not row['is_correct']:
                event['wrong']+=1
                event['repeated']+=row['question_id'] in mistakes
        family=(plan['decision'] or {}).get('curriculum',{}).get('group')
        repeated_concepts=[key for key,event in batch.items() if event['wrong'] and event['repeated']]
        new_policy=(plan['decision'] or {}).get('planner_policy')==SEMANTIC_POLICY
        pair_error=bool(family and len(repeated_concepts)>=2 and sum(event['answered'] for event in batch.values())>=4
                        and (new_policy or len(batch)==2))
        for key,event in batch.items():
            event['pair_error']=pair_error and key in repeated_concepts
            history.setdefault(key,[]).append(event)
        latest=set(batch)
    return history,latest


def finish_review(conn, owner, run_id, *, pilot=False, observed_at=None):
    plan=conn.execute('SELECT * FROM review_plan WHERE run_id=%s AND account_id=%s FOR UPDATE',
                      (run_id,owner)).fetchone()
    if not plan:
        return None
    if plan['completed_at']:
        return {'outcome':plan['outcome'],'due_on':plan['next_day']}
    progress=conn.execute("""SELECT count(*) AS answered,count(*) FILTER(WHERE NOT is_correct) AS mistakes
        FROM learning_attempt WHERE run_id=%s AND profile_id=%s""",(run_id,owner)).fetchone()
    if progress['answered']!=len(plan['question_ids']):
        raise LearningConflict('Повторення не завершено. Дайте відповіді на всі запитання або збережіть і вийдіть.')
    history_queue=(plan['decision'] or {}).get('history_queue',False)
    scope=plan['question_ids'] if history_queue else [link['question_id'] for link in current_links(conn,plan['block_id'])]
    research=' AND '+research_scope(pilot,run='learning_attempt.run_id') if isinstance(pilot,str) else ''
    unresolved=conn.execute(f"""WITH latest AS (
        SELECT DISTINCT ON (question_id) question_id,is_correct FROM learning_attempt
        WHERE profile_id=%s AND question_id=ANY(%s) AND question_matches_categories(question_id,%s::text[]){research}
        ORDER BY question_id,answered_at DESC,id DESC
    ) SELECT EXISTS(SELECT 1 FROM latest WHERE NOT is_correct) AS remaining""",
        (owner,scope,plan['category_codes'])).fetchone()['remaining']
    outcome='mistakes' if progress['mistakes'] else 'passed'
    completed=conn.execute('''UPDATE review_plan SET completed_at=coalesce(%s,clock_timestamp()),outcome=%s,unresolved_at_completion=%s
        WHERE id=%s RETURNING completed_at''',(observed_at,outcome,unresolved,plan['id'])).fetchone()['completed_at']
    lesson=plan['lesson_id']
    if not lesson:
        due=schedule_review(conn,owner,{**plan,'outcome':outcome,'unresolved_at_completion':unresolved},
                            study_day(conn,completed))
        return {'outcome':outcome,'due_on':due}
    rules=lesson_rules(conn,lesson)
    future=[rule for rule in rules if not rule['completed_at']]
    if future:
        adaptive=conn.execute('SELECT algorithm_version FROM review_lesson WHERE id=%s',(lesson,)).fetchone()['algorithm_version']==ADAPTIVE_VERSION
        if adaptive and plan['decision'] and all(rule['run_id'] is None for rule in future):
            stages=[Stage(stage_identity(rule),rule['question_ids'],rule['mistake_ids'],rule['decision']) for rule in future]
            if plan['decision'].get('coaching'):
                observations,latest=completed_observations(conn,owner,lesson,rules)
                facts=rule_workload(conn,{key for stage in stages for key in curriculum(stage)['rules'] if key>0})
                updated=revise_unstarted(stages,observations,latest,facts)
            else:
                updated=adapt_blocks(stages,stage_identity(plan),progress['answered'],progress['mistakes'])
            if updated!=stages:
                conn.execute('''DELETE FROM review_plan WHERE lesson_id=%s AND lesson_position>%s
                    AND run_id IS NULL AND completed_at IS NULL''',(lesson,plan['lesson_position']))
                save_stages(conn,lesson,owner,plan['study_day'],plan['category_codes'],updated,plan['lesson_position']+1)
        return {'outcome':outcome,'due_on':None}
    if pilot:
        conn.execute('UPDATE review_lesson SET completed_at=%s WHERE id=%s',(completed,lesson))
        return {'outcome':outcome,'due_on':None}
    day=study_day(conn,completed)
    dates={}
    groups={}
    for rule in rules:
        if (rule['decision'] or {}).get('history_queue'):
            due=schedule_questions(conn,owner,rule,day)
            dates[rule['id']]=due
            conn.execute('UPDATE review_plan SET next_day=%s WHERE id=%s',(due,rule['id']))
        else:
            groups.setdefault(rule['block_id'],[]).append(rule)
    for identity,group in groups.items():
        last=group[-1]
        due=schedule_review(conn,owner,{**last,
            'outcome':'mistakes' if any(stage['outcome']=='mistakes' for stage in group) else 'passed',
        },day)
        if len(group)>1:
            conn.execute('UPDATE review_plan SET next_day=%s WHERE lesson_id=%s AND block_id=%s',
                         (due,lesson,identity))
        for rule in group:
            dates[rule['id']]=due
    conn.execute('UPDATE review_lesson SET completed_at=%s WHERE id=%s',(completed,lesson))
    due=dates[plan['id']]
    return {'outcome':outcome,'due_on':due}


def install_review_routes(router, learning, member, settings):
    install_thematic_routes(router,learning,member,check_exam)
    install_semantic_routes(router,learning,member,check_exam)

    def require_review(actor,store):
        if not has_school_access(actor,store):
            raise school_access_required()
        return actor

    @router.get('/review/blocks')
    def blocks(request:Request, store=Depends(learning)):
        member(request,store)
        with store.pool.connection() as conn:
            active={link['block_id'] for link in current_links(conn)}
            return {'blocks':sorted(active)}

    @router.get('/review')
    def plan(request:Request,response:Response,categories:list[VehicleCategory]=Query(default=[]),
             block_id:int|None=Query(default=None,gt=0,le=9223372036854775807),result:bool=False,
             resume:bool=False,store=Depends(learning)):
        actor=member(request,store,admin=True)
        with store.pool.connection() as conn,conn.transaction():
            lock_profile(conn,actor['id'])
            lock_member(conn,request,actor,admin=True)
            check_exam(conn,actor['id'])
            response.headers['Cache-Control']='no-store'
            if result and block_id is not None:
                saved=latest_result(conn,actor['id'],block_id)
                if saved:
                    return saved
            data=pilot_plan(conn,store,actor['id'],category_codes(categories),block_id)
            if resume and block_id is not None and not any(
                    row['plan'] and row['plan']['run_id'] for row in data['blocks']):
                saved=latest_result(conn,actor['id'],block_id)
                if saved:
                    return saved
            return data

    @router.get('/review/lessons')
    def sections(request:Request,response:Response,categories:list[VehicleCategory]=Query(default=[]),store=Depends(learning)):
        actor=require_review(member(request,store),store)
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            check_exam(conn,actor['id'])
            response.headers['Cache-Control']='no-store'
            return lesson_sections(conn,store,actor['id'],category_codes(categories))

    @router.post('/review/lessons/{section}/start')
    def start_lesson(section:int,request:Request,categories:list[VehicleCategory]=Query(default=[]),
                     algorithm:Literal['analytical','adaptive']|None=None,store=Depends(learning)):
        actor=require_review(member(request,store,write=True),store)
        owner=actor['id']
        with store.pool.connection() as conn,conn.transaction():
            lock_profile(conn,owner)
            require_review(lock_member(conn,request,actor),store)
            check_exam(conn,owner)
            day=study_day(conn)
            existing=visible_lessons(conn,owner,day,section)
            if existing:
                return {'id':existing[0]['id']}
            codes=category_codes(categories)
            standalone=standalone_runs(conn,owner,section)
            choice=strategy_evidence(conn,owner)
            requested=algorithm if actor['role']=='admin' else None
            coaching=not standalone and requested is None
            adaptive=not standalone and requested!='analytical'
            reason='resume_legacy' if standalone else 'administrator_comparison' if requested else choice['reason']
            groups,_,_=queue(conn,store,owner,codes,day,section)
            stages=plan_stages(conn,store,owner,codes,day,groups,settings,adaptive,reason=reason,coaching=coaching,
                               timing_collection=choice['strategy']=='adaptive') if groups else []
            if not stages and not standalone:
                raise HTTPException(409,'У цьому розділі зараз немає матеріалів для повторення')
            identity=uuid4()
            budget=[key for stage in stages for key in stage.question_ids] if adaptive else None
            conn.execute('''INSERT INTO review_lesson(id,account_id,section_number,section_title,study_day,algorithm_version,question_budget,material_revision_id)
                VALUES(%s,%s,%s,%s,%s,%s,%s,(SELECT id FROM regulation_revision WHERE is_current))''',(identity,owner,section,(standalone or groups)[0]['section_title'],day,
                    ADAPTIVE_VERSION if adaptive else ANALYTICAL_VERSION,budget))
            for position,plan in enumerate(standalone):
                conn.execute('UPDATE review_plan SET lesson_id=%s,lesson_position=%s WHERE id=%s',
                             (identity,position,plan['id']))
            save_stages(conn,identity,owner,day,codes,stages,len(standalone))
            return {'id':identity}

    @router.get('/review/lessons/{identity}')
    def read_lesson(identity:UUID,request:Request,response:Response,web_theory:bool=False,store=Depends(learning)):
        actor=require_review(member(request,store),store)
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            check_exam(conn,actor['id'])
            if conn.execute('SELECT 1 FROM study_pilot_lesson_link WHERE lesson_id=%s',(identity,)).fetchone():
                raise HTTPException(404,'Заняття не знайдено')
            response.headers['Cache-Control']='no-store'
            return lesson_detail(conn,actor['id'],identity,settings,web_theory=web_theory)

    @router.get('/review/preview/{identity}')
    def preview(identity:UUID,request:Request,response:Response,store=Depends(learning)):
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            # A regular session lookup also updates last_seen_at; preview performs no writes.
            verified_member(session_in(conn,request),admin=True)
            owner=conn.execute('''SELECT a.id,p.categories FROM learner_account a LEFT JOIN user_preference p ON p.profile_id=a.id
                WHERE a.id=%s AND a.deleted_at IS NULL''',(identity,)).fetchone()
            if not owner:
                raise HTTPException(404,'Чинний акаунт не знайдено')
            categories=category_codes(owner['categories'] or [])
            response.headers['Cache-Control']='no-store'
            return tomorrow_preview(conn,store,owner['id'],categories,settings)

    @router.get('/review/demo')
    def demo(request:Request,response:Response,categories:list[VehicleCategory]=Query(default=[]),
             block_id:int|None=Query(default=None,gt=0,le=9223372036854775807),store=Depends(learning)):
        actor=member(request,store,admin=True)
        with store.pool.connection() as conn:
            check_exam(conn,actor['id'])
            response.headers['Cache-Control']='no-store'
            return {'blocks':demo_blocks(conn,store,actor['id'],category_codes(categories),block_id)}

    @router.get('/review/demo/{block_id}/questions')
    def demo_questions(block_id:int,request:Request,response:Response,
                       categories:list[VehicleCategory]=Query(default=[]),store=Depends(learning)):
        actor=member(request,store,admin=True)
        with store.pool.connection() as conn:
            check_exam(conn,actor['id'])
            blocks=demo_blocks(conn,store,actor['id'],category_codes(categories),block_id)
            if not blocks:
                raise HTTPException(404,'Для вибраних категорій немає запитань')
        rows=store.repository.public_questions(blocks[0]['question_ids'],TestMode.practice)
        response.headers['Cache-Control']='no-store'
        return {'questions':public_images(request,rows)}

    @router.post('/review/demo/{block_id}/answer')
    def demo_answer(block_id:int,body:DemoAnswer,request:Request,response:Response,
                    categories:list[VehicleCategory]=Query(default=[]),store=Depends(learning)):
        actor=member(request,store,write=True,admin=True)
        with store.pool.connection() as conn:
            check_exam(conn,actor['id'])
            # Only currently confirmed questions for the requested rule and categories.
            rows=question_rows(conn,store,actor['id'],category_codes(categories),current_links(conn,block_id)).get(block_id,[])
            if body.question_id not in sorted(row['id'] for row in rows)[:2]:
                raise HTTPException(404,'Запитання не належить до демодобірки')
            options=conn.execute('''SELECT o.ordinal,bank_display_text(q.release_id,q.source_key,o.ordinal,o.body) AS body,o.is_correct
                FROM practice_answer_option o JOIN learning_question_ref q ON q.question_id=o.question_id WHERE o.question_id=%s''',
                                 (body.question_id,)).fetchall()
            if body.ordinal not in {option['ordinal'] for option in options}:
                raise HTTPException(422,'Варіант відповіді відсутній')
            correct=next(option for option in options if option['is_correct'])
        response.headers['Cache-Control']='no-store'
        return {'question_id':body.question_id,'selected_ordinal':body.ordinal,'is_correct':body.ordinal==correct['ordinal'],
                'correct_ordinal':correct['ordinal'],'correct_answer':{'ordinal':correct['ordinal'],'body':correct['body']},
                'history_saved':False}

    @router.post('/review/plans/{identity}/start')
    def start(identity:UUID,request:Request,store=Depends(learning)):
        actor=require_review(member(request,store,write=True),store)
        owner=actor['id']
        with store.pool.connection() as conn,conn.transaction():
            lock_profile(conn,owner)
            require_review(lock_member(conn,request,actor),store)
            check_exam(conn,owner)
            plan=conn.execute('''SELECT * FROM review_plan WHERE id=%s AND account_id=%s
                AND NOT EXISTS(SELECT 1 FROM study_pilot_lesson_link s WHERE s.lesson_id=review_plan.lesson_id)
                FOR UPDATE''',(identity,owner)).fetchone()
            if not plan:
                raise HTTPException(404,'Добірку не знайдено')
            if plan['completed_at']:
                raise HTTPException(409,'Це повторення вже завершено')
            if plan['lesson_id'] and conn.execute('''SELECT 1 FROM review_plan WHERE lesson_id=%s
                    AND lesson_position<%s AND completed_at IS NULL''',(plan['lesson_id'],plan['lesson_position'])).fetchone():
                raise HTTPException(409,'Спочатку завершіть попереднє правило заняття')
            run=plan['run_id']
            if run is None:
                if plan['decision'] and not plan['decision'].get('history_queue') and not set(plan['question_ids']).issubset(
                        {link['question_id'] for link in current_links(conn,plan['block_id'])}):
                    raise LearningConflict('Перевірені зв’язки правила змінилися. Повідомте адміністратора.')
                if not plan['lesson_id']:
                    if plan['study_day']!=study_day(conn):
                        raise HTTPException(409,'Навчальний день змінився. Відкрийте актуальну добірку')
                    links=current_links(conn,plan['block_id'])
                    rows=question_rows(conn,store,owner,plan['category_codes'],links).get(plan['block_id'],[])
                    if not any(row['latest_correct'] is not None for row in rows) and not conn.execute(
                            'SELECT 1 FROM review_theory_seen WHERE account_id=%s AND block_id=%s',
                            (owner,plan['block_id'])).fetchone():
                        raise HTTPException(409,'Спочатку пройдіть тест або вивчіть це правило')
                    if not set(plan['question_ids']).issubset({link['question_id'] for link in links}):
                        raise LearningConflict('Зв’язки оновилися. Оновіть план повторення')
                submission=RunRequest(request_id=identity,question_ids=plan['question_ids'],
                    categories=plan['category_codes'],size=len(plan['question_ids']))
                run=store.create_run_in(conn,owner,submission)
                conn.execute('UPDATE review_plan SET run_id=%s WHERE id=%s',(run,identity))
            record=store.run_record(conn,owner,run)
            progress=None
            if plan['lesson_id']:
                lesson=conn.execute('SELECT question_budget,algorithm_version FROM review_lesson WHERE id=%s',(plan['lesson_id'],)).fetchone()
                progress=lesson_progress(lesson,lesson_rules(conn,plan['lesson_id']),plan)
            coaching=(plan['decision'] or {}).get('coaching')
            timing_allowed=bool(progress and actor['role']=='admin' and lesson['algorithm_version']==ADAPTIVE_VERSION
                                and (not coaching or coaching['timing']['collection_allowed'])
                                and review_timing_consent(conn,owner,settings))
        payload={**store.public_run(record),'review_position':plan['position']}
        if progress:
            payload['review_progress']=progress
        if timing_allowed:
            payload['review_timing_allowed']=True
        payload['questions']=public_images(request,payload['questions'])
        return payload

    @router.put('/review/plans/{identity}/position')
    def save_position(identity:UUID,body:ReviewPosition,request:Request,store=Depends(learning)):
        actor=require_review(member(request,store,write=True),store)
        owner=actor['id']
        with store.pool.connection() as conn,conn.transaction():
            lock_profile(conn,owner)
            require_review(lock_member(conn,request,actor),store)
            plan=conn.execute('''SELECT run_id,completed_at,question_ids FROM review_plan WHERE id=%s AND account_id=%s
                AND NOT EXISTS(SELECT 1 FROM study_pilot_lesson_link s WHERE s.lesson_id=review_plan.lesson_id) FOR UPDATE''',
                              (identity,owner)).fetchone()
            if not plan or not plan['run_id']:
                raise HTTPException(404,'Розпочату добірку не знайдено')
            if plan['completed_at']:
                raise HTTPException(409,'Це повторення вже завершено')
            if body.position>=len(plan['question_ids']):
                raise HTTPException(422,'Запитання поза межами добірки')
            conn.execute('UPDATE review_plan SET position=%s WHERE id=%s',(body.position,identity))
        return {'position':body.position}

    @router.get('/review/mapping')
    def search_mapping(request:Request,response:Response,q:str=Query(default='',max_length=100),
                       status:Literal['all','needs_review','confirmed','not_found']='all',
                       offset:int=Query(default=0,ge=0,le=10000),store=Depends(learning)):
        actor=member(request,store,admin=True)
        with store.pool.connection() as conn:
            check_exam(conn,actor['id'])
            result=quality_queue(conn,q.strip(),status,offset)
        response.headers['Cache-Control']='no-store'
        return result

    @router.get('/review/mapping/question/{question_id}')
    def mapping_question(question_id:int,request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store,admin=True)
        with store.pool.connection() as conn:
            check_exam(conn,actor['id'])
            result=mapping_detail(conn,question_id)
            if result is None:
                raise HTTPException(404,'Запитання не знайдено')
        response.headers['Cache-Control']='no-store'
        return result

    @router.get('/review/mapping/rules')
    def mapping_rules(request:Request,response:Response,q:str=Query(max_length=100),store=Depends(learning)):
        actor=member(request,store,admin=True)
        with store.pool.connection() as conn:
            check_exam(conn,actor['id'])
            result=searchable_rules(conn,q.strip()) if q.strip() else []
        response.headers['Cache-Control']='no-store'
        return {'rules':result}

    @router.get('/review/mapping/rules/{block_id}')
    def mapping_rule(block_id:int,request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store,admin=True)
        with store.pool.connection() as conn:
            check_exam(conn,actor['id'])
            result=rule_details(conn,[block_id]).get(block_id)
            if result is None:
                raise HTTPException(404,'Пункт ПДР не знайдено')
        response.headers['Cache-Control']='no-store'
        return result

    @router.put('/review/mapping/{block_id}')
    def edit(block_id:int,body:PilotLinkWrite,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True,admin=True,recent=True)
        reason=body.rationale.strip()
        if len(reason)<12:
            raise HTTPException(422,'Додайте змістове обґрунтування')
        if body.status=='verified' and not (body.content_checked and body.question_sha256 and body.block_sha256):
            raise HTTPException(422,'Підтвердьте перевірку запитання, варіантів, ілюстрацій та пункту ПДР')
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,admin=True,recent=True)
            check_exam(conn,actor['id'])
            block=conn.execute('''SELECT b.body,b.revision_id,b.number,s.number AS section FROM regulation_block b
                JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current
                JOIN regulation_section s ON s.id=b.section_id
                WHERE b.id=%s AND b.kind NOT IN ('editorial','group') FOR SHARE OF b,r''',
                (block_id,)).fetchone()
            if not block:
                raise HTTPException(404,'Пункт ПДР не знайдено')
            if body.status=='verified' and block['section']==1 and block['number']=='1.10':
                raise HTTPException(422,'Виберіть конкретне визначення з пункту 1.10')
            conn.execute('SELECT question_id FROM learning_question_ref WHERE question_id=%s FOR UPDATE',(body.question_id,))
            try: question=question_snapshot(conn,body.question_id)
            except ValueError:
                raise HTTPException(404,'Запитання не знайдено') from None
            block_sha=text_sha(block['body'])
            if ((body.question_sha256 and body.question_sha256!=question['sha256'])
                    or (body.block_sha256 and body.block_sha256!=block_sha)):
                raise HTTPException(409,'Джерело змінилося. Відкрийте запитання повторно.')
            previous=conn.execute('''SELECT kind,status,rationale,question_sha256,block_sha256
                FROM review_pilot_link WHERE block_id=%s AND question_id=%s''',(block_id,body.question_id)).fetchone()
            demoted=[]
            if body.status=='verified' and body.kind=='primary':
                demoted=[row['block_id'] for row in conn.execute('''UPDATE review_pilot_link l SET kind='additional'
                    FROM regulation_block b WHERE l.block_id=b.id AND l.question_id=%s AND l.block_id<>%s
                    AND b.revision_id=%s AND l.status='verified' AND l.kind='primary' RETURNING l.block_id''',
                    (body.question_id,block_id,block['revision_id']))]
            conn.execute('''INSERT INTO review_pilot_link(block_id,question_id,status,kind,rationale,question_sha256,block_sha256,reviewed_by)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(block_id,question_id) DO UPDATE SET
                status=excluded.status,kind=excluded.kind,rationale=excluded.rationale,question_sha256=excluded.question_sha256,
                block_sha256=excluded.block_sha256,reviewed_by=excluded.reviewed_by,updated_at=clock_timestamp()''',
                (block_id,body.question_id,body.status,body.kind,reason,question['sha256'],block_sha,actor['id']))
            conn.execute('''INSERT INTO account_audit(actor_id,action,reason,details) VALUES(%s,'review_mapping_changed',%s,%s)''',
                (actor['id'],reason,Jsonb({'block_id':block_id,'question_id':body.question_id,'status':body.status,
                    'kind':body.kind,'revision_id':block['revision_id'],'question_sha256':question['sha256'],
                    'block_sha256':block_sha,'content_checked':body.content_checked,'previous':previous,'demoted':demoted})))
        return {'saved':True}
