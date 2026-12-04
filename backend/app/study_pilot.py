"""Pilot assignments reuse the bank, learning runs and existing lesson planner."""
import re
import secrets
from datetime import timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, StrictBool

from .accounts import digest, expire_account_sessions, lock_member, password_hash
from .analytics_consent import active, consent_row, interaction_policy, record
from .media import public_images
from .identity import has_school_access, school_access_required
from .models import AnswerRequest, RunRequest
from .personal_review import (ADAPTIVE_VERSION, ANALYTICAL_VERSION, finish_review, lesson_detail,
                              lock_profile, plan_stages, save_stages, study_day)
from .review_queue import queue
from .study_protocol import (FIXED_CONSENT_VERSION,FIXED_VERSION,FULL_CONSENT_VERSION,FULL_VERSION,
                             WEB_VERSIONS,MINORS,VERSION,assignments,verified_protocol)
from . import study_pilot_full as full

SURVEY_V1 = 'pilot-survey-v1'
SURVEY_V2 = 'pilot-survey-v2'
COMBINED_CONSENT_VERSION = 'pilot-18-combined-v1-uk'
PILOT_PASSWORD_LETTERS='ACDEFHJKMNPQRTUVWXYacdefhkmnpqrtuvwxy'
PILOT_PASSWORD_DIGITS='34679'
PILOT_PASSWORD_ALPHABET=PILOT_PASSWORD_LETTERS+PILOT_PASSWORD_DIGITS

class SurveyAge(BaseModel):
    model_config = ConfigDict(extra='forbid')
    age: Literal['16-17','18-24','25-39','40-49','50+']


class Survey(SurveyAge):
    study: Literal['never','studied','failed','passed']
    driving: Literal['never','under2','2-5','6-10','over10']
    familiarity: Literal['little','observed','training','practice']


class SurveyV2(SurveyAge):
    version: Literal[SURVEY_V2]
    study: Literal['never','self_study','driving_school','theory_exam_passed','theory_and_practical_passed']
    driving: Literal['never','practice_without_license','under2','2-5','6-10','over10']
    familiarity: Literal['rarely','occasionally','often','daily']


class Consent(BaseModel):
    version: str
    granted: StrictBool


class SurveySubmission(BaseModel):
    model_config = ConfigDict(extra='forbid')
    questionnaire: SurveyV2 | Survey | None = None
    consent: Consent | None = None
    participation: Consent | None = None
    behavior: Consent | None = None


class Admission(BaseModel):
    active: bool


def policy_fields(controller, contact, days, prefix):
    issues=[]
    if not controller.strip():issues.append(prefix+'_CONTROLLER')
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',contact.strip()):issues.append(prefix+'_CONTACT')
    if not days:issues.append(prefix+'_RETENTION_DAYS')
    return issues


class Answer(AnswerRequest):
    attempt_id: UUID
    run_id: UUID


def combined_consent(settings):
    return settings.pilot_terms_version in (COMBINED_CONSENT_VERSION,FULL_CONSENT_VERSION,FIXED_CONSENT_VERSION)


def current_protocol(settings):
    return {FULL_CONSENT_VERSION:FULL_VERSION,FIXED_CONSENT_VERSION:FIXED_VERSION}.get(settings.pilot_terms_version,VERSION)


def participation_issues(settings):
    issues=policy_fields(settings.pilot_controller,settings.pilot_contact,settings.pilot_retention_days,'PDR_PILOT')
    if not settings.pilot_terms_document.strip():
        issues.append('PDR_PILOT_TERMS_DOCUMENT')
    if settings.public_mode and not combined_consent(settings):
        issues.append('PDR_PILOT_TERMS_VERSION')
    if combined_consent(settings) and not settings.behavior_review_enabled:
        issues.append('PDR_BEHAVIOR_REVIEW_ENABLED')
    return issues


def pilot_policy(settings):
    if participation_issues(settings):
        return None
    policy = {'version':settings.pilot_terms_version,'controller':settings.pilot_controller.strip(),'contact':settings.pilot_contact.strip(),
              'retention_days':settings.pilot_retention_days,'document':settings.pilot_terms_document.strip()}
    if combined_consent(settings):
        policy['combined_consent']=True
    return policy


def behavior_policy(settings):
    terms=pilot_policy(settings)
    if terms and terms.get('combined_consent'):
        return {**terms,'email':terms['contact'],'scope':'learning_interactions_v1'}
    document=settings.pilot_behavior_document.strip()
    if not (document and settings.behavior_review_enabled and terms):
        return None
    if settings.pilot_behavior_version:
        return {'version':settings.pilot_behavior_version,'controller':terms['controller'],'email':terms['contact'],
                'retention_days':terms['retention_days'],'scope':'learning_interactions_v1','document':document}
    policy=interaction_policy(settings)
    return {**policy,'document':document} if policy else None


def temporary_password(used):
    while True:
        value=''.join(secrets.choice(PILOT_PASSWORD_ALPHABET) for _ in range(8))
        if value not in used and any(c in PILOT_PASSWORD_DIGITS for c in value) and any(c in PILOT_PASSWORD_LETTERS for c in value):
            used.add(value)
            return value


def set_participant_password(conn,owner,password,*,reissue=False):
    row=conn.execute('''UPDATE learner_account a SET password_hash=%s
        WHERE a.id=%s AND EXISTS(SELECT 1 FROM study_pilot_participant p WHERE p.account_id=a.id)
          AND a.deleted_at IS NULL AND (%s OR a.password_hash IS NULL) RETURNING id''',
        (password_hash(password),owner,reissue)).fetchone()
    if not row:
        raise RuntimeError('Pilot password update did not match an eligible account')
    if reissue:
        expire_account_sessions(conn,owner)


