"""Accounts reuse the existing learner identity and have independent device sessions."""
import hashlib
import hmac
import re
import secrets
import threading
import unicodedata
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException

SESSION_COOKIE = 'pdr_account'
DEVICE_COOKIE = 'pdr_device'
SESSION_SECONDS = 30 * 86400
DEVICE_SECONDS = 365 * 86400
DEVICE_LIMIT = 3
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
ACTIVE_PRO_SQL = "((a.school_access AND (a.school_until IS NULL OR a.school_until>now())) OR (p.account_id IS NOT NULL AND p.pro_revoked_at IS NULL))"
_password_workers = threading.BoundedSemaphore(4)


class DeviceLimitReached(HTTPException):
    def __init__(self,account_id=None):
        self.account_id=account_id
        super().__init__(409, 'До акаунта вже підключено 3 пристрої. Щоб увійти з нового, зверніться до адміністратора.')


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password, salt=None):
    return derive_password(password,salt,3)


def derive_password(password,salt,parallel):
    salt = salt if salt is not None else secrets.token_bytes(16)
    if not _password_workers.acquire(blocking=False):
        raise HTTPException(429, 'Забагато запитів на вхід. Спробуйте трохи пізніше')
    try:
        key = hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=parallel, maxmem=64*1024*1024)
    finally:
        _password_workers.release()
    return f'{salt.hex()}:{key.hex()}' if parallel==1 else f'v2:{salt.hex()}:{key.hex()}'


def check_password(password, stored):
    # Unknown logins run the same password derivation.
    version=stored.split(':') if stored else []
    salt=bytes.fromhex(version[-2]) if version else b'\0'*16
    candidate = derive_password(password,salt,1 if len(version)==2 else 3)
    if not stored:
        return False
    if hmac.compare_digest(candidate,stored):
        return True
    normalized=unicodedata.normalize('NFC',password)
    return normalized!=password and hmac.compare_digest(derive_password(normalized,salt,1 if len(version)==2 else 3),stored)


def set_cookie(request, response, settings, name, value, age):
    response.set_cookie(name,value,max_age=age,path='/api',httponly=True,samesite='lax' if name==DEVICE_COOKIE else 'strict',
                        secure=settings.cookie_secure or request.url.scheme=='https')


def session_in(conn, request):
    token = request.cookies.get(SESSION_COOKIE,'')
    device = request.cookies.get(DEVICE_COOKIE,'')
    if not TOKEN.fullmatch(token) or not TOKEN.fullmatch(device):
        return None
    profile=conn.execute(f'''SELECT a.id,
        coalesce((SELECT subject FROM account_identity WHERE account_id=a.id AND provider='email'),
            (SELECT subject FROM account_identity WHERE account_id=a.id AND provider='phone'),
            CASE WHEN EXISTS (SELECT 1 FROM account_identity WHERE account_id=a.id AND provider='google')
                THEN 'Google' ELSE a.login END) AS login,a.role,
        {ACTIVE_PRO_SQL} AS school_access,
        a.school_until,a.first_name,a.last_name,a.middle_name,a.nickname,a.leaderboard_visible,a.leaderboard_name_source,
        a.blocked_until,
        (SELECT status FROM account_public_name WHERE account_id=a.id AND source=a.leaderboard_name_source) AS public_name_status,
        (SELECT reason FROM account_public_name WHERE account_id=a.id AND source=a.leaderboard_name_source
            AND status='rejected') AS public_name_reason,
        EXISTS(SELECT 1 FROM account_public_name WHERE account_id=a.id AND source='nickname' AND requires_change) AS nickname_change_required,
        (SELECT reason FROM account_public_name WHERE account_id=a.id AND source='nickname' AND requires_change) AS nickname_change_reason,
        (SELECT jsonb_object_agg(source,jsonb_build_object('status',status,'message',
            CASE WHEN status='rejected' AND reviewed_by IS NOT NULL THEN reason ELSE '' END)) FROM account_public_name
            WHERE account_id=a.id AND source<>'name' AND value<>'' AND status<>'approved') AS name_reviews,
        coalesce((SELECT subject FROM account_identity WHERE account_id=a.id AND provider='email'),
            CASE WHEN a.login LIKE '%%@%%' THEN a.login END) AS email,
        coalesce((SELECT subject FROM account_identity WHERE account_id=a.id AND provider='phone'),a.phone) AS phone,
        EXISTS(SELECT 1 FROM account_identity WHERE account_id=a.id AND provider='email') AS email_verified,
        EXISTS(SELECT 1 FROM account_identity WHERE account_id=a.id AND provider='phone') AS phone_verified,
        d.id AS device_id,s.id AS session_id,s.reauthenticated_until,d.last_seen_at,
        ARRAY(SELECT provider FROM account_identity WHERE account_id=a.id ORDER BY provider) AS providers,
        a.password_hash IS NOT NULL AS has_password,p.alias AS pilot_alias
        FROM account_device_session s JOIN account_device d ON d.id=s.device_id
        JOIN learner_account a ON a.id=d.account_id
        LEFT JOIN study_pilot_participant p ON p.account_id=a.id
        WHERE s.session_sha256=%s AND d.device_sha256=%s AND s.revoked_at IS NULL AND s.expires_at>now()
            AND d.slot IS NOT NULL AND a.deleted_at IS NULL
            AND (a.blocked_until IS NULL OR a.blocked_until<=now())
            AND (p.account_id IS NULL OR p.admission IN ('active','reserve'))''',
        (digest(token),digest(device))).fetchone()
    return profile


