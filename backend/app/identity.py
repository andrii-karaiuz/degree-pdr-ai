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
    token=request.cookies.get(COOKIE,'')
    profile=store.profile(token_hash(token)) if re.fullmatch(r'[A-Za-z0-9_-]{43}',token) else None
    if profile:return profile,token
    if required:raise HTTPException(401,'Відновіть анонімну сесію та повторіть запит')
    return None,None


def bootstrap(request,response,store,settings):
    same_origin(request,settings)
    profile,token=resolve_profile(request,store,False)
    if profile is None:
        if request.url.scheme!='https' and request.url.hostname not in ('127.0.0.1','localhost','testserver'):
            raise HTTPException(503,'Для захищеної сесії потрібен HTTPS')
        token=secrets.token_urlsafe(32)
        expires=datetime.now(timezone.utc)+timedelta(seconds=MAX_AGE)
        store.create_profile(uuid4(),token_hash(token),expires)
        response.set_cookie(COOKIE,token,max_age=MAX_AGE,expires=expires,path='/api',httponly=True,
                            secure=settings.cookie_secure or request.url.scheme=='https',samesite='strict')
    return {'anonymous':True,'csrf_token':csrf_value(token),'persistent':True}


def authorize_write(request,store,settings):
    same_origin(request,settings)
    profile,token=resolve_profile(request,store)
    supplied=request.headers.get('x-csrf-token','')
    if not hmac.compare_digest(supplied.encode('utf-8'),csrf_value(token).encode('ascii')):raise HTTPException(403,'Не пройдено CSRF-перевірку')
    return profile