def provision(conn, edition, *, issue_credentials=True):
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('study-pilot-provision'))")
    for topic in verified_protocol(conn,edition):
        conn.execute('INSERT INTO study_pilot_topic VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',topic)
        stored=conn.execute('SELECT * FROM study_pilot_topic WHERE code=%s',(topic[0],)).fetchone()
        if tuple(stored.values())!=topic:
            raise HTTPException(409,'У базі вже зафіксовано іншу версію добірки')
    credentials=[]
    used=set()
    for number, order in assignments():
        alias=f'test{number}'
        existing=conn.execute('''SELECT a.id,a.password_hash FROM study_pilot_participant p
            JOIN learner_account a ON a.id=p.account_id WHERE p.alias=%s FOR UPDATE OF a''',(alias,)).fetchone()
        if existing:
            if issue_credentials and existing['password_hash'] is None:
                password=temporary_password(used)
                set_participant_password(conn,existing['id'],password)
                credentials.append({'alias':alias,'password':password})
            continue
        if conn.execute('SELECT 1 FROM learner_account WHERE login=%s',(alias,)).fetchone():
            raise HTTPException(409,'Дослідницький логін уже зайнятий')
        identity=uuid4()
        password=temporary_password(used) if issue_credentials else None
        conn.execute("INSERT INTO anonymous_profile(id,token_sha256,expires_at) VALUES(%s,%s,now()+interval '365 days')",
                     (identity,digest(secrets.token_urlsafe(32))))
        conn.execute('''INSERT INTO learner_account(id,login,password_hash,is_test,leaderboard_visible)
            VALUES(%s,%s,%s,true,false)''',(identity,alias,password_hash(password) if password else None))
        admission='reserve' if number>=16 else 'active'
        conn.execute('INSERT INTO study_pilot_participant(account_id,alias,admission,minor) VALUES(%s,%s,%s,%s)',
                     (identity,alias,admission,number in MINORS))
        for position,(code,algorithm) in enumerate(order,1):
            conn.execute('INSERT INTO study_pilot_assignment(account_id,topic_code,position,assigned) VALUES(%s,%s,%s,%s)',
                         (identity,code,position,algorithm))
        if password:
            credentials.append({'alias':alias,'password':password})
    return credentials


def enrollment_current(conn, owner, person, settings):
    policy = pilot_policy(settings)
    if (not policy or person['participation_version'] != policy['version']
            or not person['accepted_at'] or person['withdrawn_at']):
        return False
    if policy.get('combined_consent'):
        return active(consent_row(conn, owner),policy)
    return True


def participant(conn, actor, settings, *, ready=False):
    row=conn.execute('SELECT * FROM study_pilot_participant WHERE account_id=%s',(actor['id'],)).fetchone()
    if not row or row['admission']!='active':
        raise HTTPException(403,'Доступ до дослідження обмежено')
    if ready and (not row['questionnaire'] or not enrollment_current(conn,actor['id'],row,settings)):
        raise HTTPException(409,'Спочатку підтвердьте участь і заповніть анкету')
    return row


def topics_for(conn, owner):
    return conn.execute('''SELECT a.*,t.title,t.baseline,t.followup,t.section_number,t.topic_id,
        base.run_id AS baseline_run,br.finished_at AS baseline_at,
        final.run_id AS followup_run,fr.finished_at AS followup_at,l.completed_at AS reviewed_at
        FROM study_pilot_assignment a JOIN study_pilot_topic t ON t.code=a.topic_code
        LEFT JOIN study_pilot_run base ON base.account_id=a.account_id AND base.topic_code=a.topic_code AND base.phase='baseline'
            AND base.protocol_version='pilot-18-v1'
        LEFT JOIN learning_run br ON br.id=base.run_id
        LEFT JOIN study_pilot_run final ON final.account_id=a.account_id AND final.topic_code=a.topic_code AND final.phase='followup'
            AND final.protocol_version='pilot-18-v1'
        LEFT JOIN learning_run fr ON fr.id=final.run_id LEFT JOIN review_lesson l ON l.id=a.lesson_id
        WHERE a.account_id=%s ORDER BY a.position''',(owner,)).fetchall()


def state_for(row, baseline, day, now):
    if not row['baseline_at']:
        return 'baseline' if row['topic_code']==baseline else 'baseline_wait'
    if baseline:
        return 'wait'
    if row['followup_at']:
        return 'complete'
    if row['followup_due']:
        return 'followup' if row['followup_due']<=now else 'wait'
    return 'review' if row['lesson_id'] or row['review_due']<=day else 'wait'


def ordered_states(rows,day,now):
    first_baseline=next((row['topic_code'] for row in rows if not row['baseline_at']),None)
    first_review=next((row['topic_code'] for row in rows if row['baseline_at'] and not row['followup_due']),None)
    first_control=next((row['topic_code'] for row in rows if not row['followup_at'] and row['followup_due']
                       and row['followup_due']<=now),None)
    allowed={'review':first_review,'followup':None if first_review else first_control}
    for row in rows:
        code=row['topic_code']
        state=state_for(row,first_baseline,day,now)
        yield row, 'order_wait' if state in allowed and code!=allowed[state] else state


def current_phase(conn, owner, row, settings):
    if not row['lesson_id']:
        return None
    lesson=lesson_detail(conn,owner,row['lesson_id'],settings)
    current=lesson.get('current')
    if not current:
        return None
    # Participant-facing material has no algorithm, evidence, future question IDs or answer keys.
    material=current.get('material') or {}
    return {'title':current.get('title'),'rules':material.get('rules',[]),
            'progress':lesson['progress'],'plan':current['plan']['id']}


