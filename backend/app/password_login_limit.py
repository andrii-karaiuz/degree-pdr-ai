"""Persistent password throttling with one lock per account, shared across login aliases."""
from datetime import datetime, timedelta, timezone

from .accounts import digest


LOCK_DURATION = timedelta(minutes=20)
LOCK_MESSAGE = 'Забагато спроб входу. Спробуйте ще раз через 20 хвилин'
REJECTED_MESSAGE = 'Неправильний логін або пароль'
RESET_SQL = '''UPDATE learner_account SET login_failures=0,login_retry_at=NULL,login_relock=false
    WHERE id=%s AND (login_failures<>0 OR login_retry_at IS NOT NULL OR login_relock)'''


def login_now():
    return datetime.now(timezone.utc)


def lock_decoy(conn, subject_digest, *, create):
    bucket = int(subject_digest[:4], 16)
    if create:
        conn.execute('INSERT INTO account_password_decoy(bucket) VALUES(%s) ON CONFLICT DO NOTHING', (bucket,))
    state = conn.execute('''SELECT login_failures,login_retry_at,login_relock FROM account_password_decoy
        WHERE bucket=%s FOR UPDATE''', (bucket,)).fetchone()
    return bucket, state


def is_locked(state, now):
    return bool(state and state['login_retry_at'] and state['login_retry_at'] > now)


def record_failure(conn, state, now, *, account_id=None, bucket=None):
    retry_at = state['login_retry_at']
    failures = (0 if retry_at else state['login_failures']) + 1
    relock = state['login_relock']
    if is_locked(state, now) or failures >= (3 if relock else 5):
        failures, retry_at, relock = 0, now + LOCK_DURATION, True
    else:
        retry_at = None
    if account_id is not None:
        conn.execute('''UPDATE learner_account SET login_failures=%s,login_retry_at=%s,login_relock=%s
            WHERE id=%s''', (failures, retry_at, relock, account_id))
    else:
        conn.execute('''UPDATE account_password_decoy SET login_failures=%s,login_retry_at=%s,login_relock=%s
            WHERE bucket=%s''', (failures, retry_at, relock, bucket))
    return retry_at is not None


def decoy_digest(settings, login):
    key = settings.auth_secret.get_secret_value() if settings.auth_secret else ''
    return digest(f'password-login-decoy:{key}:{login}')
