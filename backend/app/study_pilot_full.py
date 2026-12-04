"""Full-topic pilot. Historical assignments and runs stay with their original protocol."""
from uuid import uuid4

from fastapi import HTTPException

from .media import public_images
from .models import RunRequest
from .modes import TestMode
from .personal_review import (ADAPTIVE_VERSION, ANALYTICAL_VERSION, finish_review, lesson_detail,
                              plan_stages, save_stages, study_day)
from .review_evidence import verified_links
from .review_queue import queue
from .study_protocol import FIXED_VERSION, FULL_VERSION, WEB_VERSIONS


def question_sets(conn, store, owner, rows, *, protocol=FULL_VERSION):
    if protocol==FIXED_VERSION:
        from .explanations import question_snapshots
        presets=conn.execute('SELECT * FROM study_pilot_fixed_topic ORDER BY code').fetchall()
        scope,args=store.scope(owner,['B'],TestMode.practice)
        requested={identity for preset in presets for identity in preset['question_ids']}
        eligible={row['id']:row for row in conn.execute(scope+' SELECT id,topic_id,source_key FROM scoped WHERE id=ANY(%s)',args+(list(requested),))}
        snapshots=question_snapshots(conn,requested)
        result={}
        if len(presets)!=3 or {preset['code'] for preset in presets}!={'1','2','33.2'}:
            raise HTTPException(409,'Неповний фіксований набір дослідження')
        for preset in presets:
            identities=preset['question_ids']
            if len(identities)!=15 or len(set(identities))!=15 or not set(identities)<=eligible.keys():
                raise HTTPException(409,'Фіксований набір дослідження потребує перевірки організатора')
            if any(eligible[identity]['topic_id']!=preset['topic_id'] or eligible[identity]['source_key']!=key
                   for identity,key in zip(identities,preset['source_keys'])):
                raise HTTPException(409,'Запитання не належить до відповідної звичайної теми дослідження')
            if any(snapshots.get(identity,{}).get('sha256')!=digest for identity,digest in zip(identities,preset['question_sha256'])):
                raise HTTPException(409,'Вміст запитання змінився. Організатор має перевірити набір дослідження')
            result[preset['code']]=identities
        return result
    scope, args = store.scope(owner, ['B'], TestMode.practice)
    signs = next((row['topic_id'] for row in rows if row['topic_code'] == '33.2'), None)
    linked = set()
    if signs is not None:
        blocks = conn.execute("""SELECT b.id FROM regulation_block b
            JOIN regulation_revision r ON r.id=b.revision_id
            WHERE r.is_current AND b.group_code='33.2' AND b.kind='clause'""").fetchall()
        if blocks:
            linked = {link['question_id'] for link in verified_links(conn, blocks={row['id'] for row in blocks})}
    direct = {row['topic_id']: row['topic_code'] for row in rows}
    ids = {code: [] for code in direct.values()}
    for item in conn.execute(scope+""" SELECT id,topic_id FROM scoped
        WHERE topic_id=ANY(%s) OR id=ANY(%s)
        ORDER BY string_to_array(split_part(source_key,':',1),'.')::integer[],split_part(source_key,':',2)::integer""",
        args+(list(direct),list(linked))):
        if item['topic_id'] in direct:
            ids[direct[item['topic_id']]].append(item['id'])
        elif item['id'] in linked:
            ids['33.2'].append(item['id'])
    return ids


