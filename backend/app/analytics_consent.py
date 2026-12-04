"""Versioned opt-in and a narrowly typed sink for future timing summaries."""
import re
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .accounts import lock_member


def policy(settings):
    version=settings.analytics_policy_version.strip()
    controller=settings.analytics_controller.strip()
    email=settings.analytics_privacy_email.strip()
    days=settings.analytics_retention_days
    if not (re.fullmatch(r'[A-Za-z0-9._-]{1,40}',version) and controller and days and
            re.fullmatch(r'[\w.!+%-]+@[\w.-]+\.[A-Za-z]{2,}',email)):
        return None
    return {'version':version,'controller':controller,'email':email,'retention_days':days}


def interaction_policy(settings):
    version=settings.learning_analytics_version.strip()
    legacy_version=settings.analytics_policy_version.strip()
    if version==legacy_version or not re.fullmatch(r'[A-Za-z0-9._-]{1,40}',version):
        return None
    approved=policy(settings.model_copy(update={'analytics_policy_version':version}))
    return {**approved,'scope':'learning_interactions_v1'} if approved else None


def research_policy(settings):
    version=settings.learning_research_version.strip()
    description=settings.learning_research_description.strip()
    secret=settings.learning_research_secret
    if not (interaction_policy(settings) and description and re.fullmatch(r'[A-Za-z0-9._-]{1,40}',version)
            and version!=settings.learning_analytics_version.strip() and secret and len(secret.get_secret_value())>=32):
        return None
    return {'version':version,'description':description}


def consent_row(conn,owner):
    return conn.execute('''SELECT granted,policy_version,granted_at,withdrawn_at
        FROM analytics_consent WHERE account_id=%s''',(owner,)).fetchone()


def active(row,approved):
    return bool(row and approved and row['granted'] and row['policy_version']==approved['version'])


def record(conn,owner,granted,version,*,observed_at=None,retain_prior=False):
    current=consent_row(conn,owner)
    if granted:
        if current and current['granted'] and current['policy_version']==version:
            return
        conn.execute('''INSERT INTO analytics_consent(account_id,granted,policy_version,granted_at,withdrawn_at)
            VALUES(%s,true,%s,coalesce(%s,now()),NULL) ON CONFLICT(account_id) DO UPDATE
            SET granted=true,policy_version=excluded.policy_version,granted_at=excluded.granted_at,withdrawn_at=NULL''',(owner,version,observed_at))
    else:
        if not current or not current['granted']:
            return
        version=current['policy_version']
        conn.execute('UPDATE analytics_consent SET granted=false,withdrawn_at=now() WHERE account_id=%s',(owner,))
    if not (granted and retain_prior):
        conn.execute('DELETE FROM optional_answer_timing WHERE account_id=%s',(owner,))
        conn.execute('DELETE FROM learning_interaction WHERE account_id=%s',(owner,))
        conn.execute('DELETE FROM learning_research_consent WHERE account_id=%s',(owner,))
        conn.execute("UPDATE review_plan SET decision=decision-'behavior' WHERE account_id=%s AND decision ? 'behavior'",(owner,))
    conn.execute('''INSERT INTO analytics_consent_event(account_id,granted,policy_version,created_at)
        VALUES(%s,%s,%s,coalesce(%s,clock_timestamp()))''',(owner,granted,version,observed_at))


class ConsentWrite(BaseModel):
    model_config=ConfigDict(extra='forbid')
    granted: bool = Field(strict=True)
    policy_version: str | None = Field(default=None,max_length=40)


class AnswerTiming(BaseModel):
    model_config=ConfigDict(extra='forbid')
    attempt_id: UUID
    bucket: Literal['under_5s','5_to_15s','15_to_45s','over_45s']


