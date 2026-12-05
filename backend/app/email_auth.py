"""Email links share the regular account, guest profile and device-session system."""
from datetime import datetime, timedelta, timezone
import hmac
import logging
import re
import secrets
import unicodedata

from fastapi import BackgroundTasks, Depends, HTTPException, Request, Response
from psycopg import Error as DatabaseError
from psycopg_pool import PoolTimeout
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

from . import auth_mail, password_login_limit
from .account_admin import available_school_code, redeem_school_code
from .account_routes import (RegistrationNames, account_id_for, attach, audit, claim_guest, clean_destination,
                             enroll, legacy_email_owner, rate_limit, record_terms, require_terms, revoke_sessions,
                             validate_new_password)
from .accounts import code_digest, digest, lock_member, password_hash, set_cookie

log=logging.getLogger(__name__)
NEUTRAL='Якщо обліковий запис із цією електронною адресою існує та доступний для відновлення, ми надішлемо відповідний лист'
TOKEN=r'^[A-Za-z0-9_-]{43}$'
REGISTRATION_COOKIE='pdr_email_registration'
REGISTRATION_SECONDS=24*60*60
RESEND_SECONDS=60


class Address(BaseModel):
    model_config=ConfigDict(extra='forbid')
    email: str=Field(min_length=3,max_length=254)


class Registration(Address,RegistrationNames):
    password: str=Field(max_length=128,repr=False)
    confirmation: str=Field(max_length=128,repr=False)
    terms_version: str=Field(max_length=40)
    phone: str=Field(default='',max_length=32)
    school_code: str=Field(default='',pattern=r'^(?:[0-9]{8})?$')


class Link(BaseModel):
    model_config=ConfigDict(extra='forbid')
    token: str=Field(pattern=TOKEN,repr=False)
    password: str=Field(default='',max_length=128,repr=False)
    confirmation: str=Field(default='',max_length=128,repr=False)
    without_school_code: bool=False
    school_code: str=Field(default='',pattern=r'^(?:[0-9]{8})?$',repr=False)
    confirm_legacy: bool=False


def confirmed_password(password,confirmation):
    value=unicodedata.normalize('NFC',password)
    if value!=unicodedata.normalize('NFC',confirmation):
        raise HTTPException(422,'Паролі не збігаються')
    return validate_new_password(value)


def require_ready(settings):
    if settings.email_auth_mode=='off':
        raise HTTPException(404,'Підтвердження за посиланням ще недоступне')
    if not auth_mail.ready(settings):
        raise HTTPException(503,'Надсилання листів тимчасово недоступне')


def require_registration_open(settings):
    if not settings.email_registration_open:
        raise HTTPException(503,'Реєстрація тимчасово недоступна')


def lock_address(conn,address):
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('pdr:email-auth:'||%s,0))",(address,))


def identity(conn,address):
    return account_id_for(conn,'email',address) or legacy_email_owner(conn,address)


def email_owner(conn,address):
    return conn.execute('''SELECT a.id,a.password_hash,v.address IS NOT NULL AS proven
        FROM learner_account a JOIN account_identity i ON i.account_id=a.id AND i.provider='email'
        LEFT JOIN account_email_proof v ON v.account_id=a.id AND v.address=i.subject
        WHERE i.subject=%s AND a.deleted_at IS NULL AND (a.blocked_until IS NULL OR a.blocked_until<=now())
        AND NOT EXISTS(SELECT 1 FROM study_pilot_participant p WHERE p.account_id=a.id)''',(address,)).fetchone()


