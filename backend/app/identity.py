"""Opaque server-issued identity; the database stores only the token digest."""
import hashlib,hmac,re,secrets
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from fastapi import HTTPException

COOKIE='pdr_anonymous'
MAX_AGE=365*24*60*60


def token_hash(token):return hashlib.sha256(token.encode()).hexdigest()
def csrf_value(token):return hashlib.sha256(('degree-pdr-csrf:'+token).encode()).hexdigest()


def same_origin(request,settings):
    origin=request.headers.get('origin')
    if (origin and origin not in settings.allowed_origins) or request.headers.get('sec-fetch-site')=='cross-site':
        raise HTTPException(403,'Запит з іншого сайту відхилено')


def resolve_profile(request,store,required=True):
    if getattr(store,'accounts_enabled',False) is True:
        from .accounts import SESSION_COOKIE,session_in
        if SESSION_COOKIE in request.cookies:
            with store.pool.connection() as conn:
                profile=session_in(conn,request)
                if profile and profile['last_seen_at'] < datetime.now(timezone.utc)-timedelta(minutes=5):
                    conn.execute('''UPDATE account_device SET last_seen_at=now()
                        WHERE id=%s AND last_seen_at<now()-interval '5 minutes'
                        AND EXISTS (SELECT 1 FROM account_device_session s
                            WHERE s.device_id=account_device.id AND s.session_sha256=%s
                                AND s.revoked_at IS NULL AND s.expires_at>now())''',
                        (profile['device_id'],token_hash(request.cookies[SESSION_COOKIE])))
            if profile:return profile,request.cookies[SESSION_COOKIE]
            if required:raise HTTPException(401,'Сеанс акаунта завершено. Увійдіть знову')
            return None,None
    token=request.cookies.get(COOKIE,'')
    profile=store.profile(token_hash(token)) if re.fullmatch(r'[A-Za-z0-9_-]{43}',token) else None
    if profile:return profile,token
    if required:raise HTTPException(401,'Відновіть анонімну сесію та повторіть запит')
    return None,None


def require_secure_session(request):
    if request.url.scheme!='https' and request.url.hostname not in ('127.0.0.1','localhost','testserver'):
        raise HTTPException(503,'Для захищеної сесії потрібен HTTPS')


def has_school_access(profile,store):
    if getattr(store,'accounts_enabled',False) is not True:return True
    from .accounts import learning_access
    return learning_access(profile,getattr(store,'research_account_ids',()))


def school_access(request,store):
    if getattr(store,'accounts_enabled',False) is not True:return True
    profile,_=resolve_profile(request,store,False)
    return has_school_access(profile,store)


def school_access_required():
    return HTTPException(403,'Потрібен доступ PRO',headers={'X-PDR-Required-Access':'school'})


def require_school_access(request,store):
    if not school_access(request,store):
        raise school_access_required()


def bootstrap(request,response,store,settings):
    same_origin(request,settings)
    profile,token=resolve_profile(request,store,False)
    enabled=getattr(store,'accounts_enabled',False) is True
    if enabled:
        from .accounts import SESSION_COOKIE,public_account
        if profile and 'device_id' in profile:
            return {'anonymous':False,'persistent':True,'csrf_token':csrf_value(token),
                    'account':public_account(profile,research_ids=getattr(store,'research_account_ids',()))}
        if SESSION_COOKIE in request.cookies:
            response.delete_cookie(SESSION_COOKIE,path='/api')
            # Reuse an independent guest profile from before login, if present.
            guest=request.cookies.get(COOKIE,'')
            if re.fullmatch(r'[A-Za-z0-9_-]{43}',guest):
                profile=store.profile(token_hash(guest))
                if profile:token=guest
    if profile is None:
        require_secure_session(request)
        token=secrets.token_urlsafe(32)
        expires=datetime.now(timezone.utc)+timedelta(seconds=MAX_AGE)
        store.create_profile(uuid4(),token_hash(token),expires)
        response.set_cookie(COOKIE,token,max_age=MAX_AGE,expires=expires,path='/api',httponly=True,
                            secure=settings.cookie_secure or request.url.scheme=='https',samesite='strict')
    session={'anonymous':True,'csrf_token':csrf_value(token),'persistent':True}
    if enabled:session['account']=public_account()
    return session


def authorize_write(request,store,settings):
    same_origin(request,settings)
    profile,token=resolve_profile(request,store)
    supplied=request.headers.get('x-csrf-token','')
    if not hmac.compare_digest(supplied.encode('utf-8'),csrf_value(token).encode('ascii')):raise HTTPException(403,'Не пройдено CSRF-перевірку')
    return profile