def plan_review(conn, store, settings, owner, row, day, now):
    eligible=set(row['baseline'])
    groups,_,_=queue(conn,store,owner,['B'],day,row['section_number'],pilot=True)
    groups=[{**group,'rows':[candidate for candidate in group['rows'] if candidate['id'] in eligible]} for group in groups]
    groups=[group for group in groups if group['rows']]
    requested=row['assigned']
    if not groups:
        conn.execute('''UPDATE study_pilot_assignment SET review_reason='not_needed',followup_due=baseline.finished_at+interval '168 hours'
            FROM study_pilot_run link JOIN learning_run baseline ON baseline.id=link.run_id
            WHERE study_pilot_assignment.account_id=%s AND study_pilot_assignment.topic_code=%s
              AND link.account_id=study_pilot_assignment.account_id AND link.topic_code=study_pilot_assignment.topic_code
              AND link.phase='baseline' AND link.protocol_version='pilot-18-v1' ''',(owner,row['topic_code']))
        return
    stages=plan_stages(conn,store,owner,['B'],day,groups,settings,requested!='A',reason='pilot',
                       coaching=requested!='A',behavior=requested=='C',cutoff=now,pilot=True)
    actual=requested
    reason=None
    if requested=='C' and not any(stage.decision.get('behavior') for stage in stages):
        actual='B'
        reason=next((s.decision.get('learning_state',{}).get('optional_status') for s in stages),'insufficient_samples')
    elif requested=='C' and not any(stage.decision.get('behavior',{}).get('priority_changed') for stage in stages):
        reason='signals_evaluated_no_layout_change'
    if not stages:
        raise HTTPException(409,'Не вдалося підготувати заняття з перевірених матеріалів')
    lesson=uuid4()
    budget=[key for stage in stages for key in stage.question_ids] if requested!='A' else None
    conn.execute('''INSERT INTO review_lesson(id,account_id,section_number,section_title,study_day,algorithm_version,question_budget,material_revision_id)
        VALUES(%s,%s,%s,%s,%s,%s,%s,(SELECT id FROM regulation_revision WHERE is_current))''',
        (lesson,owner,row['section_number'],row['title'],day,ANALYTICAL_VERSION if requested=='A' else ADAPTIVE_VERSION,budget))
    save_stages(conn,lesson,owner,day,['B'],stages)
    conn.execute('UPDATE study_pilot_assignment SET lesson_id=%s,actual=%s,review_reason=%s WHERE account_id=%s AND topic_code=%s',
                 (lesson,actual,reason,owner,row['topic_code']))


def run_payload(conn, store, request, owner, run, phase):
    record=store.run_record(conn,owner,run)
    data=store.public_run(record)
    data['questions']=public_images(request,data['questions'])
    if phase!='review':
        data['answers']=[{'question_id':item['question_id'],'selected_ordinal':item['selected_ordinal']} for item in data['answers']]
    return data


def summaries(conn):
    return conn.execute('''SELECT p.alias,p.admission,p.minor,p.first_login_at,p.accepted_at,p.withdrawn_at,p.questionnaire,
        p.participation_version,p.pro_granted_at,p.pro_revoked_at,p.cleared_at,
        coalesce(consent.granted,false) AS raw_consent,consent.policy_version AS analytics_version,
        consent.granted_at AS behavior_granted_at,consent.withdrawn_at AS behavior_withdrawn_at,
        last_choice.policy_version AS last_behavior_version,last_choice.granted AS last_behavior_choice,
        last_choice.created_at AS last_behavior_choice_at,
        t.code AS topic,a.position,a.assigned,a.actual,a.review_due,a.followup_due,a.review_reason,
        phase.phase,phase.run_id_count,phase.started_at,phase.finished_at,phase.answered,phase.correct,phase.seconds,
        phase.repeated_errors,phase.elapsed_days
        FROM study_pilot_participant p JOIN study_pilot_assignment a ON a.account_id=p.account_id
        JOIN study_pilot_topic t ON t.code=a.topic_code LEFT JOIN analytics_consent consent ON consent.account_id=p.account_id
        LEFT JOIN LATERAL (SELECT policy_version,granted,created_at FROM analytics_consent_event e
            WHERE e.account_id=p.account_id ORDER BY e.created_at DESC,e.id DESC LIMIT 1) last_choice ON true
        LEFT JOIN review_lesson lesson ON lesson.id=a.lesson_id
        LEFT JOIN LATERAL (
            SELECT r.phase,count(DISTINCT r.run_id) AS run_id_count,min(l.started_at) AS started_at,
                CASE WHEN r.phase='review' THEN lesson.completed_at ELSE max(l.finished_at) END AS finished_at,
                count(x.id) AS answered,count(x.id) FILTER(WHERE x.is_correct) AS correct,
                sum(duration.seconds) FILTER (WHERE x.id IS NULL OR x.id=duration.first_attempt)::int AS seconds,
                count(*) FILTER(WHERE NOT x.is_correct AND r.phase='review' AND EXISTS(SELECT 1 FROM study_pilot_run d
                    JOIN learning_attempt y ON y.run_id=d.run_id AND y.question_id=x.question_id
                    WHERE d.account_id=p.account_id AND d.topic_code=t.code AND d.phase='baseline'
                      AND d.protocol_version='pilot-18-v1' AND NOT y.is_correct)) AS repeated_errors,
                CASE WHEN r.phase='followup' THEN extract(epoch FROM (min(l.started_at)-coalesce(lesson.completed_at,
                   (SELECT before.finished_at FROM study_pilot_run prior JOIN learning_run before ON before.id=prior.run_id
                     WHERE prior.account_id=p.account_id AND prior.topic_code=t.code AND prior.phase='baseline'
                       AND prior.protocol_version='pilot-18-v1'))))/86400 END AS elapsed_days
            FROM study_pilot_run r JOIN learning_run l ON l.id=r.run_id LEFT JOIN learning_attempt x ON x.run_id=r.run_id
            CROSS JOIN LATERAL (SELECT coalesce(extract(epoch FROM (l.finished_at-l.started_at)),0) AS seconds,
                (SELECT min(y.id) FROM learning_attempt y WHERE y.run_id=l.id) AS first_attempt) duration
            WHERE r.account_id=p.account_id AND r.topic_code=t.code AND r.protocol_version='pilot-18-v1' GROUP BY r.phase
        ) phase ON true ORDER BY substring(p.alias from 5)::int,a.position,phase.phase''').fetchall()


