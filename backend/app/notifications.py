"""Authenticated notification inbox, preferences and announcement publication."""
import re
from datetime import time
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .accounts import lock_member
from .notification_delivery import DISMISSIBLE, preferences


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class PreferenceChange(Input):
    reminders: bool
    reminder_time: time
    forum_replies: bool
    achievements: bool
    news: bool

    @field_validator('reminder_time')
    @classmethod
    def daytime(cls, value):
        if value.tzinfo or value.second or value.microsecond or not time(8)<=value<=time(21):
            raise ValueError('Доступний час від 08:00 до 21:00')
        return value


AnnouncementKind = Literal['news','materials','update','promotion']
Audience = Literal['all','basic','pro']
INTERNAL_LINK = re.compile(
    r'#(?:tests(?:/(?:topics|mistakes))?|exam|theory(?:/(?:read|videos))?'
    r'|parameters(?:/(?:settings|notifications|profile|categories|leaderboard|forum(?:/[0-9a-f-]{36})?))?)'
)


class Announcement(Input):
    category: AnnouncementKind
    audience: Audience
    title: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=3, max_length=1500)
    href: str | None = Field(default=None, max_length=400)

    @field_validator('href')
    @classmethod
    def safe_destination(cls, href):
        if not href:
            return None
        if INTERNAL_LINK.fullmatch(href):
            return href
        if any(char.isspace() or ord(char)<32 or char=='\\' for char in href):
            raise ValueError('Вкажіть внутрішній шлях або посилання HTTPS')
        try:
            parsed = urlsplit(href)
            if parsed.scheme=='https' and parsed.hostname and not parsed.username and not parsed.password:
                return href
        except ValueError:
            pass
        raise ValueError('Вкажіть внутрішній шлях або посилання HTTPS')


class Publication(Announcement):
    id: UUID


AUDIENCE_SQL = '''FROM learner_account a JOIN account_notification_settings p ON p.account_id=a.id
    WHERE a.deleted_at IS NULL AND NOT a.is_test AND (a.blocked_until IS NULL OR a.blocked_until<=now()) AND p.news
      AND (%s='all' OR (a.role='learner' AND (a.school_access AND
        (a.school_until IS NULL OR a.school_until>now()))=(%s='pro')))'''
CAN_VIEW = "account_id=%s AND dismissed_at IS NULL AND (category<>'admin' OR %s)"


