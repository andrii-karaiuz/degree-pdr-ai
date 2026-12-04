"""Bounded cleanup and reliable delivery of third-device notices."""
from urllib.parse import urlsplit

from .account_providers import send_email


def send_pending_notice(pool, settings):
    with pool.connection() as conn, conn.transaction():
        notice = conn.execute('''WITH pending AS (
            SELECT id FROM account_admin_event
            WHERE notified_at IS NULL AND delivery_attempts<8 AND retry_after<=now()
            ORDER BY retry_after,id LIMIT 1 FOR UPDATE SKIP LOCKED
        ) UPDATE account_admin_event e SET delivery_attempts=e.delivery_attempts+1,
            retry_after=now()+interval '5 minutes'
            FROM pending,account_device d WHERE e.id=pending.id AND e.device_id=d.id
            RETURNING e.id,e.delivery_attempts,d.id AS device_id,d.account_id,d.label''').fetchone()
    if not notice:
        return False
    subject = 'ПДР: підключено третій довірений пристрій'
    body = f"Акаунт {notice['account_id']}\nПристрій {notice['label']}\n{settings.public_origin.rstrip('/')}/#parameters"
    message_id = f"<third-device-{notice['device_id']}@{urlsplit(settings.public_origin).hostname}>"
    try:
        send_email(settings, settings.admin_alert_email, subject, body, message_id=message_id)
    except (OSError, ValueError):
        # Retrying with a stable Message-ID handles transport failures without
        # producing a new event or delaying login on an unavailable SMTP server.
        delay = min(3600, 60 * 2**notice['delivery_attempts'])
        with pool.connection() as conn:
            conn.execute('''UPDATE account_admin_event SET retry_after=now()+%s*interval '1 second'
                WHERE id=%s AND delivery_attempts=%s AND notified_at IS NULL''',
                (delay,notice['id'],notice['delivery_attempts']))
    else:
        with pool.connection() as conn:
            conn.execute('UPDATE account_admin_event SET notified_at=now() WHERE id=%s AND notified_at IS NULL',
                         (notice['id'],))
    return True


def remove_stale_challenges(pool):
    with pool.connection() as conn, conn.transaction():
        conn.execute('''DELETE FROM account_challenge WHERE id IN (
            SELECT id FROM account_challenge WHERE expires_at<now()-interval '1 hour'
            ORDER BY expires_at LIMIT 1000 FOR UPDATE SKIP LOCKED)''')
        conn.execute('''DELETE FROM account_rate_window WHERE (bucket,starts_at) IN (
            SELECT bucket,starts_at FROM account_rate_window WHERE starts_at<extract(epoch FROM now())-172800
            ORDER BY starts_at LIMIT 1000 FOR UPDATE SKIP LOCKED)''')
        conn.execute('''DELETE FROM optional_answer_timing WHERE (account_id,attempt_id) IN (
            SELECT account_id,attempt_id FROM optional_answer_timing WHERE expires_at<=now()
            ORDER BY expires_at LIMIT 1000 FOR UPDATE SKIP LOCKED)''')
        conn.execute('''DELETE FROM learning_interaction WHERE (account_id,event_id) IN (
            SELECT account_id,event_id FROM learning_interaction WHERE expires_at<=now()
            ORDER BY expires_at LIMIT 5000 FOR UPDATE SKIP LOCKED)''')
        conn.execute('''UPDATE review_plan SET decision=decision-'behavior' WHERE id IN (
            SELECT id FROM review_plan WHERE decision ? 'behavior'
            AND (decision#>>'{behavior,expires_at}')::timestamptz<=now()
            LIMIT 1000 FOR UPDATE SKIP LOCKED)''')
