"""Owner-only profile edits and a deliberately small public leaderboard projection."""
import secrets
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .accounts import DEVICE_COOKIE, SESSION_COOKIE, digest, expire_account_sessions, lock_member, public_account, session_in
from .identity import COOKIE
from .name_moderation import FIELDS, NICKNAME_MAX_LENGTH, sync_names, validate_values
from .phone import normalize_phone

LeaderboardMode = Literal['name', 'nickname', 'hidden']


class ProfileWrite(BaseModel):
    model_config = ConfigDict(extra='forbid')
    first_name: str | None = Field(default=None,max_length=80)
    last_name: str | None = Field(default=None,max_length=80)
    middle_name: str | None = Field(default=None,max_length=80)
    nickname: str | None = Field(default=None, max_length=NICKNAME_MAX_LENGTH)
    phone: str | None = Field(default=None, max_length=16)
    @field_validator('phone', mode='before')
    @classmethod
    def valid_phone(cls, value):
        return normalize_phone(value,optional=True) if isinstance(value,str) else value


class VisibilityWrite(BaseModel):
    model_config = ConfigDict(extra='forbid')
    leaderboard_visible: bool = Field(strict=True)


class LeaderboardModeWrite(BaseModel):
    model_config = ConfigDict(extra='forbid')
    leaderboard_mode: LeaderboardMode


class NicknameWrite(BaseModel):
    model_config = ConfigDict(extra='forbid')
    nickname: str = Field(max_length=NICKNAME_MAX_LENGTH)