def install_analytics_routes(router,learning,settings,member):
    def status(conn,owner):
        capture=interaction_policy(settings)
        approved=capture or policy(settings)
        row=consent_row(conn,owner)
        has_data=conn.execute('''SELECT EXISTS(SELECT 1 FROM optional_answer_timing WHERE account_id=%s)
            OR EXISTS(SELECT 1 FROM learning_interaction WHERE account_id=%s AND expires_at>now())
            OR EXISTS(SELECT 1 FROM learning_attempt WHERE profile_id=%s AND elapsed_ms IS NOT NULL) AS present''',
            (owner,owner,owner)).fetchone()['present']
        study=conn.execute('SELECT version,granted_at FROM learning_research_consent WHERE account_id=%s',(owner,)).fetchone()
        research=research_policy(settings)
        return {'active':active(row,approved),'policy':approved,
                'consent':row,'has_data':has_data,'capture':row['granted_at'] if active(row,capture) else None,
                'research_policy':research,'research_active':bool(study and research and study['version']==research['version']),
                'research_granted':bool(study)}

    @router.get('/analytics-consent')
    def get_consent(request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store)
        response.headers['Cache-Control']='no-store'
        with store.pool.connection() as conn:
            return status(conn,actor['id'])

    @router.put('/analytics-consent')
    def change_consent(body:ConsentWrite,request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store,write=True)
        approved=interaction_policy(settings) or policy(settings)
        if body.granted and (not approved or approved['version']!=body.policy_version):
            raise HTTPException(409,'Текст згоди змінився або політика ще недоступна. Оновіть сторінку.')
        response.headers['Cache-Control']='no-store'
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor)
            record(conn,actor['id'],body.granted,body.policy_version)
            return status(conn,actor['id'])

    @router.put('/analytics-research-consent')
    def change_research(body:ConsentWrite,request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store,write=True)
        response.headers['Cache-Control']='no-store'
        approved=research_policy(settings)
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor)
            if body.granted:
                if (not approved or approved['version']!=body.policy_version
                        or not active(consent_row(conn,actor['id']),interaction_policy(settings))):
                    raise HTTPException(409,'Потрібна чинна добровільна згода та затверджена версія умов дослідження')
                conn.execute('''INSERT INTO learning_research_consent(account_id,version) VALUES(%s,%s)
                    ON CONFLICT(account_id) DO UPDATE SET version=excluded.version,granted_at=excluded.granted_at
                    WHERE learning_research_consent.version<>excluded.version''',(actor['id'],approved['version']))
            else:
                conn.execute('DELETE FROM learning_research_consent WHERE account_id=%s',(actor['id'],))
            return status(conn,actor['id'])

    @router.post('/analytics/answer-time')
    def answer_time(body:AnswerTiming,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        owner=actor['id']
        approved=policy(settings)
        with store.pool.connection() as conn,conn.transaction():
            current_actor=lock_member(conn,request,actor)
            current=consent_row(conn,owner)
            if not active(current,approved):
                raise HTTPException(403,'Потрібна чинна згода на додаткову навчальну аналітику')
            row=conn.execute('''SELECT a.attempt_id,EXISTS(SELECT 1 FROM review_plan p
                    JOIN review_lesson l ON l.id=p.lesson_id WHERE p.run_id=a.run_id AND l.algorithm_version='adaptive-v1') AS adaptive
                FROM learning_attempt a WHERE a.profile_id=%s AND a.attempt_id=%s
                AND a.answered_at>=%s AND a.answered_at>=now()-interval '1 hour' FOR KEY SHARE''',
                (owner,body.attempt_id,current['granted_at'])).fetchone()
            if not row:
                raise HTTPException(404,'Відповідь недоступна для додаткового обліку')
            if row['adaptive'] and (not settings.adaptive_review_timing_enabled or current_actor['role']!='admin'):
                raise HTTPException(403,'Додатковий облік у цьому занятті вимкнено')
            conn.execute('''INSERT INTO optional_answer_timing(account_id,attempt_id,bucket,expires_at)
                VALUES(%s,%s,%s,now()+%s*interval '1 day') ON CONFLICT DO NOTHING''',
                (owner,body.attempt_id,body.bucket,approved['retention_days']))
        return {'accepted':True}

    @router.delete('/analytics/answer-time')
    def delete_timing(request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        owner=actor['id']
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(owner,))
            lock_member(conn,request,actor)
            record(conn,owner,False,None)
            conn.execute('DELETE FROM optional_answer_timing WHERE account_id=%s',(owner,))
            conn.execute('DELETE FROM learning_interaction WHERE account_id=%s',(owner,))
            conn.execute('DELETE FROM learning_research_consent WHERE account_id=%s',(owner,))
            conn.execute("UPDATE review_plan SET decision=decision-'behavior' WHERE account_id=%s AND decision ? 'behavior'",(owner,))
            conn.execute('UPDATE learning_attempt SET elapsed_ms=NULL WHERE profile_id=%s AND elapsed_ms IS NOT NULL',(owner,))
        return {'deleted':True}
