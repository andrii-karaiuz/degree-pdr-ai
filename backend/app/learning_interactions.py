"""Consent-gated, idempotent interaction checkpoints for owned learning runs."""
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .accounts import lock_member, session_in, verified_member
from .analytics_consent import active, consent_row, interaction_policy

REPLAY_WINDOW = timedelta(hours=24)
Milliseconds = Annotated[int, Field(strict=True, ge=0, le=20000)]
Counter = Annotated[int, Field(strict=True, ge=0, le=1000)]
QuestionId = Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]


class Interaction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    event_id: UUID
    run_id: UUID
    question_id: QuestionId
    observed_at: AwareDatetime
    kind: Literal['view','move','sample','explanation','image','leave','theory']
    telemetry_version: Literal[2] | None = None
    learning_stage: Literal['completed_review'] | None = None
    destination_id: QuestionId | None = None
    image_media_id: QuestionId | None = None
    mouse_supported: bool | None = Field(default=None, strict=True)
    wall_ms: Milliseconds | None = None
    active_ms: Milliseconds | None = None
    explanation_ms: Milliseconds | None = None
    image_ms: Milliseconds | None = None
    hover_ms: Milliseconds | None = None
    hovers: Counter | None = None
    switches: Counter | None = None
    hover_returns: Counter | None = None

    @model_validator(mode='after')
    def valid_shape(self):
        duration=(self.wall_ms,self.active_ms)
        mouse=(self.hover_ms,self.hovers,self.switches,self.hover_returns)
        fields=(*duration,self.explanation_ms,self.image_ms,*mouse)
        if ((self.kind=='view') != (self.mouse_supported is not None)
            or (self.kind=='move') != (self.destination_id is not None)
            or (self.kind=='image') != (self.image_media_id is not None)
            or self.destination_id==self.question_id
            or (self.kind=='sample') != any(value is not None for value in fields)):
            raise ValueError('Поля не відповідають типу події')
        if (None in duration and duration!=(None,None)) or (
                self.active_ms is not None and self.active_ms>self.wall_ms):
            raise ValueError('Некоректна тривалість')
        if (None in mouse and mouse!=(None,None,None,None)) or (
                self.hovers is not None and max(self.switches,self.hover_returns)>self.hovers):
            raise ValueError('Некоректні підсумки наведень')
        if self.learning_stage and (self.telemetry_version!=2 or self.wall_ms is not None or self.hovers is not None
                or self.kind not in ('explanation','image','sample')):
            raise ValueError('Некоректна подія розбору запитань')
        return self


class Batch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: Annotated[int,Field(strict=True,ge=1,le=1)]
    grant: AwareDatetime
    events: list[Interaction] = Field(min_length=1,max_length=20)


def capture_state(conn,owner,settings):
    participant=conn.execute('''SELECT admission,participation_version,withdrawn_at,questionnaire
        FROM study_pilot_participant WHERE account_id=%s''',(owner,)).fetchone()
    if participant:
        from .study_pilot import behavior_policy
        approved=behavior_policy(settings)
        if (not approved or participant['admission']!='active' or participant['withdrawn_at'] or
                participant['participation_version']!=settings.pilot_terms_version or not participant['questionnaire']):
            return None,None
    else:
        approved=interaction_policy(settings)
    row=consent_row(conn,owner) if approved else None
    return approved,row if active(row,approved) else None