def assignments_full(conn, owner, *, protocol=FULL_VERSION):
    if protocol not in WEB_VERSIONS:raise ValueError('Unknown web protocol')
    assigned=('SELECT * FROM study_pilot_fixed_assignment' if protocol==FIXED_VERSION else
        '''SELECT a.account_id,a.topic_code,a.topic_code AS assignment_topic_code,a.position,a.assigned,
            t.title,t.topic_id,t.section_number FROM study_pilot_assignment a JOIN study_pilot_topic t ON t.code=a.topic_code''')
    return conn.execute("""WITH assigned AS ("""+assigned+""") SELECT a.topic_code,a.assignment_topic_code,a.position,a.assigned,a.title,a.topic_id,a.section_number,
        full_review.lesson_id,full_review.actual,full_review.reason,l.completed_at AS reviewed_at,
        p.run_id AS baseline_run,r.finished_at AS baseline_at,
        (SELECT array_agg(q.question_id ORDER BY q.position) FROM learning_run_question q WHERE q.run_id=r.id) AS frozen_ids,
        (SELECT count(*) FROM learning_attempt WHERE run_id=r.id) AS answered,
        (SELECT count(*) FROM learning_attempt WHERE run_id=r.id AND is_correct) AS correct,
        extract(epoch FROM r.finished_at-r.started_at)::float8 AS baseline_seconds,
        EXISTS(SELECT 1 FROM study_pilot_run o WHERE o.account_id=a.account_id AND o.assignment_topic_code=a.assignment_topic_code
            AND o.protocol_version<>%s) AS has_history
        FROM assigned a
        LEFT JOIN study_pilot_run p ON p.account_id=a.account_id AND p.topic_code=a.topic_code
            AND p.protocol_version=%s AND p.phase='baseline'
        LEFT JOIN learning_run r ON r.id=p.run_id
        LEFT JOIN study_pilot_full_review full_review ON full_review.account_id=a.account_id AND full_review.topic_code=a.topic_code
            AND full_review.protocol_version=%s
        LEFT JOIN review_lesson l ON l.id=full_review.lesson_id WHERE a.account_id=%s ORDER BY a.position""",(protocol,protocol,protocol,owner)).fetchall()


def measurements(conn, baseline, lesson):
    # Compare one pair per question, using the first answer in the repeat phase.
    return conn.execute("""WITH repeat AS (
        SELECT a.*,row_number() OVER(PARTITION BY a.question_id ORDER BY p.lesson_position,a.id) AS question_order
        FROM review_plan p JOIN learning_attempt a ON a.run_id=p.run_id WHERE p.lesson_id=%s
    ), pairs AS (
        SELECT a.is_correct AS before,r.is_correct AS after FROM repeat r
        JOIN learning_attempt a ON a.run_id=%s AND a.question_id=r.question_id WHERE r.question_order=1
    )
    SELECT (SELECT coalesce(sum(cardinality(question_ids)),0) FROM review_plan WHERE lesson_id=%s) AS review_total,
        (SELECT count(*) FROM repeat) AS review_answered,
        (SELECT count(*) FROM repeat WHERE is_correct) AS review_correct,
        (SELECT count(*) FROM repeat r JOIN learning_attempt a ON a.run_id=%s AND a.question_id=r.question_id
            WHERE NOT a.is_correct AND NOT r.is_correct) AS repeated_errors,
        (SELECT sum(extract(epoch FROM r.finished_at-r.started_at))::float8 FROM review_plan p
            JOIN learning_run r ON r.id=p.run_id WHERE p.lesson_id=%s) AS review_seconds,
        count(*) AS paired_questions,count(*) FILTER(WHERE before) AS paired_before,
        count(*) FILTER(WHERE after) AS paired_after FROM pairs""",(lesson,baseline,lesson,baseline,lesson)).fetchone()


def topics(conn, store, owner, available_ids=None, *, protocol=FULL_VERSION):
    rows = assignments_full(conn, owner,protocol=protocol)
    ids = available_ids
    if ids is None:
        ids = question_sets(conn,store,owner,rows,protocol=protocol) if any(not row['frozen_ids'] for row in rows) else {}
    unlocked = bool(rows) and all(row['baseline_at'] for row in rows)
    return [{**row,'ids':row['frozen_ids'] or ids[row['topic_code']],
             'review_available':unlocked,
             **(measurements(conn,row['baseline_run'],row['lesson_id']) if row['lesson_id'] else {})} for row in rows]