def issue(conn,settings,purpose,address,owner,payload):
    token=secrets.token_urlsafe(32)
    hashed=digest(token)
    lifetime=timedelta(minutes=30) if purpose=='recover' else timedelta(hours=24)
    claimed=conn.execute('''INSERT INTO account_email_link(purpose,address,profile_id,payload,token_sha256,sent_at,expires_at)
        VALUES(%s,%s,%s,%s,%s,statement_timestamp(),statement_timestamp()+%s)
        ON CONFLICT(purpose,address) DO UPDATE SET profile_id=excluded.profile_id,payload=excluded.payload,
          token_sha256=excluded.token_sha256,sent_at=excluded.sent_at,expires_at=excluded.expires_at,consumed_at=NULL
        WHERE account_email_link.sent_at<=clock_timestamp()-%s RETURNING token_sha256''',
        (purpose,address,owner,Jsonb(payload),hashed,lifetime,timedelta(seconds=RESEND_SECONDS))).fetchone()
    if claimed:
        auth_mail.reserve_mail(conn,settings)
        return token,hashed


def deliver(settings,address,kind, token,hashed):
    try:
        auth_mail.send(settings,address,kind,hashed,token)
    except auth_mail.MailUnavailable:
        # Retry at the normal resend interval. An uncertain response may still
        # have delivered this link, so its database proof remains usable.
        log.warning('Transactional account mail unavailable (%s)',kind)
        return False
    return True


def notify(settings,store,address,kind,hashed):
    try:
        with store.pool.connection() as conn,conn.transaction():
            auth_mail.reserve_mail(conn,settings)
    except (auth_mail.MailQuotaExceeded,DatabaseError,PoolTimeout):
        log.warning('Transactional account notification deferred by quota (%s)',kind)
        return
    deliver(settings,address,kind,None,hashed)


def registration_browser(request,profile,row):
    proof=request.cookies.get(REGISTRATION_COOKIE,'')
    expected=row['payload'].get('browser_sha256','')
    if (profile['id']==row['profile_id'] and 'device_id' not in profile and expected
            and re.fullmatch(TOKEN,proof) and hmac.compare_digest(expected,digest(proof))):
        return proof
    return None