def ingest(conn,owner,approved,granted_at,events,*,offline_since=None):
    from .study_protocol import FIXED_CONSENT_VERSION,FIXED_VERSION,FULL_CONSENT_VERSION,FULL_VERSION,VERSION

    protocol={FULL_CONSENT_VERSION:FULL_VERSION,FIXED_CONSENT_VERSION:FIXED_VERSION}.get(approved['version'],VERSION)
    now=conn.execute('SELECT clock_timestamp() AS now').fetchone()['now']
    earliest=max(granted_at,now-REPLAY_WINDOW if offline_since is None else offline_since,
                 now-timedelta(days=approved['retention_days']))
    rows=[event.model_dump(mode='json') for event in events
          if earliest<=event.observed_at<=now+timedelta(seconds=5) and (offline_since is None or event.telemetry_version is None)]
    if not rows:
        return []
    return conn.execute('''WITH incoming AS (
        SELECT DISTINCT ON(event_id) * FROM jsonb_to_recordset(%s) AS e(
            event_id uuid,run_id uuid,question_id bigint,observed_at timestamptz,kind text,destination_id bigint,image_media_id bigint,
            mouse_supported boolean,wall_ms integer,active_ms integer,explanation_ms integer,image_ms integer,
            hover_ms integer,hovers integer,switches integer,hover_returns integer,telemetry_version smallint,learning_stage text)
        ORDER BY event_id
    ), valid AS (
        SELECT e.*,r.profile_id FROM incoming e
        JOIN learning_run r ON r.id=e.run_id AND r.profile_id=%s AND e.observed_at>=r.started_at
        JOIN learning_run_question q ON q.run_id=r.id AND q.question_id=e.question_id
        LEFT JOIN learning_run_question d ON d.run_id=r.id AND d.question_id=e.destination_id
        LEFT JOIN learning_attempt a ON a.run_id=r.id AND a.question_id=q.question_id
        WHERE (e.destination_id IS NULL OR d.question_id IS NOT NULL)
            AND NOT EXISTS (SELECT 1 FROM study_pilot_run p WHERE p.run_id=r.id AND p.phase='followup')
            AND (NOT EXISTS (SELECT 1 FROM study_pilot_participant p WHERE p.account_id=r.profile_id)
                OR EXISTS (SELECT 1 FROM study_pilot_run p WHERE p.run_id=r.id AND p.protocol_version=%s))
            AND (e.kind NOT IN ('explanation','theory') AND e.explanation_ms IS NULL OR a.id IS NOT NULL)
            AND (e.kind<>'image' AND e.image_ms IS NULL OR EXISTS(
                SELECT 1 FROM question_media WHERE question_id=q.question_id
                    AND (e.image_media_id IS NULL OR media_id=e.image_media_id)))
            AND CASE WHEN e.learning_stage='completed_review' THEN
                r.mode='practice' AND r.finished_at IS NOT NULL AND e.observed_at>=r.finished_at AND a.id IS NOT NULL
                    AND (NOT EXISTS (SELECT 1 FROM study_pilot_run p WHERE p.run_id=r.id)
                        OR EXISTS (SELECT 1 FROM study_pilot_run p WHERE p.run_id=r.id AND p.protocol_version=%s))
                ELSE r.finished_at IS NULL OR e.observed_at<=r.finished_at+interval '5 seconds'
                    OR r.mode='exam' AND a.id IS NOT NULL AND e.kind IN ('view','explanation','image','theory','sample')
                        AND e.wall_ms IS NULL AND e.hovers IS NULL END
    ), saved AS (
    INSERT INTO learning_interaction(account_id,event_id,run_id,question_id,destination_id,image_media_id,version,policy_version,
        observed_at,expires_at,kind,mouse_supported,wall_ms,active_ms,explanation_ms,image_ms,hover_ms,hovers,switches,hover_returns,
        telemetry_version,learning_stage)
    SELECT profile_id,event_id,run_id,question_id,destination_id,image_media_id,1,%s,least(observed_at,%s),
        CASE WHEN %s THEN least(observed_at,%s)+make_interval(days => %s) ELSE %s END,kind,mouse_supported,
        wall_ms,active_ms,explanation_ms,image_ms,hover_ms,hovers,switches,hover_returns,telemetry_version,learning_stage FROM valid
    ON CONFLICT(account_id,event_id) DO NOTHING RETURNING event_id
    )
    SELECT event_id,true AS inserted FROM saved UNION ALL
    SELECT l.event_id,false FROM learning_interaction l JOIN incoming e ON e.event_id=l.event_id
        WHERE l.account_id=%s AND l.run_id=e.run_id AND l.question_id=e.question_id AND l.kind=e.kind
          AND ROW(l.destination_id,l.image_media_id,l.mouse_supported,l.wall_ms,l.active_ms,l.explanation_ms,
                  l.image_ms,l.hover_ms,l.hovers,l.switches,l.hover_returns,l.telemetry_version,l.learning_stage) IS NOT DISTINCT FROM
              ROW(e.destination_id,e.image_media_id,e.mouse_supported,e.wall_ms,e.active_ms,e.explanation_ms,
                  e.image_ms,e.hover_ms,e.hovers,e.switches,e.hover_returns,e.telemetry_version,e.learning_stage)''',
        (Jsonb(rows),owner,protocol,FIXED_VERSION,approved['version'],now,offline_since is not None,now,approved['retention_days'],
         now+timedelta(days=approved['retention_days']),owner)).fetchall()


