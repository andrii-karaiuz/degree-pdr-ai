"""Account authentication over the same identity used by all learner endpoints."""
import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timezone
from urllib.parse import urlencode
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from . import account_providers as providers
from .accounts import (DEVICE_COOKIE, DEVICE_SECONDS, SESSION_COOKIE, SESSION_SECONDS, TOKEN, DeviceLimitReached,
                       check_password, code_digest, digest, expire_account_sessions, lock_accounts, lock_member, password_hash, public_account,
                       set_cookie, start_device, verified_member)
from .account_admin import available_school_code, redeem_school_code
from .identity import COOKIE, authorize_write, require_secure_session, resolve_profile
from .account_profile import install_profile_routes
from .name_moderation import FIELDS, NICKNAME_MAX_LENGTH, REQUIRED, sync_names, validate_values
from .phone import normalize_phone
from . import password_login_limit as password_limit
from .analytics_consent import install_analytics_routes
from .problem_reports import install_problem_routes

CODE_PATTERN = r'^[0-9]{8}$'


class GoogleRegistrationRequired(HTTPException):
    def __init__(self):
        super().__init__(422, 'Для реєстрації через Google вкажіть ім’я та прізвище')


class PasswordLogin(BaseModel):
    login: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)
    device_name: str = Field(default='', max_length=80)


