"""Record lecture starts and count reading time with one clock per account."""
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .accounts import lock_member
from .notification_delivery import local_day, preferences, streak

REQUIRED_MS = 180_000
MAX_GAP = timedelta(seconds=15)


class StudyTick(BaseModel):
    model_config = ConfigDict(extra='forbid')
    clock_id: UUID
    kind: Literal['theory']
    content_id: int = Field(gt=0,le=9223372036854775807)
    sequence: int = Field(ge=0,le=2147483647)
    elapsed_ms: int = Field(ge=0,le=10_000)

    @model_validator(mode='after')
    def start_without_credit(self):
        if self.sequence==0 and self.elapsed_ms:
            raise ValueError('Новий відлік починається з нуля')
        return self


class VideoStart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    content_id: int = Field(gt=0,le=9223372036854775807)


def summary(conn, owner, zone, at=None):
    today = local_day(conn,zone,at or datetime.now(timezone.utc))
    qualified = conn.execute('''SELECT 1 FROM account_learning_day
        WHERE account_id=%s AND local_day=%s AND qualified_at IS NOT NULL''',(owner,today)).fetchone() is not None
    return {'date':today,'qualified_today':qualified,
            'streak':streak(conn,owner,today if qualified else today-timedelta(days=1))}


def credit_day(conn, owner, day, elapsed_ms, end):
    if elapsed_ms<=0:
        return
    row = conn.execute('''INSERT INTO account_learning_day(account_id,local_day,reading_ms) VALUES(%s,%s,%s)
        ON CONFLICT(account_id,local_day) DO UPDATE
        SET reading_ms=least(%s,account_learning_day.reading_ms+excluded.reading_ms)
        RETURNING reading_ms,qualified_at''',(owner,day,elapsed_ms,REQUIRED_MS)).fetchone()
    if row['reading_ms']>=REQUIRED_MS and row['qualified_at'] is None:
        conn.execute('SELECT qualify_learning_day(%s,%s,%s)',(owner,day,end))


def credit_interval(conn, owner, zone, now, elapsed_ms):
    if elapsed_ms<=0:
        return
    today = local_day(conn,zone,now)
    start = now-timedelta(milliseconds=elapsed_ms)
    previous = local_day(conn,zone,start)
    if previous!=today:
        midnight = conn.execute('SELECT %s::date::timestamp AT TIME ZONE %s AS instant',(today,zone)).fetchone()['instant']
        previous_ms = min(elapsed_ms,max(0,(midnight-start)//timedelta(milliseconds=1)))
        credit_day(conn,owner,previous,previous_ms,midnight)
        elapsed_ms -= previous_ms
    credit_day(conn,owner,today,elapsed_ms,now)


def record_tick(conn, current, body):
    owner = current['id']
    clock = conn.execute('SELECT * FROM account_study_clock WHERE account_id=%s',(owner,)).fetchone()
    now = conn.execute('SELECT clock_timestamp() AS instant').fetchone()['instant']
    same_clock = clock and (clock['clock_id'],clock['session_id'],clock['content_id'])==(
        body.clock_id,current['session_id'],body.content_id)
    if body.sequence==0 and not same_clock:
        if not conn.execute('''SELECT 1 FROM regulation_section s JOIN regulation_revision r ON r.id=s.revision_id
            WHERE s.id=%s AND r.is_current''',(body.content_id,)).fetchone():
            raise HTTPException(404,'Навчальний матеріал недоступний')
        conn.execute('''INSERT INTO account_study_clock(account_id,clock_id,session_id,content_id,sequence,tick_at)
            VALUES(%s,%s,%s,%s,0,%s) ON CONFLICT(account_id) DO UPDATE SET
            clock_id=excluded.clock_id,session_id=excluded.session_id,
            content_id=excluded.content_id,sequence=0,tick_at=excluded.tick_at''',
            (owner,body.clock_id,current['session_id'],body.content_id,now))
        return {'active':True,'credited_ms':0}
    if not same_clock:
        return {'active':False,'credited_ms':0}
    if body.sequence<=clock['sequence']:
        return {'active':True,'credited_ms':0}
    interval = now-clock['tick_at']
    credited = min(body.elapsed_ms,interval//timedelta(milliseconds=1)) if timedelta(0)<interval<=MAX_GAP else 0
    conn.execute('UPDATE account_study_clock SET sequence=%s,tick_at=%s WHERE account_id=%s',(body.sequence,now,owner))
    if credited:
        credit_interval(conn,owner,preferences(conn,owner)['timezone'],now,credited)
    return {'active':True,'credited_ms':credited}


def install_streak_routes(router, learning, member):
    @router.get('/learning-streak')
    def current_streak(request: Request, store=Depends(learning)):
        actor = member(request,store)
        with store.pool.connection() as conn, conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            return summary(conn,actor['id'],preferences(conn,actor['id'])['timezone'])

    @router.post('/study-activity')
    def study_activity(body: StudyTick, request: Request, store=Depends(learning)):
        actor = member(request,store,write=True)
        with store.pool.connection() as conn, conn.transaction():
            conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(actor['id'],))
            current = lock_member(conn,request,actor)
            return record_tick(conn,current,body)

    @router.post('/study-activity/video-start')
    def video_start(body: VideoStart, request: Request, store=Depends(learning)):
        actor = member(request,store,write=True)
        with store.pool.connection() as conn, conn.transaction():
            current = lock_member(conn,request,actor)
            if not (current['school_access'] or current['role']=='admin'):
                raise HTTPException(403,'Активуйте код автошколи в «Кабінеті»')
            if not conn.execute('''SELECT 1 FROM video_lecture WHERE id=%s
                AND metadata_status IN ('youtube','needs_review') AND embedding_status<>'blocked' ''',
                (body.content_id,)).fetchone():
                raise HTTPException(404,'Відеолекція недоступна')
            owner = current['id']
            now = conn.execute('SELECT clock_timestamp() AS instant').fetchone()['instant']
            day = local_day(conn,preferences(conn,owner)['timezone'],now)
            conn.execute('INSERT INTO account_learning_day(account_id,local_day) VALUES(%s,%s) ON CONFLICT DO NOTHING',
                         (owner,day))
            conn.execute('SELECT qualify_learning_day(%s,%s,%s)',(owner,day,now))
            return {'qualified_today':True}
