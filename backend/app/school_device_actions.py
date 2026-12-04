"""Resolve, preview and apply administrative device actions."""
import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from time import time_ns
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from psycopg.types.json import Jsonb

from .accounts import DEVICE_LIMIT, lock_member

Action = Literal['end_sessions', 'unbind_devices']
DateField = Literal['purchase', 'access_created', 'device_connected']
PHRASES = {'end_sessions': 'ПІДТВЕРДЖУЮ ЗАВЕРШЕННЯ СЕАНСІВ',
           'unbind_devices': 'admin'}
MAX_STUDENT_NUMBER = 9223372036854775807


class StudentSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['students']
    value: str = Field(min_length=1, max_length=2000)


class DateSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['date']
    field: DateField
    date: date


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Action
    selection: StudentSelection | DateSelection = Field(discriminator='kind')
    device_id: UUID | None = None


class ExecuteRequest(PreviewRequest):
    token: str = Field(pattern=r'^[0-9]{16}\.[0-9a-f]{64}$')
    phrase: str = Field(max_length=80)
    reason: str = Field(min_length=1, max_length=500)

    @field_validator('reason')
    @classmethod
    def require_reason(cls, reason):
        if not reason.strip():
            raise ValueError('Вкажіть причину операції')
        return reason.strip()


class EndSessions(BaseModel):
    model_config = ConfigDict(extra='forbid')
    session_ids: list[UUID] = Field(min_length=1)
    all_sessions: bool = False


def parse_selection(value):
    numbers, accounts, first, last = set(), set(), [], []
    for item in map(str.strip, value.split(',')):
        match = re.fullmatch(r'([0-9]{1,19})(?:\s*[-–]\s*([0-9]{1,19}))?', item)
        if match:
            start, end = int(match[1]), int(match[2] or match[1])
            if not 0 < start <= end <= MAX_STUDENT_NUMBER:
                raise HTTPException(422, 'Вкажіть додатні номери й діапазони від меншого до більшого')
            if match[2]:
                first.append(start)
                last.append(end)
            else:
                numbers.add(start)
        else:
            try:
                accounts.add(UUID(item))
            except ValueError:
                raise HTTPException(422, 'Введіть номери учнів, діапазони або ID через кому') from None
    return list(numbers), list(accounts), first, last


DEVICE_COLUMNS = 'd.id,d.label,d.slot,d.last_seen_at,d.trusted_since'
ACTIVE_SESSION = 's.revoked_at IS NULL AND s.expires_at>now()'
ACTIVE_SESSIONS = f'''SELECT array_agg(s.id ORDER BY s.id) AS session_ids
    FROM account_device_session s WHERE s.device_id=d.id AND {ACTIVE_SESSION}'''


def devices_for(conn, account_ids):
    return conn.execute(f'''SELECT d.account_id,{DEVICE_COLUMNS},active.session_ids IS NOT NULL AS signed_in
        FROM trusted_account_device d LEFT JOIN LATERAL ({ACTIVE_SESSIONS}) active ON true
        WHERE d.account_id=ANY(%s::uuid[]) ORDER BY d.account_id,d.slot''', (account_ids,)).fetchall()


def user_devices(conn, account_id, actor):
    user = conn.execute("""SELECT a.user_number,a.deleted_at,
        btrim(concat_ws(' ',nullif(a.last_name,''),nullif(a.first_name,''),nullif(a.middle_name,''))) AS full_name,
        coalesce(i.subject,CASE WHEN a.login LIKE '%%@%%' THEN a.login END) AS email
        FROM learner_account a LEFT JOIN account_identity i ON i.account_id=a.id AND i.provider='email'
        WHERE a.id=%s""",(account_id,)).fetchone()
    if user is None or user.pop('deleted_at'):
        raise HTTPException(404,'Акаунт не знайдено')
    devices = conn.execute(f'''SELECT {DEVICE_COLUMNS},d.browser,d.platform,
        coalesce(s.sessions,'[]'::jsonb) AS sessions
        FROM trusted_account_device d LEFT JOIN LATERAL (
            SELECT jsonb_agg(jsonb_build_object('id',s.id,'signed_in_at',s.signed_in_at,
                'current',s.id=%s) ORDER BY s.signed_in_at DESC,s.id) AS sessions
            FROM account_device_session s WHERE s.device_id=d.id AND {ACTIVE_SESSION}
        ) s ON true WHERE d.account_id=%s ORDER BY d.slot''',(actor['session_id'],account_id)).fetchall()
    return {**user,'devices':devices,'device_count':len(devices),'device_limit':DEVICE_LIMIT,
            'can_unbind':actor['id']!=account_id}


