"""Signed offline assessments replayed through the unchanged pilot state machine."""
import hashlib
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .analytics_consent import active, consent_row, record
from .accounts import ACTIVE_PRO_SQL
from .answers import InvalidOption
from .learning import LearningConflict, RunNotFound
from .learning_interactions import Interaction, ingest
from .models import AnswerRequest, RunRequest
from .personal_review import study_day
from .repository import QuestionNotFound
from .study_pilot import (attach_run, behavior_policy, combined_consent, current_phase, current_protocol, enrollment_current,
                          finish_pilot_run, ordered_states, participant, pilot_policy, plan_review, save_survey,
                          SurveySubmission, topics_for, withdraw_participation)
from .study_protocol import VERSION


class Mark(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    question_id: int
    ordinal: int = Field(ge=1, le=5)
    recorded_at: AwareDatetime


class Assessment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    topic: str = Field(max_length=8)
    phase: Literal['baseline', 'followup', 'review']
    started_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    answers: list[Mark] = Field(max_length=20)
    events: list[Interaction] = Field(default_factory=list, max_length=3000)


class ResearchOperation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    lease: str = Field(max_length=1800)
    version: str = Field(max_length=160)
    claim: str = Field(max_length=6500)
    observed_at: AwareDatetime
    survey: SurveySubmission | None = None
    assessment: Assessment | None = None
    withdraw_behavior: Literal[True] | None = None


def stamp(value):
    return value.isoformat() if value else None


def signed_policy(policy):
    if not policy:
        return None
    metadata={key:value for key,value in policy.items() if key!='document'}
    return {**metadata,'document_sha256':hashlib.sha256(policy['document'].encode()).hexdigest()}


def policy_matches(claim, policy):
    expected=signed_policy(policy)
    if claim is not None and 'document_sha256' not in claim and expected and not expected.get('combined_consent'):
        # Existing v3 operations signed the policy metadata and version only.
        expected.pop('document_sha256')
    return claim==expected


def behavior_snapshot(conn, owner, settings):
    policy = behavior_policy(settings)
    row = consent_row(conn, owner)
    return stamp(row['granted_at']) if active(row,policy) else None


def can_review(conn,owner):
    return conn.execute(f"""SELECT ({ACTIVE_PRO_SQL} OR a.role='admin') AS allowed
        FROM learner_account a JOIN study_pilot_participant p ON p.account_id=a.id WHERE a.id=%s""",
        (owner,)).fetchone()['allowed']


def review_plan(conn,owner,row,settings):
    current=current_phase(conn,owner,row,settings)
    if not current:
        return None
    plan=conn.execute("""SELECT p.id,p.question_ids,p.run_id,l.algorithm_version,l.material_revision_id
        FROM review_plan p JOIN review_lesson l ON l.id=p.lesson_id WHERE p.id=%s""",(current['plan'],)).fetchone()
    return {**plan,'rules':current['rules'],'rule_ids':[rule['id'] for rule in current['rules']]}


def prepare_research(conn, store, actor, settings, now):
    if not actor.get('pilot_alias'):
        return None
    person = participant(conn,actor,settings)
    policy = pilot_policy(settings)
    if not policy or person['withdrawn_at'] or current_protocol(settings)!=VERSION:
        return None
    owner = actor['id']
    ready = bool(person['questionnaire'] and enrollment_current(conn,owner,person,settings))
    day=study_day(conn,now)
    rows=topics_for(conn,owner)
    pro=ready and can_review(conn,owner)
    for row,state in ordered_states(rows,day,now):
        if pro and state=='review' and not row['lesson_id']:
            plan_review(conn,store,settings,owner,row,day,now)
            rows=topics_for(conn,owner)
            break
    tasks = []
    for row,state in ordered_states(rows,day,now):
        task = {'code':row['topic_code'],'title':row['title'],'position':row['position'],'assigned':row['assigned'],
                'baseline_at':stamp(row['baseline_at']),'followup_at':stamp(row['followup_at']),
                'followup_due':stamp(row['followup_due']),'baseline':row['baseline'] if not row['baseline_run'] else []}
        # A previously uploaded offline draft also has a run. The client's
        # retained claim can continue that draft after applying a new APK.
        if ready and state=='followup' and not row['followup_run']:
            task['followup'] = row['followup']
        if pro and state=='review' and (plan:=review_plan(conn,owner,row,settings)) and not plan['run_id']:
            task['review']={k:v for k,v in plan.items() if k!='run_id'}
            task['review']['actual']=row['actual']
            task['review']['reason']=row['review_reason']
        tasks.append(task)
    if len(tasks)!=3:
        raise HTTPException(409,'Потрібні три зафіксовані призначення дослідження')
    return {'protocol':VERSION,'policy':policy,'behavior_policy':behavior_policy(settings),
            'accepted':stamp(person['accepted_at']) if ready else None,
            'questionnaire_saved':bool(person['questionnaire']),
            'questionnaire':person['questionnaire'] if ready else None,
            'behavior_grant':behavior_snapshot(conn,owner,settings) if ready else None,'tasks':tasks}


def conflict(message):
    raise HTTPException(409,message)


def receipt(conn, owner, operation, kind, fingerprint):
    prior=conn.execute('''SELECT kind,payload_sha256,received_at FROM android_offline_receipt
        WHERE account_id=%s AND operation_id=%s''',(owner,operation.id)).fetchone()
    if prior and (prior['kind'],prior['payload_sha256'])!=(kind,fingerprint):
        conflict('Цю завершену операцію вже збережено з іншими даними')
    return prior


def save_receipt(conn,owner,operation,kind,fingerprint):
    return conn.execute('''INSERT INTO android_offline_receipt(account_id,operation_id,kind,payload_sha256,observed_at)
        VALUES(%s,%s,%s,%s,%s) RETURNING received_at''',
        (owner,operation.id,kind,fingerprint,operation.observed_at)).fetchone()['received_at']


def replay_assessment(conn, store, settings, owner, body, claim, issued, expires, now):
    assessment=body.assessment
    start,end=assessment.started_at,assessment.finished_at
    person=participant(conn,{'id':owner},settings,ready=True)
    if combined_consent(settings) and (not claim['accepted'] or not claim['behavior_grant']
            or claim['behavior_grant']!=behavior_snapshot(conn,owner,settings)):
        conflict('Після підтвердження згоди сервером оновіть автономний профіль')
    rows=topics_for(conn,owner)
    if not issued<=start<=body.observed_at or start<person['accepted_at']:
        conflict('Початок тесту не відповідає автономному дозволу та згоді')
    if end and end!=body.observed_at:
        conflict('Час завершення тесту не збігається з часом операції')
    for row,state in ordered_states(rows,study_day(conn,start),start):
        if row['topic_code']==assessment.topic:
            break
    else:
        conflict('Тему дослідження не знайдено')
    package=next((task for task in claim['tasks'] if task['code']==assessment.topic),None)
    phase=assessment.phase
    if not package or (package['assigned'],package['position'])!=(row['assigned'],row['position']):
        conflict('Етап не входить до дозволеної добірки')
    if state!=phase or (phase=='followup' and (not row['followup_due'] or start<row['followup_due'])):
        conflict('Порядок або строк етапу змінився на сервері')
    plan=None
    if phase=='review':
        approved=package.get('review')
        plan=review_plan(conn,owner,row,settings) if can_review(conn,owner) else None
        current={k:str(v) if isinstance(v,UUID) else v for k,v in (plan or {}).items() if k not in {'run_id','rules'}}
        if (not approved or not plan or any(approved.get(k)!=v for k,v in current.items())
                or (approved['actual'],approved['reason'])!=(row['actual'],row['review_reason'])
                or (row['assigned']=='C' and behavior_snapshot(conn,owner,settings)!=claim['behavior_grant'])):
            conflict('Серверний план, згода або право на повторення змінилися')
        ids=plan['question_ids']
    else:
        ids=row[phase]
        if package.get(phase)!=ids:
            conflict('Етап не входить до дозволеної добірки')
    # A later phase must not be uploaded with a timestamp before its prerequisite.
    if phase=='baseline' and any(item['position']<row['position'] and item['baseline_at']>start for item in rows):
        conflict('Попередній тест завершено пізніше')
    answers=assessment.answers
    times=[a.recorded_at for a in answers]
    if ([a.question_id for a in answers]!=ids[:len(answers)] or len({a.id for a in answers})!=len(answers)
            or times!=sorted(times) or any(not start<=t<=body.observed_at for t in times)
            or end and len(answers)!=len(ids)):
        raise HTTPException(422,'Невідповідна послідовність або час відповідей')
    run=plan['run_id'] if plan else row[phase+'_run']
    if run:
        stored=conn.execute('SELECT request_id,started_at FROM learning_run WHERE id=%s',(run,)).fetchone()
        if stored['request_id']!=body.id or stored['started_at']!=start:
            conflict('Цей етап уже розпочато на сервері або іншому пристрої')
    else:
        run=store.create_run_in(conn,owner,RunRequest(request_id=body.id,categories=['B'],question_ids=ids,size=len(ids)))
        conn.execute('UPDATE learning_run SET started_at=%s WHERE id=%s',(start,run))
        attach_run(conn,owner,assessment.topic,phase,run)
        if plan:
            conn.execute('UPDATE review_plan SET run_id=%s WHERE id=%s',(run,plan['id']))
    previous=conn.execute('SELECT question_id,attempt_id,selected_ordinal,answered_at FROM learning_attempt WHERE run_id=%s',
                          (run,)).fetchall()
    values={(a.question_id,a.id,a.ordinal,a.recorded_at) for a in answers}
    if not {tuple(a.values()) for a in previous}<=values:
        conflict('На сервері вже є інша версія відповідей')
    for a in answers:
        store._answer(conn,owner,AnswerRequest(attempt_id=a.id,run_id=run,question_id=a.question_id,selected_ordinal=a.ordinal),
                      [],'practice',pilot=True,practice_recorded_at=a.recorded_at)
    if not end:
        return None
    events=assessment.events
    if events and phase!='followup':
        policy=behavior_policy(settings)
        consent=consent_row(conn,owner)
        if active(consent,policy) and stamp(consent['granted_at'])==claim['behavior_grant']:
            eligible=[e.model_copy(update={'run_id':run}) for e in events
                      if e.run_id==body.id and start<=e.observed_at<=end
                      and e.kind in {'view','sample','move','image','leave','explanation','theory'}
                      and not e.mouse_supported and e.hovers is None
                      and (phase=='review' or e.explanation_ms is None and e.kind not in {'explanation','theory'})]
            ingest(conn,owner,policy,consent['granted_at'],eligible,offline_since=issued)
    return finish_pilot_run(conn,owner,run,{'phase':phase,'topic_code':assessment.topic,'finished_at':None},observed_at=end)


def replay_research(conn,store,settings,owner,body,claim,issued,expires,now,encode):
    person=participant(conn,{'id':owner},settings)
    if (claim['protocol']!=VERSION or not policy_matches(claim['policy'],pilot_policy(settings))
            or person['cleared_at'] and person['cleared_at']>=issued
            or not issued<=body.observed_at<=min(expires,now)):
        conflict('Умови участі або строк автономного дозволу змінилися')
    operations=[body.survey is not None,body.assessment is not None,body.withdraw_behavior is not None]
    if sum(operations)!=1:
        raise HTTPException(422,'Очікується одна операція дослідження')
    kind=('pilot-survey','pilot-run','pilot-withdraw-behavior')[operations.index(True)]
    # Revocation can strip optional events after the server committed a result
    # but before the phone received its acknowledgement.
    excluded={'claim':True,'lease':True,'assessment':{'events'}}
    if body.survey and body.survey.consent is None:
        excluded['survey']={'consent'}
    fingerprint=hashlib.sha256(encode(body.model_dump(exclude=excluded))).hexdigest()
    prior=receipt(conn,owner,body,kind,fingerprint)
    if prior:
        return {'id':body.id,'saved':True,'received_at':prior['received_at']}
    if person['withdrawn_at']:
        conflict('Участь у дослідженні припинено')
    if body.survey:
        if claim['accepted'] or person['accepted_at'] and person['accepted_at']>=issued:
            conflict('Після підготовки телефона анкету вже підтверджено на сервері')
        if body.survey.behavior and body.survey.behavior.granted and not policy_matches(claim['behavior_policy'],behavior_policy(settings)):
            conflict('Політика додаткового збору змінилася')
        save_survey(conn,settings,person,owner,body.survey,observed_at=body.observed_at)
    elif body.withdraw_behavior:
        grant=behavior_snapshot(conn,owner,settings)
        if grant and (grant!=claim['behavior_grant'] and datetime.fromisoformat(grant)>body.observed_at):
            conflict('На сервері є новіша згода')
        if combined_consent(settings):
            withdraw_participation(conn,person,owner,observed_at=body.observed_at)
        else:
            record(conn,owner,False,'')
    else:
        try:
            result=replay_assessment(conn,store,settings,owner,body,claim,issued,expires,now)
        except (LearningConflict, QuestionNotFound, RunNotFound, InvalidOption) as error:
            raise HTTPException(409,'Результат потребує звірки із серверним проходженням') from error
        if result is None:
            return {'id':body.id,'saved':False,'received_at':now}
    return {'id':body.id,'saved':True,'received_at':save_receipt(conn,owner,body,kind,fingerprint)}
