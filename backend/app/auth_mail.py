"""Render and send transactional account mail without storing its contents."""
from datetime import datetime, timezone
from html import escape
import json
from email.utils import parseaddr
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID

def ready(settings):
    origin=settings.public_base_url.rstrip('/')
    return bool(settings.resend_api_key and settings.resend_api_key.get_secret_value()
                and settings.resend_tracking_disabled
                and origin=='https://'+urlsplit(settings.public_origin).netloc
                and urlsplit(origin).scheme=='https'
                and parseaddr(settings.resend_from_email)[1]=='noreply@karaiuz.app')


COPY={
    'verify':('Підтвердження електронної пошти',
        'Відкрийте посилання, щоб підтвердити адресу. Якщо ви реєструєтеся, використайте той самий браузер.',
        'Підтвердити електронну пошту','Посилання діє 24 години. Якщо ви не надсилали запит, проігноруйте цей лист.'),
    'welcome':('Вітаємо у Тестах ПДР України!',
        'Реєстрацію завершено. Проходьте тести за темами, готуйтеся до іспиту й зберігайте прогрес.',
        'Розпочати навчання','Якщо ви не підтверджували адресу, перевірте безпеку своєї поштової скриньки.'),
    'recover':('Відновлення пароля',
        'Відкрийте сторінку та встановіть новий пароль для свого акаунта.',
        'Встановити новий пароль','Посилання діє 30 хвилин. Якщо ви не надсилали запит, проігноруйте цей лист.'),
    'changed':('Ваш пароль змінено',
        'Пароль акаунта змінено. Попередні серверні сеанси завершено.',
        'Перейти до входу','Якщо це зробили не ви, відновіть доступ і перевірте безпеку поштової скриньки.'),
}


def render(origin, kind, token=None, *, pilot=False, requested_at=None):
    subject,body,action,footer=COPY[kind]
    path={'verify':'email-confirm','recover':'email-reset'}.get(kind)
    title=subject
    stamp=''
    if path:
        target=origin+('/?email-pilot=1' if pilot else '/?email-link=1')+'#'+path+'/'+token
        if requested_at:
            stamp=requested_at.strftime('%d.%m.%Y, %H:%M UTC')
            subject=f'{subject} · {stamp}'
    else:
        target=origin+('/' if kind=='welcome' else '/?auth=password'+('&email-pilot=1' if pilot else ''))
    logo=escape(origin+'/brand/app-192.png',quote=True)
    safe_target=escape(target,quote=True)
    request_detail=f'Час запиту: {stamp}' if stamp else ''
    return {'subject':subject,'text':'\n\n'.join(filter(None,(title,f'{action}: {target}',body,request_detail,footer,'Тести ПДР України'))),
        'html':f'''<!doctype html><html lang="uk"><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<body style="margin:0;background:#f6f4f3;color:#232027;font-family:Arial,sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#fff;border-radius:16px">
<tr><td style="padding:20px"><img src="{logo}" alt="" width="36" height="36" style="vertical-align:middle;margin-right:8px"><strong>Тести ПДР України</strong>
<h1 style="font-size:21px;line-height:1.25;margin:16px 0 12px">{title}</h1>
<p style="margin:12px 0"><a style="background:#a62038;color:#fff;font-weight:bold;padding:13px 18px;border-radius:8px;text-decoration:none;display:inline-block" href="{safe_target}">{action}</a></p>
<p style="font-size:16px;line-height:1.55">{body}</p>
{f'<p style="font-size:13px;color:#58515b">{request_detail}</p>' if request_detail else ''}
<p style="font-size:14px;line-height:1.5;color:#58515b">{footer}</p>
<p style="font-size:13px;color:#58515b">pdr.karaiuz.app</p></td></tr></table></td></tr></table></body></html>'''}


class MailUnavailable(Exception):
    pass


class MailQuotaExceeded(Exception):
    pass


def reserve_mail(conn, settings):
    now=datetime.now(timezone.utc)
    periods=[
        ('day',now.replace(hour=0,minute=0,second=0,microsecond=0),settings.resend_daily_limit),
        ('month',now.replace(day=1,hour=0,minute=0,second=0,microsecond=0),settings.resend_monthly_limit),
    ]
    for period,start,limit in periods:
        row=conn.execute('''INSERT INTO account_email_quota(period,starts_at,attempts) VALUES(%s,%s,1)
            ON CONFLICT(period,starts_at) DO UPDATE SET attempts=account_email_quota.attempts+1
            WHERE account_email_quota.attempts<%s RETURNING attempts''',(period,start,limit)).fetchone()
        if not row:
            raise MailQuotaExceeded


def send(settings, address, kind, identifier, token=None):
    content=render(settings.public_base_url.rstrip('/'),kind,token,pilot=settings.email_auth_mode=='pilot',
                   requested_at=datetime.now(timezone.utc))
    send_message(settings,address,kind,identifier,content)


def send_message(settings,address,kind,identifier,content):
    return send_request(mail_request(settings,address,kind,identifier,content))


def mail_request(settings,address,kind,identifier,content):
    sender=parseaddr(settings.resend_from_email)[1]
    # JSON Unicode escapes keep the on-wire bytes ASCII and decode to the
    # original Cyrillic strings, independent of the Windows console codepage.
    body=json.dumps({**content,'from':f'Тести ПДР України <{sender}>','to':[address]})
    return Request('https://api.resend.com/emails',method='POST',
        data=body.encode('utf-8'),
        headers={'Authorization':'Bearer '+settings.resend_api_key.get_secret_value(),
                 'Content-Type':'application/json; charset=utf-8','Idempotency-Key':f'pdr-auth/{kind}/{identifier}',
                 'User-Agent':'PDR-Auth/1'})


def send_request(request):
    for attempt in range(2):
        try:
            with urlopen(request,timeout=5) as response:
                return UUID(json.load(response)['id'])
        except HTTPError as exc:
            if exc.code not in (500,502,503,504) or attempt:
                raise MailUnavailable from None
        except (URLError,TimeoutError,KeyError,ValueError,TypeError):
            if attempt:
                raise MailUnavailable from None