class SecretInput(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class RegistrationNames(BaseModel):
    first_name: str = Field(default='', max_length=80)
    last_name: str = Field(default='', max_length=80)
    middle_name: str = Field(default='', max_length=80)
    nickname: str = Field(default='', max_length=NICKNAME_MAX_LENGTH)

    def checked_names(self):
        return validate_values({field:getattr(self,field) for field in FIELDS}, required=REQUIRED)


class ChallengeRequest(BaseModel):
    channel: str = Field(pattern=r'^(email|phone)$')
    purpose: str = Field(pattern=r'^(register|login|recover|link|confirm)$')
    destination: str = Field(default='', max_length=254)
    school_code: str = Field(default='', max_length=8)
    names: RegistrationNames | None = None
    terms_version: str | None = Field(default=None,max_length=40)


class ChallengeAnswer(RegistrationNames):
    id: UUID
    code: str = Field(pattern=CODE_PATTERN)
    password: str | None = Field(default=None, max_length=128)
    register_without_school_code: bool = Field(default=False, strict=True)
    terms_version: str | None = Field(default=None,max_length=40)


class Recovery(BaseModel):
    account_id: UUID | None = None
    key: str = Field(pattern=r'^[A-Za-z0-9_-]{43}$')


class GoogleStart(RegistrationNames):
    purpose: str = Field(default='login', pattern=r'^(login|link|confirm)$')
    terms_version: str | None = Field(default=None,max_length=40)


def require_terms(version,settings):
    if version!=settings.terms_version:
        raise HTTPException(422,'Прийміть чинні умови користування та обробки даних. Якщо умови змінилися, оновіть сторінку й почніть реєстрацію знову.')
    return version


def record_terms(conn,owner,challenge):
    conn.execute('INSERT INTO account_terms_acceptance(account_id,terms_version,accepted_at) VALUES(%s,%s,%s)',
                 (owner,challenge['registration_terms_version'],challenge['registration_terms_at']))


def clean_destination(channel, value):
    result = value.strip().lower()
    if channel == 'email':
        valid = re.fullmatch(r'[a-z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+', result)
        if valid and len(result) <= 254:
            return result
    else:
        try:
            return normalize_phone(value)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from None
    raise HTTPException(422, 'Введіть коректну адресу email або номер у міжнародному форматі')


def validate_new_password(value):
    if value is None or len(value) < 8 or len(value) > 128:
        raise HTTPException(422, 'Пароль має містити від 8 до 128 символів')
    if not re.search(r'[0-9]', value):
        raise HTTPException(422, 'Пароль має містити принаймні одну цифру (0–9)')
    return value


def audit(conn, action, actor=None, target=None, object_id=None):
    conn.execute('''INSERT INTO account_audit(action,actor_id,target_id,object_id,actor_email)
        VALUES(%s,%s,%s,%s,(SELECT subject FROM account_identity WHERE account_id=%s AND provider='email'))''',
                 (action,actor,target,object_id,actor))


def auth_proof(settings, value):
    secret = settings.auth_secret
    if not secret or len(secret.get_secret_value()) < 32:
        raise HTTPException(503, 'Підтвердження акаунтів ще не налаштовано')
    return hmac.new(secret.get_secret_value().encode(), value.encode(), hashlib.sha256).hexdigest()


def rate_limit(store, request, action, key='', *, per_key=8, per_ip=40, seconds=900, at=None, reject=True):
    """Database counters are shared across workers and commit on rejection."""
    start = int((at or datetime.now(timezone.utc)).timestamp()) // seconds * seconds
    ip = request.client.host if request.client else 'unknown'
    limits = [(f'{action}:ip:{ip}', per_ip)]
    if key:
        limits.append((f'{action}:key:{key}', per_key))
    exceeded = False
    with store.pool.connection() as conn, conn.transaction():
        for bucket, limit in limits:
            row = conn.execute('''INSERT INTO account_rate_window(bucket,starts_at,attempts) VALUES(%s,%s,1)
                ON CONFLICT(bucket,starts_at) DO UPDATE SET attempts=least(account_rate_window.attempts,%s)+1
                RETURNING attempts''', (digest(bucket),start,limit+1)).fetchone()
            if row['attempts'] > limit:
                exceeded = True
                if row['attempts'] == limit+1:
                    audit(conn, 'rate_limited')
                    if action=='password' and bucket==limits[0][0]:
                        conn.execute("SELECT notice_enqueue('password_rate',NULL,%s)",(str(start),))
                break
    if exceeded and reject:
        raise HTTPException(429, 'Забагато спроб. Спробуйте пізніше')
    return exceeded


def account_id_for(conn, channel, subject):
    row = conn.execute('SELECT account_id FROM account_identity WHERE provider=%s AND subject=%s',
                       (channel,subject)).fetchone()
    return row['account_id'] if row else None


def legacy_email_owner(conn, address):
    row = conn.execute('''SELECT a.id FROM learner_account a WHERE a.login=%s AND password_hash IS NOT NULL
        AND a.login<>('account-' || replace(a.id::text,'-',''))
        AND NOT EXISTS (SELECT 1 FROM account_identity WHERE account_id=a.id AND provider='email')''',
        (address,)).fetchone()
    return row['id'] if row else None


def attach(conn, account_id, channel, subject):
    # Unique provider/subject is the arbiter even across parallel signups.
    conn.execute('SELECT id FROM learner_account WHERE id=%s FOR UPDATE',(account_id,))
    old = account_id_for(conn,channel,subject)
    if old == account_id:
        return
    legacy = legacy_email_owner(conn, subject) if channel=='email' else None
    if old is not None or (legacy and legacy!=account_id):
        raise HTTPException(409, 'Цей номер уже підтверджений в іншому акаунті' if channel=='phone' else 'Цей спосіб входу вже прив’язаний до іншого акаунта')
    from psycopg.errors import UniqueViolation
    try:
        conn.execute('''INSERT INTO account_identity(account_id,provider,subject) VALUES(%s,%s,%s)
            ON CONFLICT(account_id,provider) DO UPDATE SET subject=excluded.subject,verified_at=now()''',
            (account_id,channel,subject))
    except UniqueViolation:
        raise HTTPException(409, 'Цей номер уже підтверджений в іншому акаунті' if channel=='phone' else 'Цей спосіб входу вже прив’язаний до іншого акаунта') from None
    audit(conn,'identity_linked_'+channel,account_id,account_id)


def claim_guest(conn, account_id, *, first_name='', last_name='', middle_name='', nickname='', is_test=False):
    # The guest ID is already the primary key of all progress rows.
    conn.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(account_id,))
    row = conn.execute('''INSERT INTO learner_account(id,login,first_name,last_name,middle_name,nickname,is_test)
        VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id''',
                       (account_id,'account-'+account_id.hex,first_name,last_name,middle_name,nickname,is_test)).fetchone()
    if not row:
        raise HTTPException(409, 'Цей профіль уже приєднаний до акаунта')
    conn.execute('UPDATE anonymous_profile SET token_sha256=%s WHERE id=%s',
                 (digest(secrets.token_urlsafe(32)),account_id))
    audit(conn,'account_created',account_id,account_id)
    sync_names(conn,account_id)
    conn.execute('SELECT sync_account_rating(%s)',(account_id,))
    return account_id


def device_agent(request):
    agent = request.headers.get('user-agent','')
    platform = next((name for marker,name in (('Android','Android'),('iPhone','iOS'),('iPad','iPadOS'),
        ('Windows','Windows'),('CrOS','ChromeOS'),('Macintosh','macOS'),('Linux','Linux')) if marker in agent),None)
    browser = next((name for marker,name in (('Edg','Edge'),('OPR','Opera'),('SamsungBrowser','Samsung Internet'),
        ('FxiOS','Firefox'),('Firefox','Firefox'),('CriOS','Chrome'),('Chrome','Chrome'),('Safari','Safari')) if marker in agent),None)
    return browser,platform


def enroll(conn, request, identity, label=None):
    device = request.cookies.get(DEVICE_COOKIE,'')
    if not TOKEN.fullmatch(device):
        device = secrets.token_urlsafe(32)
    browser,platform = device_agent(request)
    description = ' · '.join(part for part in (browser,platform) if part)
    token = start_device(conn,identity,device,label or description or 'Браузер',
                         browser=browser,platform=platform,replace_token=request.cookies.get(SESSION_COOKIE))
    conn.execute('UPDATE learner_account SET last_login_at=clock_timestamp() WHERE id=%s',(identity,))
    audit(conn,'sign_in',identity,identity)
    return token,device