def install(router,learning,settings,guest,authenticate,member,cookies):
    def throttle(request,store,action,address='',per_key=5,per_ip=65,seconds=3600):
        return rate_limit(store,request,'email-link:'+action,digest(address) if address else '',
                          per_key=per_key,per_ip=per_ip,seconds=seconds,reject=False)

    @router.post('/email/register')
    def register(body:Registration,request:Request,response:Response,tasks:BackgroundTasks,store=Depends(learning)):
        require_ready(settings)
        require_registration_open(settings)
        profile=guest(request,store)
        address=clean_destination('email',body.email)
        if throttle(request,store,'register',address):
            raise HTTPException(429,'Забагато запитів. Спробуйте пізніше')
        require_terms(body.terms_version,settings)
        names=body.checked_names()
        phone=clean_destination('phone',body.phone) if body.phone.strip() else ''
        value=confirmed_password(body.password,body.confirmation)
        hashed=password_hash(value)
        school=code_digest(settings,body.school_code) if body.school_code else None
        browser=secrets.token_urlsafe(32)
        try:
            with store.pool.connection() as conn,conn.transaction():
                lock_address(conn,address)
                if school and not available_school_code(conn,school):
                    message='Код автошколи недійсний або вже використаний'
                    return JSONResponse(status_code=422,content={'detail':message,'fields':{'school_code':message}})
                if identity(conn,address):
                    return {'status':'requested'}
                payload={'names':names,'phone':phone,'password_hash':hashed,'school_code':school,
                         'browser_sha256':digest(browser),
                         'terms_version':settings.terms_version,'terms_at':datetime.now(timezone.utc).isoformat()}
                result=issue(conn,settings,'register',address,profile['id'],payload)
        except auth_mail.MailQuotaExceeded:
            log.warning('Transactional registration deferred by quota')
            return {'status':'requested'}
        if result:
            set_cookie(request,response,settings,REGISTRATION_COOKIE,browser,REGISTRATION_SECONDS)
            tasks.add_task(deliver,settings,address,'verify',*result)
        return {'status':'requested'}

    @router.post('/email/resend')
    def resend(body:Address,request:Request,response:Response,tasks:BackgroundTasks,store=Depends(learning)):
        require_ready(settings)
        require_registration_open(settings)
        profile=guest(request,store)
        address=clean_destination('email',body.email)
        if throttle(request,store,'resend',address):
            return {'status':'requested'}
        try:
            with store.pool.connection() as conn,conn.transaction():
                lock_address(conn,address)
                pending=conn.execute('''SELECT profile_id,payload FROM account_email_link WHERE purpose='register'
                    AND address=%s AND consumed_at IS NULL AND expires_at>now()''',(address,)).fetchone()
                browser=registration_browser(request,profile,pending) if pending else None
                if not browser:
                    return {'status':'requested'}
                result=issue(conn,settings,'register',address,pending['profile_id'],pending['payload'])
        except (auth_mail.MailQuotaExceeded,DatabaseError,PoolTimeout):
            log.warning('Registration reminder deferred by quota')
            return {'status':'requested'}
        if result:
            set_cookie(request,response,settings,REGISTRATION_COOKIE,browser,REGISTRATION_SECONDS)
            tasks.add_task(deliver,settings,address,'verify',*result)
        return {'status':'requested'}

    @router.get('/email/legacy')
    def legacy_state(request:Request,store=Depends(learning)):
        require_ready(settings)
        actor=member(request,store)
        address=actor.get('email') or actor.get('login','')
        if not address or '@' not in address or actor.get('pilot_alias'):
            return {'eligible':False,'verified':False}
        with store.pool.connection() as conn:
            row=email_owner(conn,address)
        return {'eligible':True,'verified':bool(row and row['proven'])}

    @router.post('/email/legacy')
    def legacy_verify(request:Request,store=Depends(learning)):
        require_ready(settings)
        actor=member(request,store,write=True,recent=True)
        address=actor.get('email') or actor.get('login','')
        if not address or '@' not in address or actor.get('pilot_alias'):
            raise HTTPException(403,'Підтвердження цієї адреси недоступне')
        if throttle(request,store,'legacy',address):
            raise HTTPException(429,'Забагато запитів. Спробуйте пізніше')
        try:
            with store.pool.connection() as conn,conn.transaction():
                lock_address(conn,address)
                lock_member(conn,request,actor,recent=True)
                if identity(conn,address)!=actor['id']:
                    raise HTTPException(409,'Не вдалося підтвердити адресу акаунта')
                known=email_owner(conn,address)
                if known and known['proven']:
                    return {'status':'verified'}
                result=issue(conn,settings,'verify',address,actor['id'],{})
        except auth_mail.MailQuotaExceeded:
            raise HTTPException(503,'Ліміт надсилання листів вичерпано. Спробуйте пізніше.') from None
        if not result:
            raise HTTPException(429,'Зачекайте 60 секунд між запитами')
        if not deliver(settings,address,'verify',*result):
            raise HTTPException(503,'Поштовий сервіс не підтвердив прийняття листа. Спробуйте пізніше.')
        return {'status':'accepted'}

    @router.post('/email/recover')
    def recover(body:Address,request:Request,tasks:BackgroundTasks,store=Depends(learning)):
        require_ready(settings)
        guest(request,store)
        address=clean_destination('email',body.email)
        if not throttle(request,store,'recover',address):
            tasks.add_task(send_recovery,store,address)
        return {'status':'requested','message':NEUTRAL}

    def issue_recovery(conn,address,owner):
        return issue(conn,settings,'recover',address,owner['id'],
                     {'password_version':digest(owner['password_hash'] or '')})

    def send_recovery(store,address):
        try:
            with store.pool.connection() as conn,conn.transaction():
                lock_address(conn,address)
                owner=email_owner(conn,address)
                if not owner or not owner['proven']:
                    return
                result=issue_recovery(conn,address,owner)
        except (auth_mail.MailQuotaExceeded,DatabaseError,PoolTimeout):
            log.warning('Recovery email deferred by quota')
            return
        if result:
            deliver(settings,address,'recover',*result)

    @router.post('/email/change-password')
    def change_password(request:Request,store=Depends(learning)):
        require_ready(settings)
        actor=member(request,store,write=True)
        address=actor.get('email')
        if actor.get('pilot_alias') or not address:
            raise HTTPException(403,'Для зміни пароля за посиланням потрібна підтверджена електронна пошта')
        if throttle(request,store,'recover',address):
            raise HTTPException(429,'Забагато запитів. Спробуйте пізніше')
        try:
            with store.pool.connection() as conn,conn.transaction():
                lock_address(conn,address)
                current=lock_member(conn,request,actor)
                owner=email_owner(conn,address)
                if current.get('email')!=address or not owner or owner['id']!=actor['id'] or not owner['proven']:
                    raise HTTPException(403,'Спочатку підтвердьте електронну пошту')
                result=issue_recovery(conn,address,owner)
        except auth_mail.MailQuotaExceeded:
            raise HTTPException(503,'Ліміт надсилання листів вичерпано. Спробуйте пізніше.') from None
        if not result:
            raise HTTPException(429,f'Зачекайте {RESEND_SECONDS} секунд між запитами')
        if not deliver(settings,address,'recover',*result):
            raise HTTPException(503,'Поштовий сервіс не підтвердив прийняття листа. Спробуйте пізніше.')
        return {'status':'accepted','resend_after':RESEND_SECONDS}

    def locked_link(conn, token, purposes):
        hashed=digest(token)
        found=conn.execute('SELECT address FROM account_email_link WHERE token_sha256=%s AND purpose=ANY(%s)',
                           (hashed,purposes)).fetchone()
        if not found:
            return None,'invalid'
        lock_address(conn,found['address'])
        row=conn.execute('''SELECT *,expires_at<=clock_timestamp() AS expired FROM account_email_link
            WHERE token_sha256=%s AND purpose=ANY(%s) FOR UPDATE''',(hashed,purposes)).fetchone()
        if not row or row['consumed_at']:
            return None,'invalid'
        return (None,'expired') if row['expired'] else (row,None)

    def spend(conn,row):
        conn.execute("UPDATE account_email_link SET consumed_at=clock_timestamp(),payload='{}' WHERE token_sha256=%s",
                     (row['token_sha256'],))

    @router.post('/email/confirm')
    def confirm(body:Link,request:Request,response:Response,tasks:BackgroundTasks,store=Depends(learning)):
        require_ready(settings)
        actor=authenticate(request,store)
        if throttle(request,store,'confirm',str(actor['id']),per_key=15,per_ip=160):
            raise HTTPException(429,'Забагато спроб. Спробуйте пізніше')
        with store.pool.connection() as conn,conn.transaction():
            row,status=locked_link(conn,body.token,['register','verify'])
            if status:
                return {'status':status}
            address,owner,payload=row['address'],row['profile_id'],row['payload']
            if row['purpose']=='register':
                require_registration_open(settings)
                if 'device_id' in actor:
                    return {'status':'account_open'}
                if not registration_browser(request,actor,row):
                    return {'status':'original_browser_required'}
                if identity(conn,address):
                    spend(conn,row)
                    return {'status':'invalid'}
                require_terms(payload['terms_version'],settings)
                # Production can classify learning observations as test data independently of signup.
                is_test=not settings.public_mode and store.analytics_origin=='test'
                claim_guest(conn,owner,**payload['names'],is_test=is_test)
                conn.execute('UPDATE learner_account SET password_hash=%s,phone=%s WHERE id=%s',
                             (payload['password_hash'],payload['phone'],owner))
                record_terms(conn,owner,{'registration_terms_version':payload['terms_version'],
                                        'registration_terms_at':datetime.fromisoformat(payload['terms_at'])})
                school=code_digest(settings,body.school_code) if body.school_code else payload.get('school_code')
                if school and not body.without_school_code:
                    try:
                        access=redeem_school_code(conn,owner,school)
                    except HTTPException as exc:
                        if exc.status_code!=409:
                            raise
                        access=None
                    if not access:
                        raise HTTPException(409,detail={'code':'school_code_unavailable',
                            'message':'Код автошколи недоступний. Введіть інший код або завершіть без PRO.'})
                credentials=enroll(conn,request,owner)
            elif 'device_id' in actor and actor['id']!=owner:
                return {'status':'account_open'}
            elif not body.confirm_legacy:
                return {'status':'legacy_confirmation_required'}
            elif identity(conn,address)!=owner or not conn.execute('''SELECT 1 FROM learner_account WHERE id=%s AND deleted_at IS NULL
                    AND (blocked_until IS NULL OR blocked_until<=now())
                    AND NOT EXISTS(SELECT 1 FROM study_pilot_participant WHERE account_id=%s) FOR UPDATE''',(owner,owner)).fetchone():
                return {'status':'invalid'}
            attach(conn,owner,'email',address)
            conn.execute('''INSERT INTO account_email_proof(account_id,address) VALUES(%s,%s)
                ON CONFLICT(account_id) DO UPDATE SET address=excluded.address,verified_at=clock_timestamp()''',(owner,address))
            spend(conn,row)
            audit(conn,'email_address_verified',owner,owner)
        if row['purpose']=='register':
            cookies(request,response,credentials,created=True)
            response.delete_cookie(REGISTRATION_COOKIE,path='/api')
            tasks.add_task(notify,settings,store,address,'welcome',row['token_sha256'])
            return {'status':'signed_in'}
        return {'status':'verified'}

    @router.post('/email/reset')
    def reset(body:Link,request:Request,tasks:BackgroundTasks,store=Depends(learning)):
        require_ready(settings)
        authenticate(request,store)
        if throttle(request,store,'reset',body.token,per_ip=160):
            raise HTTPException(429,'Забагато спроб. Спробуйте пізніше')
        # Hash without holding a database lock, then recheck the token and
        # password version before writing.
        with store.pool.connection() as conn,conn.transaction():
            row,status=locked_link(conn,body.token,['recover'])
        if status:
            return {'status':status}
        encoded=password_hash(confirmed_password(body.password,body.confirmation))
        with store.pool.connection() as conn,conn.transaction():
            row,status=locked_link(conn,body.token,['recover'])
            if status:
                return {'status':status}
            owner=row['profile_id']
            conn.execute('SELECT id FROM learner_account WHERE id=%s FOR UPDATE',(owner,))
            found=email_owner(conn,row['address'])
            if (not found or not found['proven'] or found['id']!=owner
                    or digest(found['password_hash'] or '')!=row['payload']['password_version']):
                return {'status':'invalid'}
            revoke_sessions(conn,owner)
            conn.execute('UPDATE learner_account SET password_hash=%s WHERE id=%s',(encoded,owner))
            conn.execute(password_login_limit.RESET_SQL,(owner,))
            spend(conn,row)
            audit(conn,'email_password_reset',owner,owner)
        tasks.add_task(notify,settings,store,row['address'],'changed',row['token_sha256'])
        return {'status':'changed'}


def cleanup(pool):
    with pool.connection() as conn,conn.transaction():
        conn.execute('''DELETE FROM account_email_link link USING learner_account account
            WHERE account.id=link.profile_id AND account.deleted_at IS NOT NULL''')
        conn.execute("UPDATE account_email_link SET payload='{}' WHERE expires_at<=now() AND payload<>'{}'")
        conn.execute("DELETE FROM account_email_link WHERE expires_at<now()-interval '24 hours'")
        conn.execute("DELETE FROM account_email_quota WHERE starts_at<now()-interval '62 days'")