def lock_accounts(conn, *identities):
    # A fixed order also covers administrative actions involving two accounts.
    conn.execute('SELECT id FROM learner_account WHERE id=ANY(%s::uuid[]) ORDER BY id FOR UPDATE',
                 (list(set(identities)),)).fetchall()


def verified_member(profile, *, recent=False, admin=False):
    if not profile or 'device_id' not in profile:
        raise HTTPException(401, 'Увійдіть до акаунта')
    if admin and profile['role'] != 'admin':
        raise HTTPException(403, 'Потрібні права адміністратора')
    until = profile.get('reauthenticated_until')
    if recent and (not until or until <= datetime.now(timezone.utc)):
        raise HTTPException(403, 'Спочатку підтвердьте особу в параметрах акаунта')
    return profile


def lock_member(conn, request, actor, *related, recent=False, admin=False):
    lock_accounts(conn, actor['id'], *related)
    current = verified_member(session_in(conn, request), recent=recent, admin=admin)
    if current['id'] != actor['id'] or current['session_id'] != actor['session_id']:
        raise HTTPException(401, 'Сеанс змінився. Увійдіть знову')
    return current


def start_device(conn, account_id, device_token, label, *, browser=None, platform=None, replace_token=None):
    # Every enrollment/revocation locks this account before touching slots.
    row=conn.execute('SELECT id,blocked_until FROM learner_account WHERE id=%s FOR UPDATE',(account_id,)).fetchone()
    if row and row['blocked_until'] and row['blocked_until']>datetime.now(timezone.utc):
        raise HTTPException(403,'Акаунт тимчасово заблоковано до '+row['blocked_until'].isoformat())
    key = digest(device_token)
    existing = conn.execute('SELECT id,slot FROM account_device WHERE account_id=%s AND device_sha256=%s',
                            (account_id,key)).fetchone()
    occupied = {r['slot'] for r in conn.execute('SELECT slot FROM account_device WHERE account_id=%s AND slot IS NOT NULL',(account_id,))}
    known = existing is not None and existing['slot'] is not None
    if not known and len(occupied)>=DEVICE_LIMIT:
        raise DeviceLimitReached(account_id)
    slot = existing['slot'] if known else next(i for i in range(1,DEVICE_LIMIT+1) if i not in occupied)
    device_id = existing['id'] if existing else uuid4()
    token = secrets.token_urlsafe(32)
    expiry = datetime.now(timezone.utc)+timedelta(seconds=SESSION_SECONDS)
    conn.execute('''INSERT INTO account_device(id,account_id,device_sha256,label,browser,platform,slot,trusted_since)
        VALUES(%s,%s,%s,%s,%s,%s,%s,clock_timestamp()) ON CONFLICT(account_id,device_sha256) DO UPDATE SET
        label=excluded.label,browser=coalesce(excluded.browser,account_device.browser),
        platform=coalesce(excluded.platform,account_device.platform),slot=excluded.slot,
        signed_in_at=clock_timestamp(),last_seen_at=clock_timestamp(),
        trusted_since=CASE WHEN account_device.slot IS NULL THEN excluded.trusted_since ELSE account_device.trusted_since END''',
        (device_id,account_id,key,label,browser,platform,slot))
    if replace_token and TOKEN.fullmatch(replace_token):
        conn.execute('''UPDATE account_device_session SET revoked_at=now(),reauthenticated_until=NULL
            WHERE device_id=%s AND session_sha256=%s AND revoked_at IS NULL AND expires_at>now()''',
            (device_id,digest(replace_token)))
    conn.execute('INSERT INTO account_device_session(device_id,session_sha256,expires_at) VALUES(%s,%s,%s)',
                 (device_id,digest(token),expiry))
    if not known and len(occupied)==DEVICE_LIMIT-1:
        conn.execute('INSERT INTO account_admin_event(device_id) VALUES(%s) ON CONFLICT(device_id) DO NOTHING',(device_id,))
    return token