def topic_view(row):
    private = ('frozen_ids','lesson_id','actual','reason','assigned','ids','topic_id','section_number','assignment_topic_code')
    paired = row.get('paired_questions',0)
    total = len(row['ids'])
    review = row.get('review_answered',0)
    return {**{key:value for key,value in row.items() if key not in private},'total':total,'code':row['topic_code'],
            'baseline_accuracy':round(100*row['correct']/total,2) if total and row['baseline_at'] else None,
            'review_accuracy':round(100*row['review_correct']/review,2) if review else None,
            'matched_before_accuracy':round(100*row['paired_before']/paired,2) if paired else None,
            'matched_after_accuracy':round(100*row['paired_after']/paired,2) if paired else None,
            'matched_delta_pp':round(100*(row['paired_after']-row['paired_before'])/paired,2) if paired else None}


def public_topics(conn, store, owner, *, protocol=FULL_VERSION):
    return [topic_view(row) for row in topics(conn,store,owner,protocol=protocol)]


def history(conn,owner,protocol):
    return conn.execute('''SELECT s.run_id AS id,s.protocol_version,s.topic_code,s.phase,r.started_at,r.finished_at,
        t.title,count(q.question_id) AS total,count(a.id) AS answered,count(a.id) FILTER(WHERE a.is_correct) AS correct
        FROM study_pilot_run s JOIN learning_run r ON r.id=s.run_id
        JOIN study_pilot_topic t ON t.code=s.topic_code
        JOIN learning_run_question q ON q.run_id=r.id
        LEFT JOIN learning_attempt a ON a.run_id=q.run_id AND a.question_id=q.question_id
        WHERE s.account_id=%s AND s.protocol_version<>%s
        GROUP BY s.run_id,s.protocol_version,s.topic_code,s.phase,r.started_at,r.finished_at,t.title
        ORDER BY s.protocol_version,r.started_at,s.run_id''',(owner,protocol)).fetchall()


def choose_topic(conn, store, owner, code, *, protocol=FULL_VERSION):
    row = next((row for row in topics(conn,store,owner,protocol=protocol) if row['topic_code']==code),None)
    if row is None:
        raise HTTPException(404,'Тему дослідження не знайдено')
    return row


def open_baseline(conn, store, owner, row):
    if not row['ids']:
        raise HTTPException(409,'Для цієї теми немає доступних запитань')
    return row['baseline_run'] or store.create_run_in(conn,owner,RunRequest(
        request_id=uuid4(),categories=['B'],question_ids=row['ids'],size=len(row['ids']),study_source='topic'))


def open_review(conn, store, settings, owner, row, *, protocol=FULL_VERSION, web_theory=False):
    if not row['review_available']:
        raise HTTPException(409,'Спочатку дайте відповіді на всі запитання трьох тем')
    identity = row['lesson_id']
    if identity is None:
        now = conn.execute('SELECT clock_timestamp() AS now').fetchone()['now']
        day = study_day(conn,now)
        blocks,_,_ = queue(conn,store,owner,['B'],day,pilot=protocol,session_questions=set(row['ids']))
        algorithm = row['assigned']
        stages = plan_stages(conn,store,owner,['B'],day,blocks,settings,algorithm!='A',reason='pilot-full-topics',
            coaching=algorithm!='A',behavior=algorithm=='C',cutoff=now,pilot=protocol)
        if not stages:
            raise HTTPException(409,'Не вдалося підготувати повторення. Спробуйте ще раз.')
        actual, reason = algorithm, None
        if algorithm=='C':
            if not any(stage.decision.get('behavior') for stage in stages):
                actual='B'
                reason=next((stage.decision.get('learning_state',{}).get('optional_status') for stage in stages),'insufficient_samples')
            elif not any(stage.decision.get('behavior',{}).get('priority_changed') for stage in stages):
                reason='signals_evaluated_no_layout_change'
        identity = uuid4()
        budget = [key for stage in stages for key in stage.question_ids] if algorithm!='A' else None
        conn.execute("""INSERT INTO review_lesson(id,account_id,section_number,section_title,study_day,
            algorithm_version,question_budget,material_revision_id,research_protocol)
            VALUES(%s,%s,%s,%s,%s,%s,%s,(SELECT id FROM regulation_revision WHERE is_current),%s)""",
            (identity,owner,row['section_number'],row['title'],day,ANALYTICAL_VERSION if algorithm=='A' else ADAPTIVE_VERSION,budget,protocol))
        save_stages(conn,identity,owner,day,['B'],stages)
        conn.execute('''INSERT INTO study_pilot_full_review(account_id,topic_code,lesson_id,actual,reason,protocol_version,assignment_topic_code)
            VALUES(%s,%s,%s,%s,%s,%s,%s)''',(owner,row['topic_code'],identity,actual,reason,protocol,row['assignment_topic_code']))
    lesson = lesson_detail(conn,owner,identity,settings,pilot=protocol,web_theory=web_theory)
    if 'result' in lesson:
        return {'phase':'overview'}
    current = lesson['current']
    plan = current['plan']
    if protocol==FIXED_VERSION and web_theory and current.get('web_theory') and not plan['run_id'] and (
            current.get('decision') or {}).get('theory')!='none':
        conn.execute('''INSERT INTO pilot_web_review_presentation(lesson_id,first_normative_context_at)
            VALUES(%s,clock_timestamp()) ON CONFLICT(lesson_id) DO UPDATE
            SET first_normative_context_at=excluded.first_normative_context_at
            WHERE pilot_web_review_presentation.first_normative_context_at IS NULL''',(identity,))
    current = {**current,'plan':{key:plan[key] for key in ('id','run_id','completed_at')}}
    return {'phase':'review','lesson':{'current':current,'progress':lesson['progress'],'plan':plan['id']}}