def save_survey(conn,settings,person,owner,body,*,observed_at=None):
    approved=pilot_policy(settings)
    if not approved or person['withdrawn_at']:
        raise HTTPException(409,'Потрібне підтвердження чинних умов участі')
    if approved.get('combined_consent'):
        decision=body.consent
        if body.participation or body.behavior:
            raise HTTPException(409,'Підтвердьте єдині умови дослідження та обробки даних в оновленому застосунку')
    else:
        decision=body.participation
        if body.consent:
            raise HTTPException(409,'Єдині умови дослідження та обробки даних ще не опубліковані')
    if not decision or not decision.granted or decision.version!=approved['version']:
        raise HTTPException(409,'Потрібне підтвердження чинних умов участі')
    value=body.questionnaire.model_dump() if body.questionnaire is not None else person['questionnaire']
    if value is None:
        raise HTTPException(422,'Заповніть чотири відповіді анкети')
    if person['questionnaire'] is not None and person['questionnaire']!=value:
        raise HTTPException(409,'Анкету вже збережено')
    choice=body.behavior
    optional=behavior_policy(settings)
    if choice and choice.granted and (not optional or choice.version!=optional['version']):
        raise HTTPException(409,'Умови додаткового збору ще не затверджені або змінилися')
    stamp=conn.execute('''UPDATE study_pilot_participant SET questionnaire=coalesce(questionnaire,%s),
        accepted_at=CASE WHEN participation_version=%s THEN accepted_at ELSE coalesce(%s,clock_timestamp()) END,
        participation_version=%s WHERE account_id=%s RETURNING accepted_at''',
        (Jsonb(value),approved['version'],observed_at,approved['version'],owner)).fetchone()['accepted_at']
    save_participation_event(conn,owner,approved['version'],stamp,True)
    if approved.get('combined_consent'):
        record(conn,owner,True,approved['version'],observed_at=stamp,
               retain_prior=approved['version'] in (FULL_CONSENT_VERSION,FIXED_CONSENT_VERSION)
               and person['participation_version'] in (COMBINED_CONSENT_VERSION,FULL_CONSENT_VERSION))
        return
    if choice:
        previous=consent_row(conn,owner)
        record(conn,owner,choice.granted,choice.version,observed_at=observed_at)
        if (not choice.granted and optional and choice.version==optional['version'] and
                (not previous or not previous['granted'] or previous['policy_version']!=choice.version)):
            conn.execute('''INSERT INTO analytics_consent_event(account_id,granted,policy_version,created_at)
                SELECT %s,false,%s,coalesce(%s,clock_timestamp()) WHERE NOT EXISTS(
                    SELECT 1 FROM analytics_consent_event WHERE account_id=%s AND policy_version=%s AND NOT granted)''',
                (owner,choice.version,observed_at,owner,choice.version))
    elif person['participation_version']!=approved['version']:
        record(conn,owner,False,'')


def withdraw_participation(conn,person,owner,*,observed_at=None):
    stamp=conn.execute('''UPDATE study_pilot_participant
        SET withdrawn_at=coalesce(withdrawn_at,%s,clock_timestamp()) WHERE account_id=%s RETURNING withdrawn_at''',
        (observed_at,owner)).fetchone()['withdrawn_at']
    if person['participation_version']:
        save_participation_event(conn,owner,person['participation_version'],stamp,False)
    record(conn,owner,False,'',observed_at=stamp)


def finish_pilot_run(conn,owner,run_id,run,*,observed_at=None):
    progress=conn.execute('''SELECT count(*) AS total,count(a.id) AS answered,count(a.id) FILTER(WHERE a.is_correct) AS correct
        FROM learning_run_question q LEFT JOIN learning_attempt a ON a.run_id=q.run_id AND a.question_id=q.question_id
        WHERE q.run_id=%s''',(run_id,)).fetchone()
    if progress['total']!=progress['answered']:
        raise HTTPException(409,'Спочатку дайте відповіді на всі запитання')
    if not run['finished_at']:
        stamp=conn.execute('UPDATE learning_run SET finished_at=coalesce(%s,clock_timestamp()) WHERE id=%s RETURNING finished_at',
                           (observed_at,run_id)).fetchone()['finished_at']
        if run['phase']=='baseline':
            perfect=progress['correct']==progress['total']
            conn.execute('''UPDATE study_pilot_assignment SET review_due=%s,followup_due=%s,review_reason=%s
                WHERE account_id=%s AND topic_code=%s''',
                (study_day(conn,stamp)+timedelta(days=1),stamp+timedelta(days=7) if perfect else None,
                 'not_needed' if perfect else None,owner,run['topic_code']))
        elif run['phase']=='review':
            finish_review(conn,owner,run_id,pilot=True,observed_at=observed_at)
            conn.execute('''UPDATE study_pilot_assignment a SET followup_due=l.completed_at+interval '168 hours'
                FROM review_lesson l WHERE a.lesson_id=l.id AND l.completed_at IS NOT NULL
                AND a.account_id=%s AND a.topic_code=%s''',(owner,run['topic_code']))
    return {'correct':progress['correct'],'total':progress['total']}


