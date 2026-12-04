"""Build account notifications from committed events and local calendar days."""
from datetime import date, datetime, timedelta, timezone


DEFAULT_ZONE = 'Europe/Kyiv'
DISMISSIBLE = ('learning', 'achievement', 'news', 'materials', 'update', 'promotion')
MILESTONES = {3, 7, 14, 30}
SETTINGS_FIELDS = 'reminders,reminder_time,timezone,forum_replies,achievements,news'
DEFAULTS = {'reminders': True, 'reminder_time': '19:00',
            'timezone': DEFAULT_ZONE, 'forum_replies': True, 'achievements': True, 'news': False}

SYSTEM = {
    'code_redeemed': ('account', 'Доступ PRO активовано', 'Усі можливості PRO вже доступні в кабінеті.', '#parameters'),
    'liqpay_paid': ('account', 'Доступ PRO активовано', 'Оплату підтверджено. Можливості PRO вже доступні.', '#parameters'),
    'access_revoke': ('account', 'Доступ PRO відкликано', 'Перегляньте поточний статус доступу в кабінеті.', '#parameters'),
    'password_changed': ('security', 'Пароль змінено', 'Ваш акаунт тепер використовує новий пароль.', '#parameters/profile'),
    'identity_linked_phone': ('security', 'Номер телефону підтверджено', 'Підтверджений номер можна використовувати для входу.', '#parameters/profile'),
    'account_block': ('security', 'Акаунт було тимчасово заблоковано', 'Адміністрація тимчасово обмежила доступ до вашого акаунта.', '#parameters'),
    'trusted_device': ('security', 'Підключено довірений пристрій', 'До вашого акаунта додано новий довірений пристрій.', '#parameters/profile'),
    'fourth_device_denied': ('security', 'Вхід із нового пристрою зупинено', 'Усі три довірені слоти вже зайнято.', '#parameters/profile'),
}
ADMIN = {
    'forum_new': ('Нове запитання форуму', 'Користувач надіслав запитання. Відкрийте його в модерації.', 'forum'),
    'name_review': ('Публічне ім’я потребує перевірки', 'Перегляньте ім’я або псевдонім користувача.', 'names'),
    'third_device': ('Підключено третій довірений пристрій', 'Користувач зайняв усі три довірені слоти.', 'devices'),
    'fourth_device_denied': ('Спроба входу з четвертого пристрою', 'Вхід зупинено через вичерпання довірених слотів.', 'devices'),
    'password_rejected': ('Повторні невдалі спроби входу', 'За короткий час для цього акаунта відхилено кілька спроб входу.', 'users'),
    'password_rate': ('Забагато спроб входу', 'Сервер обмежив потік запитів на вхід. Перегляньте журнал.', 'journal'),
    'activation_rejected': ('Повторні помилки активації коду', 'Користувач кілька разів не зміг активувати код PRO.', 'users'),
}
ACHIEVEMENTS = {
    'hundred': ('Перші 100 унікальних запитань!', 'Ви відповіли на 100 різних запитань. Гарна робота!', '#tests/topics'),
    'perfect': ('Перша тема без помилок!', 'Ви повністю пройшли тему й правильно відповіли на всі її запитання.', '#tests/topics'),
    'exam': ('Тренувальний іспит складено!', 'Ви успішно завершили тренувальний іспит.', '#exam'),
}


def preferences(conn, owner):
    row = conn.execute(f'SELECT {SETTINGS_FIELDS} FROM account_notification_settings WHERE account_id=%s', (owner,)).fetchone()
    return {**row, 'reminder_time': row['reminder_time'].strftime('%H:%M')} if row else DEFAULTS.copy()


def streak(conn, owner, day):
    return conn.execute('''WITH days AS (
        SELECT local_day,row_number() OVER(ORDER BY local_day DESC)::integer AS place
        FROM account_learning_day WHERE account_id=%s AND local_day<=%s AND qualified_at IS NOT NULL
    ) SELECT count(*) AS n FROM days
    WHERE local_day=%s - (place-1)''', (owner,day,day)).fetchone()['n']


def local_day(conn, zone, at):
    return conn.execute('SELECT (%s::timestamptz AT TIME ZONE %s)::date AS day', (at,zone)).fetchone()['day']


def add_notice(conn, owner, key, category, title, body, href):
    conn.execute('''INSERT INTO account_notification(account_id,event_key,category,title,body,href)
        SELECT id,%s,%s,%s,%s,%s FROM learner_account WHERE id=%s AND deleted_at IS NULL ON CONFLICT DO NOTHING''',
        (key,category,title,body,href,owner))