def write_device_audit(conn, action, actor, account_id, device_ids, session_ids, reason=None):
    conn.execute('''INSERT INTO account_audit(action,actor_id,actor_email,target_id,student_number,reason,
                        affected_accounts,affected_devices,details)
        VALUES (%s,%s,(SELECT subject FROM account_identity WHERE account_id=%s AND provider='email'),%s,
                (SELECT number FROM school_student WHERE account_id=%s),%s,1,%s,%s)''',
        ('admin_'+action,actor['id'],actor['id'],account_id,account_id,reason,len(device_ids),
         Jsonb({'device_ids':[str(device) for device in device_ids],'session_ids':[str(session) for session in session_ids]})))


def end_user_sessions(conn, request, actor, account_id, body):
    actor = lock_member(conn,request,actor,account_id,admin=True)
    before = user_devices(conn,account_id,actor)
    eligible = {UUID(session['id']):device['id'] for device in before['devices']
                for session in device['sessions'] if not session['current']}
    requested = set(body.session_ids)
    if actor['session_id'] in requested:
        raise HTTPException(403,'Поточний сеанс адміністратора захищено')
    if not requested <= eligible.keys() or (body.all_sessions and requested != eligible.keys()):
        raise HTTPException(409,'Список активних сеансів змінився. Перевірте його і повторіть дію.')
    ended = conn.execute(f'''UPDATE account_device_session s SET revoked_at=now(),reauthenticated_until=NULL
        WHERE id=ANY(%s::uuid[]) AND {ACTIVE_SESSION} RETURNING id,device_id''', (list(requested),)).fetchall()
    if len(ended)!=len(requested):
        raise HTTPException(409,'Список активних сеансів змінився. Перевірте його і повторіть дію.')
    write_device_audit(conn,'end_sessions',actor,account_id,sorted({row['device_id'] for row in ended}),
                       sorted(row['id'] for row in ended))
    return {**user_devices(conn,account_id,actor),'ended_count':len(ended)}


def targets(conn, selection):
    if isinstance(selection, StudentSelection):
        numbers, accounts, first, last = parse_selection(selection.value)
        rows = conn.execute('''SELECT number, account_id, full_name, email FROM school_student_overview s
            WHERE number=ANY(%s::bigint[]) OR account_id=ANY(%s::uuid[])
            OR EXISTS(SELECT 1 FROM unnest(%s::bigint[],%s::bigint[]) r(lo,hi) WHERE s.number BETWEEN lo AND hi)
            UNION ALL SELECT NULL,a.id,'',i.subject FROM learner_account a
            LEFT JOIN account_identity i ON i.account_id=a.id AND i.provider='email'
            WHERE a.id=ANY(%s::uuid[]) AND NOT EXISTS (SELECT 1 FROM school_student WHERE account_id=a.id)
            ORDER BY number NULLS LAST,account_id''', (numbers,accounts,first,last,accounts)).fetchall()
        if set(numbers).difference(row['number'] for row in rows) or set(accounts).difference(row['account_id'] for row in rows):
            raise HTTPException(404, 'Деякі з явно вказаних учнів або акаунтів не знайдені')
        return rows
    if selection.field=='device_connected':
        return conn.execute('''SELECT s.number,a.id AS account_id,coalesce(s.full_name,'') AS full_name,i.subject AS email
            FROM learner_account a LEFT JOIN school_student s ON s.account_id=a.id
            LEFT JOIN account_identity i ON i.account_id=a.id AND i.provider='email'
            WHERE EXISTS (SELECT 1 FROM account_device d WHERE d.account_id=a.id AND d.slot IS NOT NULL
                AND (d.trusted_since AT TIME ZONE 'Europe/Kyiv')::date=%s)
            ORDER BY s.number NULLS LAST,a.id''', (selection.date,)).fetchall()
    column = 'purchased_on' if selection.field=='purchase' else "(created_at AT TIME ZONE 'Europe/Kyiv')::date"
    return conn.execute(f'''SELECT number,account_id,full_name,email FROM school_student_overview
        WHERE {column}=%s ORDER BY number''', (selection.date,)).fetchall()