def install_notification_routes(router, learning, member):
    @router.get('/notifications')
    def inbox(request: Request, unread: bool = False, before: int | None = Query(default=None,ge=1,le=9223372036854775807),
              limit: int = Query(default=25,ge=1,le=50), store=Depends(learning)):
        actor = member(request,store)
        args = (actor['id'],actor['role']=='admin')
        with store.pool.connection() as conn, conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            snapshot = conn.execute('''SELECT
                count(*) FILTER (WHERE dismissed_at IS NULL AND read_at IS NULL) AS unread_count,
                greatest(max(created_at),max(read_at),max(dismissed_at)) AS updated_at
                FROM account_notification WHERE account_id=%s AND (category<>'admin' OR %s)''',args).fetchone()
            rows = conn.execute(f'''SELECT id,category,title,body,href,created_at,read_at,category=ANY(%s) AS dismissible
                FROM account_notification WHERE {CAN_VIEW} AND (NOT %s OR read_at IS NULL)
                AND id<coalesce(%s::bigint,9223372036854775807) ORDER BY id DESC LIMIT %s''',
                (list(DISMISSIBLE),*args,unread,before,limit+1)).fetchall()
        items = rows[:limit]
        return {**snapshot,'items':items,'next':items[-1]['id'] if len(rows)>limit else None}

    @router.post('/notifications/read')
    def read_all(request: Request, store=Depends(learning)):
        actor = member(request,store,write=True)
        with store.pool.connection() as conn, conn.transaction():
            current = lock_member(conn,request,actor)
            conn.execute(f'UPDATE account_notification SET read_at=now() WHERE {CAN_VIEW} AND read_at IS NULL',
                         (current['id'],current['role']=='admin'))
        return {'ok':True}

    @router.post('/notifications/{notice_id:int}/read')
    def read_notice(notice_id: int, request: Request, store=Depends(learning)):
        actor = member(request,store,write=True)
        with store.pool.connection() as conn, conn.transaction():
            current = lock_member(conn,request,actor)
            row = conn.execute(f'''UPDATE account_notification SET read_at=coalesce(read_at,now())
                WHERE {CAN_VIEW} AND id=%s RETURNING read_at''',
                (current['id'],current['role']=='admin',notice_id)).fetchone()
        if row is None:
            raise HTTPException(404,'Сповіщення не знайдено')
        return row

    @router.delete('/notifications/{notice_id:int}')
    def dismiss(notice_id: int, request: Request, store=Depends(learning)):
        actor = member(request,store,write=True)
        with store.pool.connection() as conn, conn.transaction():
            current = lock_member(conn,request,actor)
            row = conn.execute(f'''UPDATE account_notification SET dismissed_at=coalesce(dismissed_at,now())
                WHERE {CAN_VIEW} AND id=%s AND category=ANY(%s) RETURNING id''',
                (current['id'],current['role']=='admin',notice_id,list(DISMISSIBLE))).fetchone()
        if row is None:
            raise HTTPException(404,'Сповіщення недоступне для видалення')
        return {'ok':True}

    @router.get('/notification-settings')
    def read_settings(request: Request, store=Depends(learning)):
        actor = member(request,store)
        with store.pool.connection() as conn:
            return {'settings':preferences(conn,actor['id'])}

    @router.patch('/notification-settings')
    def patch_settings(body: PreferenceChange, request: Request, store=Depends(learning)):
        actor = member(request,store,write=True)
        owner = actor['id']
        with store.pool.connection() as conn, conn.transaction():
            lock_member(conn,request,actor)
            conn.execute('''INSERT INTO account_notification_settings(account_id,reminders,reminder_time,
                forum_replies,achievements,news) VALUES(%s,%s,%s,%s,%s,%s)
                ON CONFLICT(account_id) DO UPDATE SET reminders=excluded.reminders,
                reminder_time=excluded.reminder_time,forum_replies=excluded.forum_replies,
                achievements=excluded.achievements,news=excluded.news''',
                (owner,body.reminders,body.reminder_time,body.forum_replies,body.achievements,body.news))
            return {'settings':preferences(conn,owner)}

    @router.post('/admin/announcements/preview')
    def preview(body: Announcement, request: Request, store=Depends(learning)):
        member(request,store,write=True,admin=True)
        with store.pool.connection() as conn:
            return conn.execute('SELECT count(*) AS recipient_count '+AUDIENCE_SQL,(body.audience,body.audience)).fetchone()

    @router.post('/admin/announcements')
    def publish(body: Publication, request: Request, store=Depends(learning)):
        actor = member(request,store,write=True,admin=True)
        with store.pool.connection() as conn, conn.transaction():
            lock_member(conn,request,actor,admin=True)
            content = (body.category,body.audience,body.title,body.body,body.href)
            created = conn.execute('''INSERT INTO account_announcement(id,actor_id,category,audience,title,body,href)
                VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id''',
                (body.id,actor['id'],*content)).fetchone()
            if not created:
                row = conn.execute('''SELECT category,audience,title,body,href,recipient_count FROM account_announcement
                    WHERE id=%s AND actor_id=%s''',(body.id,actor['id'])).fetchone()
                if not row or tuple(row[key] for key in ('category','audience','title','body','href'))!=content:
                    raise HTTPException(409,'Це оголошення вже змінено')
                return {'id':body.id,'recipient_count':row['recipient_count']}
            delivered = conn.execute('''INSERT INTO account_notification(account_id,event_key,category,title,body,href)
                SELECT a.id,%s,%s,%s,%s,%s '''+AUDIENCE_SQL+' ON CONFLICT DO NOTHING',
                ('announcement:'+str(body.id),body.category,body.title,body.body,body.href,body.audience,body.audience)).rowcount
            conn.execute('UPDATE account_announcement SET recipient_count=%s WHERE id=%s',(delivered,body.id))
            conn.execute("INSERT INTO account_audit(actor_id,action,object_id,affected_accounts) VALUES(%s,'announcement_published',%s,%s)",
                         (actor['id'],body.id,delivered))
            return {'id':body.id,'recipient_count':delivered}