def revoke_device(conn, account_id, device_id):
    conn.execute('SELECT id FROM learner_account WHERE id=%s FOR UPDATE',(account_id,))
    if not conn.execute('''UPDATE account_device SET slot=NULL
        WHERE account_id=%s AND id=%s AND slot IS NOT NULL''',(account_id,device_id)).rowcount:
        raise HTTPException(404,'Активний пристрій не знайдено')
    conn.execute('''UPDATE account_device_session SET revoked_at=now(),reauthenticated_until=NULL
        WHERE device_id=%s AND revoked_at IS NULL AND expires_at>now()''',(device_id,))


def expire_account_sessions(conn, account_id, keep_session=None):
    conn.execute('''UPDATE account_device_session s SET revoked_at=now(),reauthenticated_until=NULL
        FROM account_device d WHERE s.device_id=d.id AND d.account_id=%s AND s.revoked_at IS NULL AND s.expires_at>now()
        AND s.id IS DISTINCT FROM %s''',(account_id,keep_session))


def research_access(profile, research_ids=()):
    return bool(profile and (profile.get('pilot_alias') or profile.get('id') in research_ids))


def learning_access(profile, research_ids=()):
    return bool(profile and (profile.get('school_access') or profile.get('role')=='admin'
                             or (not profile.get('pilot_alias') and research_access(profile,research_ids))))


def public_account(profile=None, *, research_ids=()):
    until = profile.get('reauthenticated_until') if profile else None
    recently_confirmed = bool(until and until > datetime.now(timezone.utc))
    visible = profile.get('leaderboard_visible',True) if profile else True
    name_source = profile.get('leaderboard_name_source','nickname') if profile else 'nickname'
    return {'authenticated':bool(profile),'login':profile['login'] if profile else None,
            'id':profile['id'] if profile else None,
            'providers':profile.get('providers',[]) if profile else [],
            'has_password':bool(profile and profile.get('has_password')),
            'recent_confirmation':recently_confirmed,
            'confirmation_until':until if recently_confirmed else None,
            'school_until':profile.get('school_until') if profile else None,
            'admin':bool(profile and profile['role']=='admin'),
            'school_access':bool(profile and (profile['school_access'] or profile['role']=='admin')),
            'research_access':research_access(profile,research_ids),
            'pilot_alias':profile.get('pilot_alias') if profile else None,
            **{key:profile.get(key,'') if profile else '' for key in
               ('first_name','last_name','middle_name','nickname','email','phone')},
            'email_verified':bool(profile and profile.get('email_verified')),
            'phone_verified':bool(profile and profile.get('phone_verified')),
            'public_name_status':profile.get('public_name_status') if profile else None,
            'public_name_reason':profile.get('public_name_reason') if profile else None,
            'name_reviews':(profile.get('name_reviews') or {}) if profile else {},
            'nickname_change_required':bool(profile and profile.get('nickname_change_required')),
            'nickname_change_reason':profile.get('nickname_change_reason') if profile else None,
            'leaderboard_visible':visible,
            'leaderboard_mode':name_source if visible else 'hidden',
            'device_limit':DEVICE_LIMIT}


def code_digest(settings, code):
    secret=settings.school_code_secret
    if not secret or len(secret.get_secret_value())<32:
        raise HTTPException(503,'Активація кодів ще не налаштована')
    return hmac.new(secret.get_secret_value().encode(),code.encode(),hashlib.sha256).hexdigest()


def account_router(learning, settings):
    from .account_routes import build_router
    return build_router(learning,settings)
