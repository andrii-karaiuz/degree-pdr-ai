"""Network adapters. Tests substitute these at the delivery/exchange boundary."""
import base64
import json
import re
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from fastapi import HTTPException


LOCAL_HTTP_HOSTS = ('127.0.0.1', 'localhost')


def validate_local_smtp(settings):
    if not settings.smtp_local_test:
        return
    origins = [urlsplit(origin) for origin in (settings.public_origin,*settings.allowed_origins)]
    if (settings.public_mode or not settings.accounts_enabled or settings.smtp_host not in ('127.0.0.1','::1')
        or settings.smtp_implicit_tls or settings.smtp_user or settings.smtp_password or not settings.smtp_from
        or any(origin.scheme not in ('http','https') or origin.hostname not in LOCAL_HTTP_HOSTS for origin in origins)):
        raise ValueError('Test SMTP requires loopback development and an unauthenticated loopback mail server')


def configured(settings, channel):
    if channel == 'google':
        return bool(settings.google_client_id and settings.google_client_secret)
    if channel == 'email':
        return bool(settings.smtp_host and settings.smtp_from and
                    (not settings.smtp_user or settings.smtp_password))
    return bool(re.fullmatch(r'AC[0-9a-fA-F]{32}', settings.sms_sid)
                and settings.sms_token and settings.sms_from)


def send_email(settings, destination, subject, body, *, message_id=None):
    validate_local_smtp(settings)
    message = EmailMessage()
    message['From'] = settings.smtp_from
    message['To'] = destination
    message['Subject'] = subject
    if message_id:
        message['Message-ID'] = message_id
    message.set_content(body)
    context = ssl.create_default_context()
    if settings.smtp_implicit_tls:
        server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=8, context=context)
    else:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=8)
    with server:
        if not settings.smtp_implicit_tls and not settings.smtp_local_test:
            server.starttls(context=context)
        if settings.smtp_user:
            server.login(settings.smtp_user, settings.smtp_password.get_secret_value())
        server.send_message(message)


def deliver(settings, channel, destination, code):
    body = f'Код підтвердження ПДР: {code}. Діє 10 хвилин. Нікому його не повідомляйте.'
    try:
        if channel == 'email':
            send_email(settings, destination, 'Підтвердження акаунта ПДР', body)
        else:
            credentials = f'{settings.sms_sid}:{settings.sms_token.get_secret_value()}'
            auth = base64.b64encode(credentials.encode()).decode()
            url = f'https://api.twilio.com/2010-04-01/Accounts/{settings.sms_sid}/Messages.json'
            data = urlencode({'To': destination, 'From': settings.sms_from, 'Body': body}).encode()
            with urlopen(Request(url, data=data, headers={'Authorization': 'Basic '+auth}), timeout=8) as reply:
                if reply.status != 201:
                    raise ValueError('Message not accepted')
    except (OSError, ValueError, smtplib.SMTPException):
        raise HTTPException(503, 'Не вдалося доставити код. Спробуйте пізніше') from None


def redirect_uri(settings):
    origin = urlsplit(settings.public_origin)
    if (settings.public_origin.rstrip('/') not in settings.allowed_origins or origin.path not in ('','/')
        or origin.query or origin.fragment or origin.username or origin.password
        or not origin.hostname
        or (origin.scheme != 'https' and not (
            origin.scheme == 'http' and origin.hostname in ('localhost','127.0.0.1')))):
        raise HTTPException(503, 'Перевірте адресу застосунку для входу Google')
    return settings.public_origin.rstrip('/')+'/api/account/google/callback'


def exchange_google(settings, code, verifier, nonce):
    try:
        from google.auth.transport import requests as google_transport
        from google.oauth2 import id_token
        data = urlencode({'code': code, 'client_id': settings.google_client_id,
                          'client_secret': settings.google_client_secret.get_secret_value(),
                          'grant_type': 'authorization_code', 'redirect_uri': redirect_uri(settings),
                          'code_verifier': verifier}).encode()
        with urlopen(Request('https://oauth2.googleapis.com/token', data=data), timeout=8) as reply:
            tokens = json.load(reply)

        transport = google_transport.Request()
        def timed_transport(*args, **kwargs):
            kwargs['timeout'] = 8
            return transport(*args, **kwargs)

        claims = id_token.verify_oauth2_token(tokens['id_token'], timed_transport, settings.google_client_id)
        if claims.get('nonce') != nonce or not isinstance(claims.get('sub'),str) or not claims['sub']:
            raise ValueError('Invalid Google claims')
        return claims
    except Exception as exc:
        # Provider payloads may contain credentials. Never expose them.
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(401, 'Google не підтвердив вхід') from None