def public_run(store, request, record):
    payload = store.public_run(record)
    payload['questions'] = public_images(request,payload['questions'])
    return payload


def finish(conn, owner, run_id, run, *, protocol=FULL_VERSION, web_theory=False):
    if not run['finished_at']:
        missing = conn.execute("""SELECT EXISTS(SELECT 1 FROM learning_run_question q
            WHERE q.run_id=%s AND NOT EXISTS(SELECT 1 FROM learning_attempt a
                WHERE a.run_id=q.run_id AND a.question_id=q.question_id)) AS missing""",(run_id,)).fetchone()['missing']
        if missing:
            raise HTTPException(409,'Спочатку дайте відповіді на всі запитання. Прогрес збережено.')
        if run['phase']=='review':
            finish_review(conn,owner,run_id,pilot=protocol)
        conn.execute('UPDATE learning_run SET finished_at=clock_timestamp() WHERE id=%s',(run_id,))
    result={'finished':True}
    if run['phase']!='review' or protocol!=FIXED_VERSION or not web_theory:
        return result
    lesson=conn.execute('''SELECT l.id,l.completed_at FROM review_plan p JOIN review_lesson l ON l.id=p.lesson_id
        WHERE p.run_id=%s AND p.account_id=%s''',(run_id,owner)).fetchone()
    if not lesson:
        return result
    if not run['finished_at']:
        conn.execute('''INSERT INTO pilot_web_review_presentation(lesson_id,first_compact_navigation_at)
            VALUES(%s,clock_timestamp()) ON CONFLICT(lesson_id) DO UPDATE
            SET first_compact_navigation_at=excluded.first_compact_navigation_at
            WHERE pilot_web_review_presentation.first_compact_navigation_at IS NULL''',(lesson['id'],))
    if lesson['completed_at']:
        stages=conn.execute('''SELECT p.run_id,cardinality(p.question_ids) AS total,count(a.id) AS answered,
            count(a.id) FILTER (WHERE a.is_correct) AS correct
            FROM review_plan p LEFT JOIN learning_attempt a ON a.run_id=p.run_id AND a.profile_id=p.account_id
            WHERE p.lesson_id=%s AND p.account_id=%s GROUP BY p.id ORDER BY p.lesson_position''',
            (lesson['id'],owner)).fetchall()
        result['topic_result']={key:sum(stage[key] for stage in stages) for key in ('total','answered','correct')}
        result['topic_result']['stages']=stages
    return result