def install_learning_interactions(router,learning,settings,member,rate_limit):
    from .learning_analytics import overview, session_details

    @router.get('/analytics/capture')
    def capabilities(request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store)
        response.headers['Cache-Control']='no-store'
        with store.pool.connection() as conn:
            _,grant=capture_state(conn,actor['id'],settings)
            now=conn.execute('SELECT clock_timestamp() AS now').fetchone()['now']
        return {'grant':grant['granted_at'] if grant else None,'server_time':now}

    @router.post('/analytics/interactions')
    def collect(body:Batch,request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store,write=True)
        owner=actor['id']
        response.headers['Cache-Control']='no-store'
        rate_limit(store,request,'learning_interactions',str(owner),per_key=240,per_ip=1200,seconds=60)
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(owner,))
            lock_member(conn,request,actor)
            approved,grant=capture_state(conn,owner,settings)
            if not grant or body.grant!=grant['granted_at']:
                raise HTTPException(403,'Додаткова згода недійсна або змінилася')
            stored=ingest(conn,owner,approved,grant['granted_at'],body.events)
        return {'accepted':[row['event_id'] for row in stored],'inserted':sum(row['inserted'] for row in stored)}

    @router.get('/practice/current')
    def current_practice(request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store)
        response.headers['Cache-Control']='no-store'
        with store.pool.connection() as conn:
            row=conn.execute('''SELECT id FROM learning_run
                WHERE profile_id=%s AND mode='practice' AND study_source IS NOT NULL AND finished_at IS NULL
                ORDER BY started_at DESC,id DESC LIMIT 1''',(actor['id'],)).fetchone()
        return row

    def verify_admin(conn,request,identity):
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        verified_member(session_in(conn,request),admin=True)
        if not conn.execute('SELECT 1 FROM learner_account WHERE id=%s AND deleted_at IS NULL',(identity,)).fetchone():
            raise HTTPException(404,'Чинний акаунт не знайдено')

    @router.get('/admin/users/{identity}/learning-analytics')
    def admin_overview(identity:UUID,request:Request,response:Response,page:int=Query(1,ge=1,le=10000),store=Depends(learning)):
        response.headers['Cache-Control']='no-store'
        with store.pool.connection() as conn,conn.transaction():
            verify_admin(conn,request,identity)
            approved,consent=capture_state(conn,identity,settings)
            result=overview(conn,identity,page)
        return {**result,'capture':'disabled' if not approved else 'permitted' if consent else 'not_permitted'}

    @router.get('/admin/users/{identity}/learning-analytics/{run_id}')
    def admin_session(identity:UUID,run_id:UUID,request:Request,response:Response,page:int=Query(1,ge=1,le=1000),store=Depends(learning)):
        response.headers['Cache-Control']='no-store'
        with store.pool.connection() as conn,conn.transaction():
            verify_admin(conn,request,identity)
            return session_details(conn,identity,run_id,page)