class DeleteAccount(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    token: str = Field(pattern=r'^[A-Za-z0-9_-]{43}$')
    phrase: str = Field(pattern=r'^ВИДАЛИТИ$')


def install_profile_routes(router, learning, settings, member):
    from .account_routes import audit

    @router.patch('/profile')
    def save_profile(body: ProfileWrite, request: Request, store=Depends(learning)):
        actor = member(request, store, write=True)
        with store.pool.connection() as conn, conn.transaction():
            current = lock_member(conn, request, actor)
            phone = body.phone
            if phone is not None and phone != (current['phone'] or ''):
                if current['phone_verified']:
                    raise HTTPException(409, 'Зміну телефону потрібно підтвердити кодом')
            names={field:value for field in FIELDS if (value:=getattr(body,field)) is not None}
            if settings.email_auth_mode=='public':
                if any(value!=(current.get(field) or '') for field,value in names.items()):
                    raise HTTPException(403,'Ім’я, прізвище, по батькові та псевдонім змінює адміністратор')
                if phone is not None:
                    conn.execute('UPDATE learner_account SET phone=%s WHERE id=%s',(phone,actor['id']))
            else:
                checked=validate_values(names,current)
                conn.execute('''UPDATE learner_account SET first_name=coalesce(%s,first_name),last_name=coalesce(%s,last_name),
                    middle_name=coalesce(%s,middle_name),nickname=coalesce(%s,nickname),phone=coalesce(%s,phone) WHERE id=%s''',
                    (checked.get('first_name'),checked.get('last_name'),checked.get('middle_name'),checked.get('nickname'),phone,actor['id']))
                sync_names(conn,actor['id'])
            audit(conn, 'profile_updated', actor['id'], actor['id'])
            return public_account(session_in(conn, request),research_ids=getattr(store,'research_account_ids',()))

    @router.patch('/leaderboard-nickname')
    def nickname(body: NicknameWrite, request: Request, store=Depends(learning)):
        actor=member(request,store,write=True)
        if settings.email_auth_mode=='public':
            raise HTTPException(403,'Псевдонім змінює адміністратор')
        with store.pool.connection() as conn,conn.transaction():
            current=lock_member(conn,request,actor)
            value=validate_values({'nickname':body.nickname},current)['nickname']
            conn.execute('UPDATE learner_account SET nickname=%s WHERE id=%s',(value,actor['id']))
            audit(conn,'leaderboard_nickname_changed',actor['id'],actor['id'])
            sync_names(conn,actor['id'])
        return {'nickname':value}

    def save_leaderboard_mode(mode: LeaderboardMode, request, store):
        actor = member(request, store, write=True)
        with store.pool.connection() as conn, conn.transaction():
            lock_member(conn, request, actor)
            conn.execute('UPDATE learner_account SET leaderboard_visible=%s,leaderboard_name_source=%s WHERE id=%s',
                         (mode!='hidden', 'name' if mode=='name' else 'nickname', actor['id']))
            sync_names(conn,actor['id'],review_existing=True)
            audit(conn, 'leaderboard_visibility_changed', actor['id'], actor['id'])
            return public_account(session_in(conn, request),research_ids=getattr(store,'research_account_ids',()))

    @router.patch('/leaderboard-mode')
    def leaderboard_mode(body: LeaderboardModeWrite, request: Request, store=Depends(learning)):
        return save_leaderboard_mode(body.leaderboard_mode, request, store)

    @router.patch('/leaderboard-visibility')
    def visibility(body: VisibilityWrite, request: Request, store=Depends(learning)):
        save_leaderboard_mode('nickname' if body.leaderboard_visible else 'hidden', request, store)
        return {'leaderboard_visible': body.leaderboard_visible}

    @router.get('/leaderboard')
    def leaderboard(response: Response, limit: int = Query(default=10, ge=1, le=100), store=Depends(learning)):
        response.headers['Cache-Control'] = 'no-store'
        with store.pool.connection() as conn:
            rows=conn.execute('''SELECT position,display_name,points,unique_questions AS answered_unique
                FROM account_public_ranking ORDER BY position LIMIT %s''',(limit,)).fetchall()
        return {'items':rows}

    @router.post('/deletion/prepare')
    def prepare_deletion(request: Request, store=Depends(learning)):
        actor = member(request, store, write=True)
        identity, token = uuid4(), secrets.token_urlsafe(32)
        with store.pool.connection() as conn, conn.transaction():
            lock_member(conn, request, actor)
            conn.execute('''INSERT INTO account_challenge(id,profile_id,session_hash,purpose,channel,destination,proof,expires_at)
                VALUES(%s,%s,%s,'delete','session','',%s,clock_timestamp()+interval '10 minutes')''',
                (identity, actor['id'], digest(request.cookies[SESSION_COOKIE]), digest(token)))
        return {'id': identity, 'token': token}

    @router.post('/deletion/confirm')
    def delete_account(body: DeleteAccount, request: Request, response: Response, store=Depends(learning)):
        actor = member(request, store, write=True, recent=True)
        with store.pool.connection() as conn, conn.transaction():
            # Shared with role changes. Concurrent admin deletions cannot remove the last admin.
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('account-admin-membership',0))")
            conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE', (actor['id'],))
            current = lock_member(conn, request, actor, recent=True)
            challenge = conn.execute('''SELECT id,expires_at FROM account_challenge WHERE id=%s AND profile_id=%s
                AND purpose='delete' AND session_hash=%s AND proof=%s AND used_at IS NULL AND expires_at>now()
                AND %s::timestamptz-interval '5 minutes'>=expires_at-interval '10 minutes' FOR UPDATE''',
                (body.id, actor['id'], digest(request.cookies[SESSION_COOKIE]), digest(body.token),
                 current['reauthenticated_until'])).fetchone()
            if not challenge:
                raise HTTPException(403, 'Відкрийте підтвердження видалення й повторно підтвердьте особу')
            if current['role'] == 'admin' and conn.execute(
                "SELECT count(*) AS n FROM learner_account WHERE role='admin' AND deleted_at IS NULL AND (blocked_until IS NULL OR blocked_until<=now())").fetchone()['n'] <= 1:
                raise HTTPException(409, 'Спочатку призначте іншого адміністратора')
            audit(conn, 'account_deleted', actor['id'], actor['id'])
            conn.execute('DELETE FROM account_public_name WHERE account_id=%s',(actor['id'],))
            conn.execute('DELETE FROM account_name_exception WHERE account_id=%s',(actor['id'],))
            conn.execute('DELETE FROM account_rating_event WHERE account_id=%s',(actor['id'],))
            # Keep the account tombstone, administrative ledger and buyer records for accounting.
            expire_account_sessions(conn,actor['id'])
            conn.execute('UPDATE account_device SET slot=NULL WHERE account_id=%s', (actor['id'],))
            if conn.execute("SELECT to_regclass('account_email_proof') AS name").fetchone()['name']:
                conn.execute('DELETE FROM account_email_proof WHERE account_id=%s',(actor['id'],))
            conn.execute('''UPDATE school_activation_code SET revoked_at=coalesce(revoked_at,now())
                WHERE redeemed_by=%s''', (actor['id'],))
            for table, column in (('account_identity', 'account_id'), ('account_recovery_key', 'account_id'),
                                  ('account_challenge', 'profile_id'), ('learning_attempt', 'profile_id'),
                                  ('exam_attempt', 'profile_id')):
                conn.execute('DELETE FROM '+table+' WHERE '+column+'=%s', (actor['id'],))
            conn.execute('''DELETE FROM learning_run_question q USING learning_run r
                WHERE q.run_id=r.id AND r.profile_id=%s''', (actor['id'],))
            for table in ('learning_run', 'learning_bookmark', 'regulation_bookmark', 'regulation_progress',
                          'regulation_preference', 'user_preference', 'progress_clear_challenge', 'cleared_run_request'):
                conn.execute('DELETE FROM '+table+' WHERE profile_id=%s', (actor['id'],))
            conn.execute('''UPDATE learner_account SET deleted_at=now(),leaderboard_visible=false,
                school_access=false,school_until=NULL,password_hash=NULL,role='learner',first_name='',
                last_name='',middle_name='',nickname='',phone='',login=%s WHERE id=%s''',
                ('deleted-'+uuid4().hex, actor['id']))
            conn.execute('UPDATE anonymous_profile SET token_sha256=%s,expires_at=now() WHERE id=%s',
                         (digest(secrets.token_urlsafe(32)), actor['id']))
        for cookie in (SESSION_COOKIE, DEVICE_COOKIE, COOKIE):
            response.delete_cookie(cookie, path='/api')
        return {'deleted': True}