def install_pilot_routes(router, learning, settings, member):
    def checked(conn, request, actor, *, ready=True):
        lock_profile(conn,actor['id'])
        current=lock_member(conn,request,actor)
        return participant(conn,current,settings,ready=ready)

    protocol=current_protocol(settings)

    def dashboard(conn, actor, store):
        person=participant(conn,actor,settings)
        policy=pilot_policy(settings)
        accepted=enrollment_current(conn,actor['id'],person,settings)
        behavior=behavior_policy(settings)
        consent=consent_row(conn,actor['id'])
        return {'alias':person['alias'],'policy':policy,'accepted':accepted,'withdrawn':bool(person['withdrawn_at']),
                'questionnaire_saved':bool(person['questionnaire']), 'behavior_policy':behavior,
                'behavior_granted':accepted and active(consent,behavior),'behavior_recorded':bool(consent and consent['granted']),
                'protocol':protocol,'topics':tasks(conn,actor['id']) if protocol==VERSION and accepted and person['questionnaire'] else [],
                'full_topics':full.public_topics(conn,store,actor['id'],protocol=protocol) if protocol in WEB_VERSIONS and accepted and person['questionnaire'] else [],
                'history':full.history(conn,actor['id'],protocol) if protocol==FIXED_VERSION else []}

    def tasks(conn, owner):
        now=conn.execute('SELECT clock_timestamp() AS now').fetchone()['now']
        day=study_day(conn,now)
        return [{'code':r['topic_code'],'title':r['title'],'state':state,
                 'review_due':r['review_due'],'followup_due':r['followup_due'],'review_needed':r['review_reason']!='not_needed'}
                for r,state in ordered_states(topics_for(conn,owner),day,now)]

    @router.get('/pilot')
    def overview(request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store)
        response.headers['Cache-Control']='no-store'
        with store.pool.connection() as conn:
            return dashboard(conn,actor,store)

    @router.put('/pilot/participation')
    def participation(body:Consent,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        if body.granted:
            raise HTTPException(409,'Підтвердьте участь у формі анкети')
        with store.pool.connection() as conn,conn.transaction():
            person=checked(conn,request,actor,ready=False)
            withdraw_participation(conn,person,actor['id'])
        return {'ok':True}

    @router.put('/pilot/behavior')
    def behavior(body:Consent,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        approved=behavior_policy(settings)
        with store.pool.connection() as conn,conn.transaction():
            if combined_consent(settings):
                if body.granted:
                    raise HTTPException(409,'Підтвердьте єдині умови дослідження в анкеті')
                person=checked(conn,request,actor,ready=False)
                withdraw_participation(conn,person,actor['id'])
                return {'ok':True}
            checked(conn,request,actor,ready=body.granted)
            if body.granted and (not approved or approved['version']!=body.version):
                raise HTTPException(409,'Умови додаткового збору ще не затверджені')
            record(conn,actor['id'],body.granted,body.version)
        return {'ok':True}

    @router.put('/pilot/survey')
    def survey(body:SurveySubmission,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        with store.pool.connection() as conn,conn.transaction():
            person=checked(conn,request,actor,ready=False)
            save_survey(conn,settings,person,actor['id'],body)
        return {'ok':True}

    def selected(conn, owner, code):
        rows=topics_for(conn,owner)
        now=conn.execute('SELECT clock_timestamp() AS now').fetchone()['now']
        day=study_day(conn,now)
        for row,state in ordered_states(rows,day,now):
            if row['topic_code']==code:
                return row,state,day,now
        raise HTTPException(404,'Тему дослідження не знайдено')

    @router.post('/pilot/topics/{code}/open')
    def open_task(code:str,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        owner=actor['id']
        with store.pool.connection() as conn,conn.transaction():
            checked(conn,request,actor)
            if protocol in WEB_VERSIONS:
                row=full.choose_topic(conn,store,owner,code,protocol=protocol)
                if row['baseline_at']:
                    return {'phase':'overview'}
                run=full.open_baseline(conn,store,owner,row)
                if not row['baseline_run']:
                    attach_run(conn,owner,code,'baseline',run,protocol=protocol)
                return {'phase':'baseline','run':full.public_run(store,request,store.run_record(conn,owner,run))}
            row,state,day,now=selected(conn,owner,code)
            if state=='review':
                require_pilot_pro(conn,request,actor,store)
                if not row['lesson_id']:
                    plan_review(conn,store,settings,owner,row,day,now)
                    row,state,_,_=selected(conn,owner,code)
                if state=='review':
                    return {'phase':'review','lesson':current_phase(conn,owner,row,settings)}
            if state not in ('baseline','followup'):
                return {'phase':'overview'}
            run=row[state+'_run']
            if not run:
                ids=row[state]
                run=store.create_run_in(conn,owner,RunRequest(request_id=uuid4(),categories=['B'],question_ids=ids,size=len(ids)))
                attach_run(conn,owner,code,state,run)
            return {'phase':state,'run':run_payload(conn,store,request,owner,run,state)}

    @router.post('/pilot/topics/{code}/repeat')
    def repeat_topic(code:str,request:Request,web_theory:bool=False,store=Depends(learning)):
        actor=member(request,store,write=True)
        with store.pool.connection() as conn,conn.transaction():
            checked(conn,request,actor)
            require_pilot_pro(conn,request,actor,store)
            if protocol not in WEB_VERSIONS:
                raise HTTPException(404,'Повторення цієї версії ще недоступне')
            row=full.choose_topic(conn,store,actor['id'],code,protocol=protocol)
            return full.open_review(conn,store,settings,actor['id'],row,protocol=protocol,web_theory=web_theory)

    @router.post('/pilot/topics/{code}/review/{plan_id}')
    def start_review(code:str,plan_id:UUID,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        owner=actor['id']
        with store.pool.connection() as conn,conn.transaction():
            checked(conn,request,actor)
            require_pilot_pro(conn,request,actor,store)
            if protocol in WEB_VERSIONS:
                row=full.choose_topic(conn,store,owner,code,protocol=protocol)
                current=(full.open_review(conn,store,settings,owner,row,protocol=protocol).get('lesson')
                         if row['review_available'] and row['lesson_id'] else None)
            else:
                row,state,_,_=selected(conn,owner,code)
                current=current_phase(conn,owner,row,settings) if state=='review' else None
            if not current or current['plan']!=plan_id:
                raise HTTPException(409,'Відкрийте поточний етап повторення')
            plan=conn.execute('SELECT run_id,question_ids FROM review_plan WHERE id=%s FOR UPDATE',(plan_id,)).fetchone()
            run=plan['run_id']
            if not run:
                ids=plan['question_ids']
                run=store.create_run_in(conn,owner,RunRequest(request_id=plan_id,categories=['B'],question_ids=ids,size=len(ids)))
                attach_run(conn,owner,code,'review',run,protocol=protocol)
                conn.execute('UPDATE review_plan SET run_id=%s WHERE id=%s',(run,plan_id))
            if protocol in WEB_VERSIONS:
                return {'phase':'review','run':full.public_run(store,request,store.run_record(conn,owner,run))}
            return {'phase':'review','run':run_payload(conn,store,request,owner,run,'review')}

    @router.post('/pilot/answer')
    def answer(body:Answer,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        owner=actor['id']
        with store.pool.connection() as conn,conn.transaction():
            checked(conn,request,actor)
            run=owned_run(conn,owner,body.run_id,protocol=protocol)
            if run['phase']=='review':require_pilot_pro(conn,request,actor,store)
            payload=store._answer(conn,owner,body,[], 'practice',pilot=True)
            if protocol in WEB_VERSIONS or run['phase']=='review':
                return payload
            return {'question_id':body.question_id,'selected_ordinal':body.selected_ordinal}

    @router.post('/pilot/runs/{run_id}/finish')
    def finish(run_id:UUID,request:Request,web_theory:bool=False,store=Depends(learning)):
        actor=member(request,store,write=True)
        owner=actor['id']
        with store.pool.connection() as conn,conn.transaction():
            checked(conn,request,actor)
            run=owned_run(conn,owner,run_id,protocol=protocol)
            if run['phase']=='review' and not run['finished_at']:require_pilot_pro(conn,request,actor,store)
            return (full.finish(conn,owner,run_id,run,protocol=protocol,web_theory=web_theory) if protocol in WEB_VERSIONS
                    else finish_pilot_run(conn,owner,run_id,run))

    @router.get('/pilot/runs/{run_id}')
    def get_full_run(run_id:UUID,request:Request,store=Depends(learning)):
        actor=member(request,store)
        owner=actor['id']
        with store.pool.connection() as conn,conn.transaction():
            checked(conn,request,actor)
            if protocol not in WEB_VERSIONS:
                raise HTTPException(404,'Навчальне завдання не знайдено')
            run=owned_run(conn,owner,run_id,protocol=protocol)
            if run['phase']=='review':require_pilot_pro(conn,request,actor,store)
            record=store.run_record(conn,owner,run_id)
        return full.public_run(store,request,record)

    @router.get('/pilot/runs/{run_id}/review')
    def inspect_full_run(run_id:UUID,request:Request,page:int=Query(1,ge=1,le=117),store=Depends(learning)):
        actor=member(request,store)
        owner=actor['id']
        with store.pool.connection() as conn,conn.transaction():
            checked(conn,request,actor)
            if protocol not in WEB_VERSIONS:
                raise HTTPException(404,'Навчальне завдання не знайдено')
            run=owned_run(conn,owner,run_id,protocol=protocol)
            if run['phase']=='review':require_pilot_pro(conn,request,actor,store)
        detail=store.completed_review(owner,run_id,page,20,pilot=True)
        detail.update(title=run['title'],topic_code=run['topic_code'])
        detail['questions']=public_images(request,detail['questions'])
        return detail

    @router.get('/pilot/history/runs/{run_id}/review')
    def inspect_history(run_id:UUID,request:Request,page:int=Query(1,ge=1,le=117),store=Depends(learning)):
        actor=member(request,store)
        owner=actor['id']
        with store.pool.connection() as conn:
            participant(conn,actor,settings)
            archived=conn.execute('''SELECT protocol_version FROM study_pilot_run
                WHERE account_id=%s AND run_id=%s AND protocol_version<>%s''',(owner,run_id,protocol)).fetchone()
            if not archived:raise HTTPException(404,'Історичне проходження не знайдено')
            run=owned_run(conn,owner,run_id,protocol=archived['protocol_version'])
        detail=store.completed_review(owner,run_id,page,20,pilot=True)
        detail.update(title=run['title']+' · '+archived['protocol_version'],topic_code=run['topic_code'])
        detail['questions']=public_images(request,detail['questions'])
        return detail

    @router.get('/admin/pilot')
    def admin_panel(request:Request,response:Response,store=Depends(learning)):
        member(request,store,admin=True)
        response.headers['Cache-Control']='no-store'
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            unissued=conn.execute('''SELECT count(*) AS n FROM study_pilot_participant p
                 JOIN learner_account a ON a.id=p.account_id WHERE a.password_hash IS NULL''').fetchone()['n']
            participation=participation_issues(settings)
            analytics=[]
            if not combined_consent(settings):
                if not (settings.pilot_behavior_version or interaction_policy(settings)):
                    analytics.append('PDR_PILOT_BEHAVIOR_VERSION')
                if not settings.pilot_behavior_document.strip():
                    analytics.append('PDR_PILOT_BEHAVIOR_DOCUMENT')
            return {**versioned_report(conn,store,settings),'policy_ready':not participation,'unissued':unissued,
                    'participation_missing':participation,'behavior_missing':analytics,'behavior_enabled':bool(behavior_policy(settings)),
                    'behavior':behavior_data(conn,settings,detail=False)}

    @router.get('/admin/pilot/export')
    def export(request:Request,response:Response,store=Depends(learning)):
        from .study_pilot_export import research_export

        member(request,store,admin=True)
        response.headers['Cache-Control']='no-store'
        response.headers['Content-Disposition']='attachment; filename="pdr-pilot.json"'
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            answers=conn.execute('''SELECT p.alias,r.topic_code,r.phase,r.protocol_version,r.run_id,
                plan.lesson_position+1 AS review_stage,q.position,q.question_id,a.selected_ordinal,a.correct_ordinal,
                a.is_correct,a.answered_at,l.started_at,l.finished_at,a.elapsed_ms,
                (SELECT sum(e.active_ms) FROM learning_interaction e WHERE e.run_id=r.run_id
                    AND e.question_id=q.question_id AND e.observed_at<=a.answered_at AND e.expires_at>now()
                    AND e.learning_stage IS NULL) AS pre_answer_active_ms,
                (SELECT sum(e.wall_ms) FROM learning_interaction e WHERE e.run_id=r.run_id
                    AND e.question_id=q.question_id AND e.observed_at<=a.answered_at AND e.expires_at>now()
                    AND e.learning_stage IS NULL) AS pre_answer_observed_wall_ms
                FROM study_pilot_run r JOIN study_pilot_participant p ON p.account_id=r.account_id
                JOIN learning_run l ON l.id=r.run_id
                JOIN learning_run_question q ON q.run_id=r.run_id
                LEFT JOIN review_plan plan ON plan.run_id=r.run_id
                LEFT JOIN learning_attempt a ON a.run_id=q.run_id AND a.question_id=q.question_id
                ORDER BY p.alias,r.protocol_version,r.topic_code,r.phase,plan.lesson_position,q.position''').fetchall()
            current_answers=[row for row in answers if row['protocol_version']==protocol] if protocol==FIXED_VERSION else answers
            events=behavior_data(conn,settings,detail=True)
            export={**versioned_report(conn,store,settings),'answers':current_answers,
                    'consent_events':consent_events(conn),
                    'behavior':[row for row in events if row['learning_stage']=='in_test'],
                    'completed_review_behavior':[row for row in events if row['learning_stage']=='completed_review'],
                    **research_export(conn,settings,behavior_policy(settings),answers,events)}
            if protocol==FIXED_VERSION:
                export['historical_answers']=[row for row in answers if row['protocol_version']!=protocol]
            if conn.execute("SELECT to_regclass('android_offline_receipt') AS name").fetchone()['name']:
                export['offline_timing']=conn.execute("""SELECT p.alias,r.topic_code,r.phase,r.protocol_version,
                    plan.lesson_position+1 AS review_stage,o.observed_at AS finished_at,o.received_at AS synchronized_at
                    FROM android_offline_receipt o JOIN learning_run l
                      ON l.profile_id=o.account_id AND l.request_id=o.operation_id
                    JOIN study_pilot_run r ON r.run_id=l.id AND r.account_id=o.account_id
                    JOIN study_pilot_participant p ON p.account_id=r.account_id
                    LEFT JOIN review_plan plan ON plan.run_id=l.id
                    WHERE o.kind='pilot-run' ORDER BY p.alias,r.topic_code,r.phase,plan.lesson_position""").fetchall()
            return export

    @router.post('/admin/pilot/provision')
    def create(request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store,write=True,admin=True,recent=True)
        response.headers['Cache-Control']='no-store'
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,admin=True,recent=True)
            try:
                return {'credentials':provision(conn,store.edition)}
            except ValueError as e:
                raise HTTPException(409,str(e)) from None

    @router.put('/admin/pilot/{alias}/admission')
    def admit(alias:str,body:Admission,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True,admin=True,recent=True)
        with store.pool.connection() as conn,conn.transaction():
            entry=conn.execute('SELECT account_id FROM study_pilot_participant WHERE alias=%s',(alias,)).fetchone()
            if not entry:
                raise HTTPException(404,'Дослідницький акаунт не знайдено')
            owner=entry['account_id']
            lock_member(conn,request,actor,owner,admin=True,recent=True)
            conn.execute('UPDATE study_pilot_participant SET admission=%s WHERE account_id=%s',
                         ('active' if body.active else 'pending',owner))
            if not body.active:
                expire_account_sessions(conn,owner)
        return {'ok':True}

    @router.put('/admin/pilot/{alias}/pro')
    def update_pro(alias:str,body:ProGrant,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True,admin=True,recent=True)
        with store.pool.connection() as conn,conn.transaction():
            entry=conn.execute('SELECT account_id FROM study_pilot_participant WHERE alias=%s',(alias,)).fetchone()
            if not entry:raise HTTPException(404,'Дослідницький акаунт не знайдено')
            owner=entry['account_id']
            lock_member(conn,request,actor,owner,admin=True,recent=True)
            changed=conn.execute('''UPDATE study_pilot_participant SET
                pro_granted_at=CASE WHEN %s THEN clock_timestamp() ELSE pro_granted_at END,
                pro_revoked_at=CASE WHEN %s THEN NULL ELSE clock_timestamp() END
                WHERE account_id=%s AND (pro_revoked_at IS NOT NULL)=%s''',(body.active,body.active,owner,body.active)).rowcount
            if changed:
                from .account_routes import audit
                audit(conn,'pilot_pro_granted' if body.active else 'pilot_pro_revoked',actor['id'],owner)
        return {'ok':True}


class ProGrant(BaseModel):
    active: bool


def save_participation_event(conn,owner,version,stamp,granted):
    conn.execute('INSERT INTO study_pilot_participation_event VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                 (owner,version,stamp,granted))


def require_pilot_pro(conn,request,actor,store):
    if not has_school_access(lock_member(conn,request,actor),store):
        raise school_access_required()


def attach_run(conn, owner, code, phase, run, *, protocol=VERSION):
    conn.execute("UPDATE learning_run SET analytics_origin='test' WHERE id=%s",(run,))
    slot='8.2' if protocol==FIXED_VERSION and code=='1' else code
    conn.execute('INSERT INTO study_pilot_run(run_id,account_id,topic_code,phase,protocol_version,assignment_topic_code) VALUES(%s,%s,%s,%s,%s,%s)',
                 (run,owner,code,phase,protocol,slot))


def owned_run(conn, owner, run_id, *, protocol=VERSION):
    run=conn.execute('''SELECT p.phase,p.topic_code,r.finished_at,coalesce(current_topic.title,t.title) AS title FROM study_pilot_run p JOIN learning_run r ON r.id=p.run_id
        LEFT JOIN study_pilot_topic t ON t.code=p.topic_code
        LEFT JOIN study_pilot_fixed_topic f ON f.code=p.topic_code AND p.protocol_version='pilot-18-v3'
        LEFT JOIN topic current_topic ON current_topic.id=f.topic_id
        WHERE p.run_id=%s AND p.account_id=%s AND p.protocol_version=%s''',(run_id,owner,protocol)).fetchone()
    if not run:
        raise HTTPException(404,'Навчальне завдання не знайдено')
    return run


def report(conn,settings):
    policy=pilot_policy(settings)
    approved=behavior_policy(settings)
    rows=summaries(conn)
    now=conn.execute('SELECT clock_timestamp() AS now').fetchone()['now']
    day=study_day(conn,now)
    states={}
    if policy:
        for person in conn.execute('''SELECT * FROM study_pilot_participant
            WHERE admission='active' AND questionnaire IS NOT NULL AND withdrawn_at IS NULL AND participation_version=%s''',
            (settings.pilot_terms_version,)).fetchall():
            if current_protocol(settings)==VERSION and enrollment_current(conn,person['account_id'],person,settings):
                states[person['alias']]={row['topic_code']:state for row,state in
                                         ordered_states(topics_for(conn,person['account_id']),day,now)}
    sync={}
    if conn.execute("SELECT to_regclass('android_offline_receipt') AS name").fetchone()['name']:
        sync={row['alias']:row['last_synced_at'] for row in conn.execute('''SELECT p.alias,max(r.received_at) AS last_synced_at
            FROM android_offline_receipt r JOIN study_pilot_participant p ON p.account_id=r.account_id
            WHERE r.kind IN ('pilot-survey','pilot-run','pilot-withdraw-behavior') GROUP BY p.alias''').fetchall()}
    for row in rows:
        granted=row.pop('raw_consent')
        version=row.pop('analytics_version')
        row['participation_current']=bool(policy and row['participation_version']==policy['version'] and not row['withdrawn_at']
            and (not policy.get('combined_consent') or granted and version==policy['version']))
        questionnaire=row['questionnaire']
        row['questionnaire_version']=questionnaire.get('version',SURVEY_V1) if questionnaire is not None else None
        row['behavior_policy_version']=row.pop('last_behavior_version') or version
        row['next_state']=states.get(row['alias'],{}).get(row['topic'])
        row['last_synced_at']=sync.get(row['alias'])
        row['behavior_granted']=bool(granted and approved and version==approved['version'] and row['participation_current'] and row['admission']=='active')
        row['accuracy']=round(100*row['correct']/row['answered'],2) if row['answered'] else None
    return rows


def versioned_report(conn,store,settings):
    protocol=current_protocol(settings)
    old=report(conn,settings)
    if protocol==VERSION:
        return {'protocol':protocol,'items':old}
    owners=conn.execute('SELECT account_id,alias FROM study_pilot_participant').fetchall()
    items={(row['alias'],row['topic']):row for row in old}
    available=None
    if owners:
        first=owners[0]['account_id']
        reference=conn.execute('SELECT code AS topic_code,topic_id FROM study_pilot_topic').fetchall()
        available=full.question_sets(conn,store,first,reference,protocol=protocol)
    for owner in owners:
        for topic in full.topics(conn,store,owner['account_id'],available,protocol=protocol):
            key=owner['alias'],topic['assignment_topic_code']
            row=items[key]
            row={**row,'topic':topic['topic_code'],'actual':topic['actual'],'review_reason':topic['reason'],'full':full.topic_view(topic),
                 'phase':None,'followup_due':None,'review_due':None,'next_state':None,'protocol_version':protocol,
                 'answered':topic['answered'],'correct':topic['correct'],
                 'accuracy':full.topic_view(topic)['baseline_accuracy'],'seconds':topic['baseline_seconds'],
                 'started_at':None,'finished_at':topic['baseline_at'],'elapsed_days':None,'repeated_errors':topic.get('repeated_errors')}
            items[key]=row
    historical=[{**row,'protocol_version':VERSION} for row in old if row['phase']]
    if protocol==FIXED_VERSION:
        for owner in owners:
            for row in full.assignments_full(conn,owner['account_id'],protocol=FULL_VERSION):
                if not row['baseline_run'] and not row['lesson_id']:continue
                measured=full.measurements(conn,row['baseline_run'],row['lesson_id']) if row['lesson_id'] else {}
                view=full.topic_view({**row,'ids':row['frozen_ids'] or [],**measured})
                historical.append({'alias':owner['alias'],'protocol_version':FULL_VERSION,
                                   'topic':row['topic_code'],'assigned':row['assigned'],'full':view})
    return {'protocol':protocol,'items':list(items.values()),'historical_items':historical}


def consent_events(conn):
    return conn.execute('''SELECT p.alias,'participation' AS scope,e.version,e.granted,e.recorded_at
        FROM study_pilot_participation_event e JOIN study_pilot_participant p ON p.account_id=e.account_id
        UNION ALL
        SELECT p.alias,'behavior',e.policy_version,e.granted,e.created_at
        FROM analytics_consent_event e JOIN study_pilot_participant p ON p.account_id=e.account_id
        ORDER BY alias,recorded_at,scope''').fetchall()


def behavior_data(conn,settings,*,detail):
    policy=behavior_policy(settings)
    if not policy:
        return []
    skipped="e.kind='move' AND (a.id IS NULL OR a.answered_at>e.observed_at)"
    backwards="e.kind='move' AND destination.position<question.position"
    fields=(f'''l.phase,e.question_id,e.destination_id,e.image_media_id,e.kind,e.observed_at,e.received_at,e.mouse_supported,
               e.wall_ms,e.active_ms,e.explanation_ms,e.image_ms,e.hover_ms,e.hovers,e.switches,e.hover_returns,
               plan.lesson_position+1 AS review_stage,({skipped}) AS skipped,({backwards}) AS backwards,
               e.run_id,e.event_id,coalesce(e.telemetry_version,1) AS telemetry_version,
               coalesce(e.learning_stage,'in_test') AS learning_stage'''
            if detail else f'''l.phase,count(*) AS events,sum(e.active_ms) AS active_ms,
               count(*) FILTER(WHERE {skipped}) AS skips,count(*) FILTER(WHERE {backwards}) AS backwards,
               count(*) FILTER(WHERE e.kind='explanation') AS explanations,
               count(*) FILTER(WHERE e.kind='image') AS images,sum(e.hovers) AS hovers''')
    order=('ORDER BY p.alias,e.observed_at,e.received_at,e.event_id' if detail else
           'GROUP BY p.alias,l.topic_code,l.phase,l.protocol_version ORDER BY p.alias,l.topic_code,l.protocol_version,l.phase')
    stage_filter='' if detail else 'AND e.learning_stage IS NULL'
    return conn.execute(f'''SELECT p.alias,l.topic_code,l.protocol_version,{fields}
        FROM learning_interaction e JOIN study_pilot_participant p ON p.account_id=e.account_id
        JOIN study_pilot_run l ON l.run_id=e.run_id AND l.account_id=e.account_id AND l.phase IN ('baseline','review')
        LEFT JOIN review_plan plan ON plan.run_id=l.run_id
        JOIN learning_run_question question ON question.run_id=e.run_id AND question.question_id=e.question_id
        LEFT JOIN learning_run_question destination ON destination.run_id=e.run_id AND destination.question_id=e.destination_id
        LEFT JOIN learning_attempt a ON a.run_id=e.run_id AND a.question_id=e.question_id
        JOIN analytics_consent c ON c.account_id=p.account_id AND c.granted AND c.policy_version=e.policy_version
        WHERE p.admission='active' AND p.withdrawn_at IS NULL AND p.participation_version=%s
          AND e.policy_version=%s AND e.observed_at>=c.granted_at AND e.expires_at>now() {stage_filter}
        {order}''',(settings.pilot_terms_version,policy['version'])).fetchall()