def preview_rows(conn, body, actor, students):
    for student in students:
        student['protected'] = student['account_id']==actor['id']
        student['devices'] = []
    by_account = {student['account_id']:student for student in students if student['account_id']}
    connected_date = None
    if isinstance(body.selection, DateSelection) and body.selection.field=='device_connected':
        connected_date = body.selection.date
    changed = []
    for row in conn.execute(f'''SELECT d.account_id,{DEVICE_COLUMNS},active.session_ids,
            active.session_ids IS NOT NULL AS signed_in,
            (d.trusted_since AT TIME ZONE 'Europe/Kyiv')::date AS connected_on
            FROM trusted_account_device d LEFT JOIN LATERAL ({ACTIVE_SESSIONS}) active ON true
            WHERE d.account_id=ANY(%s::uuid[]) ORDER BY d.account_id,d.slot''', (list(by_account),)):
        student = by_account[row.pop('account_id')]
        connected_on = row.pop('connected_on')
        sessions = row.pop('session_ids') or []
        row['affected'] = (not student['protected']
                           and (not body.device_id or row['id']==body.device_id)
                           and (not connected_date or connected_on==connected_date)
                           and (body.action=='unbind_devices' or row['signed_in']))
        student['devices'].append(row)
        if row['affected']:
            changed.append((student['account_id'],row['id'],row['slot'],sessions))
    return changed


def preview_token(settings, actor, body, issued, students, changed):
    from .account_routes import auth_proof
    signed = json.dumps([str(actor['id']),str(actor['session_id']),issued,body.model_dump(mode='json'),
                         [(s['number'],s['account_id']) for s in students],changed],
                        ensure_ascii=False,sort_keys=True,default=str)
    return f'{issued}.{auth_proof(settings,signed)}'


def preview(conn, settings, actor, body):
    students = targets(conn, body.selection)
    changed = preview_rows(conn, body, actor, students)
    if body.device_id and (len(students)!=1 or not any(d['id']==body.device_id for d in students[0]['devices'])):
        raise HTTPException(404, 'Довірений пристрій учня не знайдено')
    issued = time_ns()//1000
    return {'students':students, 'matched_accounts':len(students),
            'matched_devices':sum(len(s['devices']) for s in students),
            'affected_accounts':len({account for account, *_ in changed}), 'affected_devices':len(changed),
            'phrase':PHRASES[body.action], 'token':preview_token(settings,actor,body,issued,students,changed)}


def execute(conn, settings, request, actor, body):
    if body.phrase != PHRASES[body.action]:
        raise HTTPException(422, 'Введіть точну перевірочну фразу')
    issued = int(body.token.split('.',1)[0])
    if not 0 <= time_ns()//1000-issued < 300_000_000:
        raise HTTPException(409, 'Попередній перегляд застарів. Оновіть його')
    query = PreviewRequest(**body.model_dump(exclude={'token','phrase','reason'}))
    students = targets(conn, query.selection)
    current = lock_member(conn,request,actor,*(s['account_id'] for s in students if s['account_id']),admin=True,recent=True)
    confirmed = current['reauthenticated_until']-timedelta(minutes=5)
    previewed_at=datetime.fromtimestamp(issued//1_000_000,tz=timezone.utc)+timedelta(microseconds=issued%1_000_000)
    if confirmed < previewed_at:
        raise HTTPException(403, 'Підтвердьте особу після попереднього перегляду')
    students = targets(conn,query.selection)
    changed = preview_rows(conn,query,actor,students)
    if not changed or not secrets.compare_digest(body.token,preview_token(settings,actor,query,issued,students,changed)):
        raise HTTPException(409, 'Склад або стан пристроїв змінився. Оновіть попередній перегляд')
    device_ids = [device for _,device,_,_ in changed]
    accounts = {account for account, *_ in changed}
    if body.action=='unbind_devices':
        result = conn.execute('UPDATE account_device SET slot=NULL WHERE id=ANY(%s::uuid[])', (device_ids,))
        if result.rowcount!=len(device_ids):
            raise HTTPException(409, 'Склад пристроїв змінився. Оновіть попередній перегляд')
    session_ids=[session for _,_,_,sessions in changed for session in sessions]
    conn.execute('''UPDATE account_device_session SET revoked_at=now(),reauthenticated_until=NULL
        WHERE id=ANY(%s::uuid[])''',(session_ids,))
    for account in sorted(accounts, key=str):
        changed_devices=[device for identity,device,_,_ in changed if identity==account]
        changed_sessions=[session for identity,_,_,sessions in changed if identity==account for session in sessions]
        write_device_audit(conn,body.action,actor,account,changed_devices,changed_sessions,body.reason)
    return {'affected_accounts':len(accounts),'affected_devices':len(device_ids)}