def deliver_admin(conn, source):
    owner, kind, subject = source['account_id'],source['kind'],source['subject']
    title, text, section = ADMIN[kind]
    destination = f'#admin/{section}'
    if section!='journal':
        destination += '/' + str(subject if kind=='forum_new' else owner)
    conn.execute('''INSERT INTO account_notification(account_id,event_key,category,title,body,href)
        SELECT id,%s,'admin',%s,%s,%s FROM learner_account WHERE role='admin' AND deleted_at IS NULL
        AND (blocked_until IS NULL OR blocked_until<=now()) ON CONFLICT DO NOTHING''',
        (f'admin:{source["id"]}',title,text,destination))


def deliver_event(conn, source):
    owner, kind, subject = source['account_id'],source['kind'],source['subject']
    key = f'{kind}:{subject}'
    if kind in ADMIN:
        deliver_admin(conn,source)
    if kind in SYSTEM:
        category,title,body,href = SYSTEM[kind]
        if kind=='trusted_device':
            device = conn.execute('SELECT browser,platform FROM account_device WHERE id=%s AND account_id=%s',
                                  (subject.split(':',1)[0],owner)).fetchone()
            description = ' · '.join(value for value in device.values() if value) if device else ''
            if description:
                body = f'До вашого акаунта додано пристрій {description}.'
        add_notice(conn,owner,key,category,title,body,href)
    if kind not in ('forum_reply','forum_rejected','streak_day',*ACHIEVEMENTS):
        return
    config = preferences(conn,owner)
    if kind in ('forum_reply','forum_rejected'):
        if not config['forum_replies']:
            return
        if kind=='forum_reply':
            add_notice(conn,owner,key,'forum','На ваше запитання у форумі відповіли',
                'Адміністрація автошколи надала відповідь. Перегляньте її у форумі.',f'#parameters/forum/{subject}')
        else:
            data = source['payload']
            add_notice(conn,owner,key,'forum','Ваше запитання у форумі відхилено',
                f'Причина: {data["reason"]}',f'#parameters/forum/{data["topic"]}')
    elif config['achievements']:
        if kind=='streak_day':
            day = date.fromisoformat(subject)
            days = streak(conn,owner,day)
            if days in MILESTONES:
                add_notice(conn,owner,f'learning-streak:{days}','achievement',f'{days} {"дні" if days==3 else "днів"} поспіль!',
                    'Ви навчалися щодня. Так тримати!', '#parameters')
        else:
            add_notice(conn,owner,key,'achievement',*ACHIEVEMENTS[kind])


def deliver_pending(pool, limit=100):
    with pool.connection() as conn, conn.transaction():
        # Keep notifications in event order even when multiple backend workers are active.
        if not conn.execute("SELECT pg_try_advisory_xact_lock(hashtext('pdr-notice-events')) AS locked").fetchone()['locked']:
            return
        events = conn.execute('''SELECT id,kind,account_id,subject,payload FROM account_notice_event
            WHERE processed_at IS NULL ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED''',(limit,)).fetchall()
        for event in events:
            deliver_event(conn,event)
        if events:
            conn.execute('UPDATE account_notice_event SET processed_at=now() WHERE id=ANY(%s)',
                         ([event['id'] for event in events],))


def schedule_reminders(pool, at=None):
    at = at or datetime.now(timezone.utc)
    with pool.connection() as conn, conn.transaction():
        if not conn.execute("SELECT pg_try_advisory_xact_lock(hashtext('pdr-learning-reminders')) AS locked").fetchone()['locked']:
            return
        # PostgreSQL applies the zone to the instant, including historical and future DST offsets.
        rows = conn.execute('''WITH local AS (
            SELECT a.id,(%s::timestamptz AT TIME ZONE coalesce(p.timezone,'Europe/Kyiv')) AS moment,
                coalesce(p.reminder_time,time '19:00') AS reminder_time
            FROM learner_account a LEFT JOIN account_notification_settings p ON p.account_id=a.id
            WHERE a.role='learner' AND a.deleted_at IS NULL AND NOT a.is_test
              AND coalesce(p.reminders,true) AND (a.blocked_until IS NULL OR a.blocked_until<=%s)
        ) SELECT l.id,l.moment::date AS day
          FROM local l LEFT JOIN account_learning_day d ON d.account_id=l.id AND d.local_day=l.moment::date
          WHERE l.moment::time >= l.reminder_time AND l.moment::time < time '22:00'
            AND d.qualified_at IS NULL AND NOT EXISTS(
                SELECT 1 FROM account_notification n
                WHERE n.account_id=l.id AND n.event_key='reminder:' || l.moment::date::text)
          ORDER BY l.id LIMIT 250''',(at,at)).fetchall()
        for row in rows:
            title = ('Твоя серія триває! 🔥' if streak(conn,row['id'],row['day']-timedelta(days=1))
                     else 'Продовжимо навчання сьогодні?')
            add_notice(conn,row['id'],f'reminder:{row["day"]}','learning',title,
                'Відповідайте на 10 запитань або приділіть кілька хвилин теорії.', '#tests/topics')