def revoke_sessions(conn, account_id):
    conn.execute('SELECT id FROM learner_account WHERE id=%s FOR UPDATE',(account_id,))
    # A trusted slot outlives a session. Only the admin unbind action releases it.
    expire_account_sessions(conn,account_id)


def disconnect_other_sessions(conn, actor):
    expire_account_sessions(conn,actor['id'],keep_session=actor['session_id'])


def build_router(learning, settings):
    from .account_admin import install_admin_routes
    router = APIRouter(prefix='/api/account', tags=['Акаунт'])

    def member(request,store,*,write=False,admin=False,recent=False):
        profile = authorize_write(request,store,settings) if write else resolve_profile(request,store)[0]
        actor=verified_member(profile,recent=recent,admin=admin)
        path=request.url.path
        if actor.get('pilot_alias') and path in {'/api/account/activate','/api/account/analytics-consent',
                '/api/account/deletion/prepare','/api/account/deletion/confirm'}:
            raise HTTPException(403,'Скористайтеся налаштуваннями дослідження')
        return actor

    def authenticating(request,store):
        require_secure_session(request)
        return authorize_write(request,store,settings)

    def guest(request,store):
        profile=authenticating(request,store)
        if 'device_id' in profile:
            raise HTTPException(409,'Спочатку вийдіть із поточного акаунта')
        return profile

    def cookies(request,response,credentials,created=False):
        token,device=credentials
        set_cookie(request,response,settings,SESSION_COOKIE,token,SESSION_SECONDS)
        set_cookie(request,response,settings,DEVICE_COOKIE,device,DEVICE_SECONDS)
        if created:
            response.delete_cookie(COOKIE,path='/api')

    def fresh_confirmation(conn,profile):
        updated = conn.execute('''UPDATE account_device_session SET reauthenticated_until=now()+interval '5 minutes'
            WHERE id=%s AND session_sha256=%s AND revoked_at IS NULL AND expires_at>now()''',
            (profile['session_id'],profile['session_hash'])).rowcount
        if not updated:
            raise HTTPException(401, 'Сеанс завершено')
        audit(conn,'identity_confirmed',profile['id'],profile['id'])

    @router.get('')
    def account(request:Request,store=Depends(learning)):
        profile,_=resolve_profile(request,store,False)
        return public_account(profile if profile and 'device_id' in profile else None,
                              research_ids=getattr(store,'research_account_ids',()))

    @router.get('/methods')
    def methods():
        has_otp_key=bool(settings.auth_secret and len(settings.auth_secret.get_secret_value())>=32)
        methods={channel:providers.configured(settings,channel) and (channel=='google' or has_otp_key)
                 for channel in ('email','phone','google')}
        return {**methods,'registration_terms':{'version':settings.terms_version,
            'controller':settings.terms_controller.strip(),'contact':settings.terms_privacy_contact.strip(),
            'retention':settings.terms_retention.strip()},'email_auth':settings.email_auth_mode,
            'email_registration_open':settings.email_registration_open}

    @router.get('/identities')
    def identities(request:Request,store=Depends(learning)):
        actor=member(request,store)
        with store.pool.connection() as conn:
            return conn.execute('''SELECT provider,CASE WHEN provider='google' THEN NULL ELSE subject END AS address
                FROM account_identity WHERE account_id=%s ORDER BY provider''',(actor['id'],)).fetchall()

    @router.delete('/identities/{channel}')
    def unlink(channel:str,request:Request,store=Depends(learning)):
        if channel not in ('email','phone','google'):
            raise HTTPException(404,'Спосіб входу не знайдено')
        if channel=='email' and settings.email_auth_mode=='public':
            raise HTTPException(403,'Електронна адреса є постійним ідентифікатором')
        actor=member(request,store,write=True,recent=True)
        with store.pool.connection() as conn,conn.transaction():
            current=lock_member(conn,request,actor,recent=True)
            if channel not in current['providers']:
                raise HTTPException(404,'Спосіб входу не знайдено')
            alternatives=set(current['providers'])-{channel}
            if not any(providers.configured(settings, method) or (method=='email' and current['has_password'])
                       for method in alternatives):
                raise HTTPException(409,'Спочатку підключіть інший спосіб входу')
            conn.execute('DELETE FROM account_identity WHERE account_id=%s AND provider=%s',(actor['id'],channel))
            if channel=='email':
                conn.execute('UPDATE learner_account SET password_hash=NULL WHERE id=%s',(actor['id'],))
            disconnect_other_sessions(conn,actor)
            audit(conn,'identity_unlinked_'+channel,actor['id'],actor['id'])
        return {'removed':True}

    @router.post('/login')
    def login(body:PasswordLogin,request:Request,response:Response,store=Depends(learning)):
        guest(request,store)
        address=body.login.strip().lower()
        pilot_login=bool(re.fullmatch(r'test[1-9][0-9]{0,5}',address))
        channel='pilot' if pilot_login else 'email' if '@' in address else 'phone'
        if channel=='phone':
            try:
                address=normalize_phone(address)
            except ValueError:
                channel='invalid'
        ip_limited=rate_limit(store,request,'password',seconds=1200,at=password_limit.login_now(),reject=False)
        credentials=None
        with store.pool.connection() as conn,conn.transaction():
            identity=(conn.execute('SELECT account_id AS id FROM study_pilot_participant WHERE alias=%s',(address,)).fetchone() or {}).get('id') if pilot_login else account_id_for(conn,channel,address)
            legacy=legacy_email_owner(conn,address) if channel=='email' and identity is None else None
            row=conn.execute('''SELECT a.id,a.password_hash,a.login_failures,a.login_retry_at,a.login_relock,p.local_password_only
                FROM learner_account a LEFT JOIN study_pilot_participant p ON p.account_id=a.id
                WHERE a.id=%s AND a.deleted_at IS NULL FOR UPDATE OF a''',(identity or legacy,)).fetchone()
            if row and not pilot_login and (identity!=account_id_for(conn,channel,address) or
                        (legacy and legacy!=legacy_email_owner(conn,address))):
                row=None
            bucket,state=(None,row) if row else password_limit.lock_decoy(
                conn,password_limit.decoy_digest(settings,f'{channel}:{address}'),create=not ip_limited)
            now=password_limit.login_now()
            limited=ip_limited
            if password_limit.is_locked(state,now):
                limited=password_limit.record_failure(conn,state,now,account_id=row['id'] if row else None,bucket=bucket)
            elif not ip_limited:
                local_request=not settings.public_mode and request.client and request.client.host in ('127.0.0.1','::1')
                stored=row['password_hash'] if row and (not row['local_password_only'] or local_request) else None
                if not check_password(body.password,stored):
                    limited=password_limit.record_failure(conn,state,now,account_id=row['id'] if row else None,bucket=bucket)
                    if row:audit(conn,'password_rejected',target=row['id'])
                else:
                    credentials=complete_password_login(conn,request,body,row,pilot_login)
        if limited:
            raise HTTPException(429,password_limit.LOCK_MESSAGE)
        if not credentials:
            raise HTTPException(401,password_limit.REJECTED_MESSAGE)
        cookies(request,response,credentials)
        return {'signed_in':True}

    def complete_password_login(conn,request,body,row,pilot_login):
        if pilot_login:
            active=conn.execute('''UPDATE study_pilot_participant SET first_login_at=coalesce(first_login_at,clock_timestamp())
                WHERE account_id=%s AND admission IN ('active','reserve') RETURNING account_id''',(row['id'],)).fetchone()
            if not active:raise HTTPException(403,'Дослідницький акаунт очікує допуску')
        if not row['password_hash'].startswith('v2:'):
            conn.execute('UPDATE learner_account SET password_hash=%s WHERE id=%s',(password_hash(body.password),row['id']))
        credentials=enroll(conn,request,row['id'],body.device_name.strip())
        conn.execute(password_limit.RESET_SQL,(row['id'],))
        return credentials

    @router.post('/challenge')
    def challenge(body:ChallengeRequest,request:Request,store=Depends(learning)):
        if settings.email_auth_mode=='public' and (body.purpose in ('register','recover') or
                                                body.channel=='email' and body.purpose=='link'):
            raise HTTPException(403,'Скористайтеся підтвердженням через посилання в електронному листі')
        if not providers.configured(settings,body.channel):
            raise HTTPException(503,'Цей спосіб підтвердження ще не налаштовано')
        if body.purpose == 'login' and body.channel != 'phone':
            raise HTTPException(422,'Для входу через email використовуйте пароль')
        if body.purpose in ('link','confirm'):
            actor=member(request,store,write=True,recent=body.purpose=='link')
        else:
            actor=guest(request,store)
        terms_version=None
        if body.purpose=='register':
            terms_version=require_terms(body.terms_version,settings)
            if body.names is not None:
                body.names.checked_names()
        if body.purpose=='confirm':
            with store.pool.connection() as conn:
                row=conn.execute('SELECT subject FROM account_identity WHERE account_id=%s AND provider=%s',
                                 (actor['id'],body.channel)).fetchone()
            if not row:
                raise HTTPException(422,'Цей спосіб підтвердження не прив’язаний до акаунта')
            destination=row['subject']
        else:
            destination=clean_destination(body.channel,body.destination)
        match=None
        if body.school_code:
            if (body.purpose, body.channel)!=('register','email'):
                raise HTTPException(422,'Введіть код автошколи під час реєстрації через email')
            if not re.fullmatch(CODE_PATTERN,body.school_code):
                raise HTTPException(422,'Код автошколи має містити 8 цифр')
            rate_limit(store,request,'activation',str(actor['id']),per_key=5,per_ip=25,seconds=3600)
            match=code_digest(settings,body.school_code)
            with store.pool.connection() as conn:
                if not available_school_code(conn,match):
                    raise HTTPException(422,'Код автошколи недійсний або вже використаний. Перевірте його або залиште поле порожнім.')
        rate_limit(store,request,'delivery',destination,per_key=3,per_ip=15)
        challenge_id=uuid4()
        code=f'{secrets.randbelow(100000000):08d}'
        proof=auth_proof(settings,f'otp:{challenge_id}:{code}')
        session_token=resolve_profile(request,store)[1]
        with store.pool.connection() as conn,conn.transaction():
            identity=account_id_for(conn,body.channel,destination)
            if body.purpose=='link' and body.channel=='phone' and identity and identity!=actor['id']:
                raise HTTPException(409,'Цей номер уже підтверджений в іншому акаунті')
            conn.execute('''INSERT INTO account_challenge(id,profile_id,session_hash,purpose,channel,destination,
                subject_account_id,proof,expires_at,school_code_digest,registration_terms_version,registration_terms_at)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,now()+interval '10 minutes',%s,%s,
                       CASE WHEN %s='register' THEN clock_timestamp() END)''',
                (challenge_id,actor['id'],digest(session_token),body.purpose,body.channel,destination,
                 identity,proof,match,terms_version,body.purpose))
        # Recovery/login for unknown contacts gets the same public response.
        if body.purpose not in ('login','recover') or identity:
            providers.deliver(settings,body.channel,destination,code)
        return {'id':challenge_id}

    @router.post('/challenge/verify')
    def verify(body:ChallengeAnswer,request:Request,response:Response,store=Depends(learning)):
        actor=authenticating(request,store)
        token=resolve_profile(request,store)[1]
        rate_limit(store,request,'verify',str(actor['id']))
        candidate=auth_proof(settings,f'otp:{body.id}:{body.code}')
        proposed_password=None
        registration_names=None
        with store.pool.connection() as conn,conn.transaction():
            challenge=conn.execute('''SELECT * FROM account_challenge WHERE id=%s AND profile_id=%s
                AND session_hash=%s AND used_at IS NULL AND failures<5 AND expires_at>now()
                AND channel IN ('email','phone') FOR UPDATE''',(body.id,actor['id'],digest(token))).fetchone()
            valid=bool(challenge and hmac.compare_digest(challenge['proof'],candidate))
            if challenge and valid:
                if settings.email_auth_mode=='public' and (challenge['purpose'] in ('register','recover') or
                                                        challenge['channel']=='email' and challenge['purpose']=='link'):
                    raise HTTPException(403,'Скористайтеся підтвердженням через посилання в електронному листі')
                if challenge['purpose']=='register':
                    require_terms(challenge['registration_terms_version'],settings)
                    require_terms(body.terms_version,settings)
                    registration_names=body.checked_names()
                if challenge['purpose']=='recover' or (
                    challenge['channel']=='email' and challenge['purpose'] in ('register','link')
                ):
                    proposed_password=validate_new_password(body.password)
                if challenge['purpose']!='register':
                    conn.execute('UPDATE account_challenge SET used_at=now() WHERE id=%s',(body.id,))
            elif challenge:
                conn.execute('UPDATE account_challenge SET failures=failures+1 WHERE id=%s',(body.id,))
                audit(conn,'confirmation_failed')
        if not valid:
            raise HTTPException(401,'Код неправильний або втратив чинність')
        purpose,channel,address=(challenge[k] for k in ('purpose','channel','destination'))
        if purpose in ('link','confirm'):
            checked=member(request,store,write=True,recent=purpose=='link')
            checked['session_hash']=digest(token)
        else:
            guest(request,store)
        encoded=password_hash(proposed_password) if proposed_password is not None else None
        with store.pool.connection() as conn,conn.transaction():
            target = checked['id'] if purpose in ('link','confirm') else challenge['subject_account_id']
            if purpose in ('link','confirm'):
                lock_member(conn,request,checked,recent=purpose=='link')
            elif target:
                lock_accounts(conn,target)
            identity=account_id_for(conn,channel,address)
            if purpose in ('login','recover','confirm') and identity!=challenge['subject_account_id']:
                raise HTTPException(401,'Контакт змінився. Почніть підтвердження знову')
            if purpose=='confirm':
                if identity!=checked['id']:
                    raise HTTPException(401,'Контакт змінився. Почніть підтвердження знову')
                fresh_confirmation(conn,checked)
                return {'confirmed':True}
            if purpose=='link':
                attach(conn,checked['id'],channel,address)
                if channel=='phone':
                    conn.execute('UPDATE learner_account SET phone=%s WHERE id=%s',(address,checked['id']))
                if encoded:
                    conn.execute('UPDATE learner_account SET password_hash=%s WHERE id=%s',(encoded,checked['id']))
                disconnect_other_sessions(conn,checked)
                return {'linked':True}
            created=purpose=='register'
            if created:
                # Consume the email proof together with the account, activation and device.
                consumed=conn.execute('''UPDATE account_challenge SET used_at=now()
                    WHERE id=%s AND used_at IS NULL AND failures<5 AND expires_at>clock_timestamp()
                    RETURNING id''',(body.id,)).fetchone()
                if not consumed:
                    raise HTTPException(401,'Код неправильний або втратив чинність')
                if identity or (channel=='email' and legacy_email_owner(conn,address)):
                    raise HTTPException(409,'Контакт уже належить акаунту. Скористайтеся входом або відновленням')
                identity=claim_guest(conn,actor['id'],**registration_names,is_test=store.analytics_origin=='test')
                attach(conn,identity,channel,address)
                record_terms(conn,identity,challenge)
                match=challenge['school_code_digest']
                if match and not body.register_without_school_code:
                    try:
                        access=redeem_school_code(conn,identity,match)
                    except HTTPException as exc:
                        if exc.status_code!=409:
                            raise
                        access=None
                    if not access:
                        raise HTTPException(409,detail={
                            'code':'school_code_unavailable',
                            'message':'Код автошколи вже використаний або недоступний. Можете завершити реєстрацію з базовим доступом.',
                        })
            elif not identity:
                raise HTTPException(401,'Код неправильний або втратив чинність')
            elif purpose=='recover':
                revoke_sessions(conn,identity)
                audit(conn,'account_recovered',identity,identity)
            if encoded:
                conn.execute('UPDATE learner_account SET password_hash=%s WHERE id=%s',(encoded,identity))
            credentials=enroll(conn,request,identity)
            if purpose=='recover':
                conn.execute("UPDATE account_device_session SET reauthenticated_until=now()+interval '5 minutes' WHERE session_sha256=%s",
                             (digest(credentials[0]),))
        cookies(request,response,credentials,created)
        return {'signed_in':True}

    @router.post('/confirm/password')
    def confirm_password(body:SecretInput,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        rate_limit(store,request,'confirm-password',str(actor['id']))
        actor['session_hash']=digest(request.cookies[SESSION_COOKIE])
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor)
            row=conn.execute('SELECT password_hash FROM learner_account WHERE id=%s',(actor['id'],)).fetchone()
            ok=check_password(body.password,row['password_hash'])
            if ok:
                fresh_confirmation(conn,actor)
            else:
                audit(conn,'confirmation_failed',actor['id'],actor['id'])
        if not ok:
            raise HTTPException(401,'Пароль не підтверджено')
        return {'confirmed':True}

    @router.post('/password')
    def change_password(body:SecretInput,request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store,write=True,recent=True)
        if settings.email_auth_mode=='public' and not actor.get('pilot_alias'):
            raise HTTPException(403,'Щоб змінити пароль, скористайтеся відновленням доступу через підтверджену пошту')
        encoded=password_hash(validate_new_password(body.password))
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,recent=True)
            revoke_sessions(conn,actor['id'])
            conn.execute('UPDATE learner_account SET password_hash=%s WHERE id=%s',(encoded,actor['id']))
            conn.execute(password_limit.RESET_SQL,(actor['id'],))
            if not re.fullmatch(r'retset[0-9]{2}',body.password):
                conn.execute('UPDATE study_pilot_participant SET local_password_only=false WHERE account_id=%s AND local_password_only',
                             (actor['id'],))
            credentials=enroll(conn,request,actor['id'])
            audit(conn,'password_changed',actor['id'],actor['id'])
        cookies(request,response,credentials)
        return {'changed':True}

    @router.post('/recovery-keys')
    def recovery_keys(request:Request,store=Depends(learning)):
        actor=member(request,store,write=True,recent=True)
        keys=[secrets.token_urlsafe(32) for _ in range(5)]
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,recent=True)
            conn.execute('UPDATE account_recovery_key SET consumed_at=now() WHERE account_id=%s AND consumed_at IS NULL',(actor['id'],))
            for key in keys:
                conn.execute('INSERT INTO account_recovery_key(account_id,digest) VALUES(%s,%s)',(actor['id'],digest(key)))
            audit(conn,'recovery_keys_created',actor['id'],actor['id'])
        return {'keys':keys}

    @router.post('/recover/key')
    def recover(body:Recovery,request:Request,response:Response,store=Depends(learning)):
        guest(request,store)
        key_digest=digest(body.key)
        rate_limit(store,request,'recovery',key_digest,per_key=5)
        with store.pool.connection() as conn,conn.transaction():
            key=conn.execute('SELECT account_id FROM account_recovery_key WHERE digest=%s AND consumed_at IS NULL',
                             (key_digest,)).fetchone()
            if not key or (body.account_id and body.account_id!=key['account_id']):
                raise HTTPException(401,'Ключ відновлення недійсний')
            account_id=key['account_id']
            lock_accounts(conn,account_id)
            row=conn.execute('''UPDATE account_recovery_key SET consumed_at=now() WHERE account_id=%s
                AND digest=%s AND consumed_at IS NULL RETURNING account_id''',(account_id,key_digest)).fetchone()
            if not row:
                raise HTTPException(401,'Ключ відновлення недійсний')
            revoke_sessions(conn,account_id)
            credentials=enroll(conn,request,account_id)
            conn.execute("UPDATE account_device_session SET reauthenticated_until=now()+interval '5 minutes' WHERE session_sha256=%s",
                         (digest(credentials[0]),))
            audit(conn,'account_recovered',account_id,account_id)
        cookies(request,response,credentials)
        return {'signed_in':True}

    @router.post('/logout')
    def logout(request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store,write=True)
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor)
            conn.execute('UPDATE account_device_session SET revoked_at=now(),reauthenticated_until=NULL WHERE id=%s',
                         (actor['session_id'],))
            audit(conn,'signed_out',actor['id'],actor['id'],actor['device_id'])
        response.delete_cookie(SESSION_COOKIE,path='/api')
        return {'signed_out':True}

    @router.post('/refresh')
    def refresh(request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store,write=True)
        token=secrets.token_urlsafe(32)
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor)
            updated=conn.execute('''UPDATE account_device_session SET session_sha256=%s,expires_at=now()+%s*interval '1 second'
                WHERE id=%s AND session_sha256=%s AND revoked_at IS NULL AND expires_at>now()''',
                (digest(token),SESSION_SECONDS,actor['session_id'],digest(request.cookies[SESSION_COOKIE]))).rowcount
            if not updated:
                raise HTTPException(401,'Сеанс завершено')
        set_cookie(request,response,settings,SESSION_COOKIE,token,SESSION_SECONDS)
        return {'refreshed':True}

    @router.post('/google/start')
    def google_start(body:GoogleStart,request:Request,response:Response,store=Depends(learning)):
        if not providers.configured(settings,'google'):
            raise HTTPException(503,'Вхід через Google ще не налаштовано')
        require_secure_session(request)
        actor=guest(request,store) if body.purpose=='login' else member(request,store,write=True,recent=body.purpose=='link')
        names=body.checked_names() if body.purpose=='login' and any(getattr(body,field) for field in FIELDS) else dict.fromkeys(FIELDS,'')
        terms_version=require_terms(body.terms_version,settings) if names['first_name'] else None
        rate_limit(store,request,'google',str(actor['id']))
        state=secrets.token_urlsafe(32)
        verifier=secrets.token_urlsafe(48)
        nonce=secrets.token_urlsafe(32)
        flow=uuid4()
        callback=providers.redirect_uri(settings)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        original=resolve_profile(request,store)[1]
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('''INSERT INTO account_challenge(id,profile_id,session_hash,purpose,channel,destination,proof,expires_at,
                registration_first_name,registration_last_name,registration_middle_name,registration_nickname,
                registration_terms_version,registration_terms_at)
               VALUES(%s,%s,%s,%s,'google',%s,%s,now()+interval '10 minutes',%s,%s,%s,%s,%s,
                      CASE WHEN %s::boolean THEN clock_timestamp() END)''',
               (flow,actor['id'],digest(original),body.purpose,digest(state),f'{verifier}:{nonce}',
                *(names[field] for field in FIELDS),terms_version,bool(terms_version)))
        response.set_cookie('pdr_google',state,max_age=600,path='/api/account/google/callback',httponly=True,
                            secure=settings.cookie_secure or request.url.scheme=='https',samesite='lax')
        url='https://accounts.google.com/o/oauth2/v2/auth?'+urlencode({
            'client_id':settings.google_client_id,'redirect_uri':callback,'response_type':'code',
            'scope':'openid email','state':f'{flow}.{state}','nonce':nonce,'prompt':'select_account',
            'code_challenge':challenge,'code_challenge_method':'S256'})
        return {'url':url}

    @router.get('/google/callback',include_in_schema=False)
    def google_callback(request:Request,state:str=Query(default='',max_length=120),
                        code:str=Query(default='',max_length=2048),store=Depends(learning)):
        back=RedirectResponse('/#parameters',status_code=303)
        back.headers['Referrer-Policy']='no-referrer'
        back.delete_cookie('pdr_google',path='/api/account/google/callback')
        try:
            require_secure_session(request)
            flow,secret=state.split('.',1)
            if not code or not TOKEN.fullmatch(secret) or not hmac.compare_digest(secret,request.cookies.get('pdr_google','')):
                raise ValueError('Invalid OAuth response')
            with store.pool.connection() as conn,conn.transaction():
                pending=conn.execute('''DELETE FROM account_challenge WHERE id=%s AND channel='google'
                    AND destination=%s AND expires_at>now() RETURNING *''',(UUID(flow),digest(secret))).fetchone()
            if not pending:
                raise ValueError('Expired OAuth flow')
            verifier,nonce=pending['proof'].split(':',1)
            claims=providers.exchange_google(settings,code,verifier,nonce)
            with store.pool.connection() as conn,conn.transaction():
                identity=account_id_for(conn,'google',claims['sub'])
                if pending['purpose'] in ('link','confirm'):
                    lock_accounts(conn,pending['profile_id'])
                    actor=conn.execute('''SELECT a.id,d.id AS device_id,s.id AS session_id,s.reauthenticated_until FROM learner_account a
                       JOIN account_device d ON d.account_id=a.id JOIN account_device_session s ON s.device_id=d.id
                       WHERE a.id=%s AND s.session_sha256=%s AND d.device_sha256=%s AND d.slot IS NOT NULL
                       AND s.revoked_at IS NULL AND s.expires_at>now() AND a.deleted_at IS NULL
                       AND (a.blocked_until IS NULL OR a.blocked_until<=now())''',
                       (pending['profile_id'],pending['session_hash'],digest(request.cookies.get(DEVICE_COOKIE,'')))).fetchone()
                    identity=account_id_for(conn,'google',claims['sub'])
                    if not actor or (pending['purpose']=='confirm' and identity!=actor['id']):
                        raise ValueError('OAuth account changed')
                    if pending['purpose']=='link':
                        if not actor['reauthenticated_until'] or actor['reauthenticated_until']<=datetime.now(timezone.utc):
                            raise ValueError('Reauthentication expired')
                        attach(conn,actor['id'],'google',claims['sub'])
                        disconnect_other_sessions(conn,actor)
                    else:
                        actor['session_hash']=pending['session_hash']
                        fresh_confirmation(conn,actor)
                    return back
                created=identity is None
                if created:
                    if settings.email_auth_mode=='public':
                        raise HTTPException(403,'Нові акаунти підтверджуються через електронну пошту')
                    email=claims.get('email')
                    address=email.lower() if isinstance(email,str) and claims.get('email_verified') is True else ''
                    if address and (account_id_for(conn,'email',address) or legacy_email_owner(conn,address)):
                        raise HTTPException(409,'Підключіть Google у наявному акаунті')
                    if (not pending['registration_first_name'] or not pending['registration_last_name']
                            or pending['registration_terms_version']!=settings.terms_version):
                        raise GoogleRegistrationRequired()
                    names=validate_values({field:pending['registration_'+field] for field in FIELDS}, required=REQUIRED)
                    identity=claim_guest(conn,pending['profile_id'],**names,is_test=store.analytics_origin=='test')
                    record_terms(conn,identity,pending)
                    attach(conn,identity,'google',claims['sub'])
                    # Google is authoritative for Gmail and hosted Workspace addresses.
                    if address and (address.endswith('@gmail.com') or claims.get('hd')):
                        attach(conn,identity,'email',clean_destination('email',address))
                else:
                    lock_accounts(conn,identity)
                    if account_id_for(conn,'google',claims['sub'])!=identity:
                        raise ValueError('Google identity changed')
                credentials=enroll(conn,request,identity)
            cookies(request,back,credentials,created)
        except (ValueError,HTTPException) as exc:
            if isinstance(exc,DeviceLimitReached):
                from .account_users import record_device_denial
                record_device_denial(store,exc)
            # Stable reason codes, never provider errors or query credentials.
            reason=('devices' if isinstance(exc,DeviceLimitReached) else
                    'register' if isinstance(exc,GoogleRegistrationRequired) else 'failed')
            back.headers['location']='/#parameters?google='+reason
        return back

    install_profile_routes(router,learning,settings,member)
    from .liqpay import install_payment_routes
    install_payment_routes(router,learning,settings,member)
    install_admin_routes(router,learning,settings,member)
    from .account_users import install_user_routes
    install_user_routes(router,learning,settings,member)
    from .school_account_access import install_account_grants
    install_account_grants(router,learning,settings,member)
    from .forum import install_forum_routes
    install_forum_routes(router,learning,member)
    from .notifications import install_notification_routes
    install_notification_routes(router,learning,member)
    from .learning_streak import install_streak_routes
    install_streak_routes(router,learning,member)
    from .personal_review import install_review_routes
    install_review_routes(router,learning,member,settings)
    install_problem_routes(router,learning,member)
    install_analytics_routes(router,learning,settings,member)
    from .pro_interest import install_pro_interest_routes
    install_pro_interest_routes(router,learning,member)
    from .study_pilot import install_pilot_routes
    install_pilot_routes(router,learning,settings,member)
    from .email_auth import install as install_email_auth
    install_email_auth(router,learning,settings,guest,authenticating,member,cookies)
    if settings.android_offline_enabled:
        from .android_offline import install_offline_routes
        install_offline_routes(router,learning,settings,member,rate_limit)
    from .learning_interactions import install_learning_interactions
    install_learning_interactions(router,learning,settings,member,rate_limit)
    return router
