"""Deterministic, field-level name moderation and publishing metadata."""
import json
import re
import unicodedata as ud
from dataclasses import dataclass
from pathlib import Path

from psycopg.types.json import Jsonb

from . import name_policy as policy

FIELDS = ('first_name', 'last_name', 'middle_name', 'nickname')
LABELS = dict(zip(FIELDS, ('Ім’я', 'Прізвище', 'По батькові', 'Псевдонім')))
REQUIRED = frozenset(FIELDS[:2])
CONFUSABLES = str.maketrans({
    'а':'a','е':'e','і':'i','ї':'i','о':'o','с':'c','р':'p','х':'x','у':'y',
    'к':'k','м':'m','т':'t','в':'b','н':'h','ѕ':'s','ј':'j','ӏ':'l',
    'α':'a','ε':'e','ι':'i','ο':'o','ρ':'p','χ':'x','υ':'u','κ':'k','τ':'t','μ':'m','β':'b',
})
LEET = str.maketrans({'0':'o','1':'i','3':'e','4':'a','5':'s','7':'t','8':'b','9':'g','@':'a','$':'s','!':'i'})
CYRILLIC_LEET = str.maketrans({'0':'о','1':'і','3':'з','4':'ч','6':'б','8':'в','@':'а','!':'і'})
WORD = re.compile(r'[^\W_]+', re.UNICODE)
PRIVATE = re.compile(r'[<>]|https?://|www\.|[^\s]+@[^\s]+\.[^\s]+', re.I)
UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', re.I)
REPEATS = re.compile(r'(.)\1+', re.DOTALL)
JOINERS = frozenset(('\u200c', '\u200d'))
DENIAL = 'Це значення містить неприйнятну лексику. Введіть інше.'
RESERVED = 'Не використовуйте ім’я адміністрації, підтримки чи автошколи.'
UNSAFE = 'Значення не може містити приватні контакти, ідентифікатори чи небезпечні символи.'
NICKNAME_POLICY = json.loads((Path(__file__).resolve().parents[2] / 'shared/nickname-policy.json').read_text(encoding='utf-8'))
NICKNAME_MAX_LENGTH = NICKNAME_POLICY['maxLength']
NICKNAME_MESSAGES = NICKNAME_POLICY['messages']
NICKNAME_FORMAT = NICKNAME_MESSAGES['format']
NICKNAME_CHAR = re.compile(NICKNAME_POLICY['invalidCharacter'])
NICKNAME_SPAM = re.compile(r'(.)\1{5,}|(..)\2{2,}|(...)\3{2,}')


@dataclass(frozen=True)
class Review:
    status: str = 'approved'
    message: str = ''
    reason: str = ''


def collapse_repeats(value):
    return REPEATS.sub(r'\1', value)


def nickname_words(key):
    return frozenset(collapse_repeats(word) for word in NICKNAME_POLICY[key])


NICKNAME_BLOCKED = nickname_words('blockedWords')
NICKNAME_BLOCKED_PARTS = nickname_words('blockedParts')
NICKNAME_RESERVED = nickname_words('reservedWords')
NICKNAME_REVIEW = nickname_words('reviewWords')
NICKNAME_REVIEW_PARTS = nickname_words('reviewParts')
NICKNAME_SPAM_WORDS = nickname_words('spamWords')


def review_nickname(value):
    if not value:
        return Review()
    if not NICKNAME_POLICY['minLength'] <= len(value) <= NICKNAME_MAX_LENGTH or NICKNAME_CHAR.search(value):
        return Review('rejected', NICKNAME_FORMAT, 'Неприпустима довжина або символи псевдоніма')
    folded = value.lower()
    reduced = collapse_repeats(folded)
    if reduced in NICKNAME_BLOCKED or any(part in reduced for part in NICKNAME_BLOCKED_PARTS):
        return Review('rejected', NICKNAME_MESSAGES['blocked'], 'Нецензурна лексика або груба образа')
    if reduced in NICKNAME_RESERVED:
        return Review('rejected', NICKNAME_MESSAGES['reserved'], 'Імітація адміністрації, підтримки або автошколи')
    if reduced in NICKNAME_SPAM_WORDS or NICKNAME_SPAM.fullmatch(folded):
        return Review('rejected', NICKNAME_MESSAGES['spam'], 'Очевидний спам або повторення')
    if any(reduced.startswith(word) for word in NICKNAME_RESERVED):
        return Review('pending', reason='Можлива імітація офіційного акаунта')
    if reduced in NICKNAME_REVIEW or any(part in reduced for part in NICKNAME_REVIEW_PARTS):
        return Review('pending', reason='Можлива неприйнятна лексика в псевдонімі')
    if re.fullmatch(r'[b-df-hj-np-tv-xz]{7,}', folded):
        return Review('pending', reason='Незвична послідовність літер, можливо випадкове введення')
    return Review()


class NameInputError(ValueError):
    def __init__(self, fields):
        super().__init__('Перевірте виділені поля')
        self.fields = fields


def normalize(value):
    return ' '.join(ud.normalize('NFC', value).split())


def analysis_text(value):
    return ''.join(c for c in ud.normalize('NFKC', value).casefold() if ud.category(c) != 'Cf')


def skeleton(value):
    return value.translate(CONFUSABLES)


def unsafe_public(value):
    folded = analysis_text(value)
    return (bool(PRIVATE.search(folded) or UUID.search(folded))
            or sum(c.isdecimal() for c in folded) >= 7
            or any(ud.category(c) in ('Cc', 'Cs', 'Co', 'Cn') or
                   (ud.category(c) == 'Cf' and c not in JOINERS) for c in value))


BAD = {skeleton(word): reason for words, reason in (
    (policy.PROFANITY, 'Нецензурна лексика або груба образа'),
    (policy.DEGRADING, 'Дискримінаційна або принизлива назва'),
    (policy.SEXUALIZED, 'Сексуалізована образлива або відверта назва'),
) for word in words}
OFFICIAL = {skeleton(word) for word in policy.OFFICIAL}
OFFICIAL_CONTEXT = {skeleton(word) for word in policy.OFFICIAL_CONTEXT}
SCHOOL = {skeleton(word) for word in policy.SCHOOL}
SPAM = {skeleton(word) for word in policy.SPAM}
AMBIGUOUS_NAMES = frozenset(policy.AMBIGUOUS_NAMES)
DEGRADING_PHRASES = tuple(tuple(WORD.findall(skeleton(phrase))) for phrase in policy.DEGRADING_PHRASES)
COLLAPSED = {REPEATS.sub(r'\1', word): reason for word, reason in BAD.items() if len(word) >= 3}
COLLAPSED_OFFICIAL = {REPEATS.sub(r'\1', word) for word in OFFICIAL if len(word) >= 4}


def mixed_script(word):
    categories = {ud.name(c, '').split(' ', 1)[0] for c in word if c.isalpha()}
    return len(categories.intersection(('LATIN', 'CYRILLIC', 'GREEK'))) > 1


def candidates(text):
    tokens = WORD.findall(skeleton(text))
    found = set(tokens)
    found.add(''.join(tokens))
    # Look for words assembled from separated individual letters without scanning substrings.
    for start in range(len(tokens)):
        if len(tokens[start]) != 1:
            continue
        end = start + 1
        while end < len(tokens) and len(tokens[end]) == 1:
            end += 1
        if end-start >= 3:
            found.add(''.join(tokens[start:end]))
    return found


def review_name(value, field):
    if field == 'nickname':
        return review_nickname(value)
    if not value:
        return Review()
    folded = analysis_text(value)
    if value.casefold() in AMBIGUOUS_NAMES:
        return Review('pending', reason='Значення може бути легітимним ім’ям або образою залежно від контексту')
    plain = candidates(folded)
    variants = plain | candidates(folded.translate(LEET))
    if any(ud.name(c, '').startswith('CYRILLIC ') for c in folded):
        variants |= candidates(folded.translate(CYRILLIC_LEET))
    variants |= {token.strip('0123456789') for token in plain}
    if PRIVATE.search(folded) or UUID.search(folded) or sum(c.isdecimal() for c in folded) >= 7:
        return Review('rejected', UNSAFE, 'Приватні дані, посилання або небезпечні символи')
    words = tuple(WORD.findall(skeleton(folded)))
    for phrase in DEGRADING_PHRASES:
        if ''.join(phrase) in variants or any(words[i:i+len(phrase)]==phrase for i in range(len(words)-len(phrase)+1)):
            return Review('rejected', DENIAL, 'Дискримінаційний або принизливий вислів')
    for token in sorted(variants):
        if token in BAD:
            return Review('rejected', DENIAL, BAD[token])
        if token in OFFICIAL:
            return Review('rejected', RESERVED, 'Імітація адміністрації, підтримки або автошколи')
        if REPEATS.search(token):
            collapsed = collapse_repeats(token)
            if collapsed in COLLAPSED:
                return Review('rejected', DENIAL, COLLAPSED[collapsed])
            if collapsed in COLLAPSED_OFFICIAL:
                return Review('rejected', RESERVED, 'Замаскована імітація офіційного акаунта')
    if variants & OFFICIAL_CONTEXT and variants & SCHOOL:
        return Review('rejected', RESERVED, 'Імітація представника автошколи')
    if unsafe_public(value):
        return Review('rejected', UNSAFE, 'Приватні дані, посилання або небезпечні символи')
    compact = ''.join(WORD.findall(skeleton(folded)))
    letters = ''.join(c for c in folded if c.isalpha())
    if not letters or variants & SPAM or (
            len(compact) >= 6 and (len(set(compact)) == 1 or re.fullmatch(r'(..)\1{2,}|(...)\2{2,}', compact))):
        return Review('rejected', 'Введіть ім’я або псевдонім замість випадкових символів.', 'Очевидний спам або повторення')
    if any(not (ud.category(c)[0] in ('L', 'M') or c in " .'-ʼ’–—" or c in JOINERS) for c in value):
        return Review('rejected', 'В імені використовуйте літери, пробіли, дефіс або апостроф.', 'Неприпустимі символи')
    if any(mixed_script(token) for token in WORD.findall(folded)):
        return Review('pending', reason='Змішування схожих символів різних абеток усередині слова')
    if any(c in JOINERS for c in value):
        return Review('pending', reason='Невидимі з’єднувальні символи')
    separated = any(c in '._-' or c.isdecimal() for c in value)
    isolated = sum(len(token) == 1 for token in WORD.findall(folded))
    if (separated or isolated >= 3) and any(
            word in compact for word in BAD if len(word) >= 4):
        return Review('pending', reason='Можлива заміна літер або вставлення роздільників')
    if any(re.fullmatch(r'[b-df-hj-np-tv-xz]{7,}|[бвгґджзйклмнпрстфхцчшщ]{8,}', token)
           for token in WORD.findall(folded)):
        return Review('pending', reason='Незвична послідовність літер, можливо випадкове введення')
    return Review()


def classify(value, source='nickname'):
    result = review_name(value if source == 'nickname' else normalize(value), source)
    return result.status, result.message or result.reason


def validate_values(values, current=None, required=()):
    cleaned, errors = {}, {}
    for field, supplied in values.items():
        value = supplied if field == 'nickname' or (current and supplied == current[field]) else normalize(supplied)
        if field in required and not value:
            errors[field] = 'Заповніть поле.'
        elif field == 'nickname' or not current or value != current[field]:
            review = review_name(value, field)
            if review.status == 'rejected':
                errors[field] = review.message
        cleaned[field] = value
    if errors:
        raise NameInputError(errors)
    return cleaned


def sync_names(conn, identity, *, backfill=False, review_existing=False, fields=FIELDS):
    row = conn.execute('''SELECT first_name,last_name,middle_name,nickname
        FROM learner_account WHERE id=%s AND deleted_at IS NULL''', (identity,)).fetchone()
    if not row:
        return
    existing = {name['source']:name for name in conn.execute(
        'SELECT * FROM account_public_name WHERE account_id=%s', (identity,))}
    legacy = existing.get('name')
    for field in fields:
        old, value = existing.get(field), row[field]
        unchanged = old and old['value'] == value
        if unchanged and not (backfill or review_existing):
            continue
        review = review_name(value if field == 'nickname' else normalize(value), field)
        status, reason = review.status, review.reason
        requires_change = field == 'nickname' and status == 'rejected'
        if requires_change and unchanged and old['status'] == 'rejected' and old['requires_change']:
            continue
        if unchanged and old['status'] != 'approved' and not requires_change:
            continue
        if unchanged and ((status == 'approved' and (not backfill or field == 'nickname'))
                          or (status == 'pending' and old['reviewed_by'] and (not backfill or field == 'nickname'))):
            continue
        if requires_change:
            reason = review.message
        elif (backfill or review_existing) and status == 'rejected':
            status = 'pending'
            reason = 'Раніше збережене значення: ' + reason
        elif backfill and field == 'first_name' and legacy and legacy['status'] != 'approved' and status == 'approved':
            status, reason = legacy['status'], legacy['reason']
        elif status == 'pending' and conn.execute('''SELECT 1 FROM account_name_exception
                WHERE account_id=%s AND source=%s AND value=%s''', (identity,field,value)).fetchone():
            status, reason = 'approved', ''
        conn.execute('''INSERT INTO account_public_name(account_id,source,value,status,reason,requires_change)
            VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(account_id,source) DO UPDATE
            SET value=excluded.value,status=excluded.status,reason=excluded.reason,requires_change=excluded.requires_change,
                reviewed_by=NULL,changed_at=CASE WHEN account_public_name.value=excluded.value
                    THEN account_public_name.changed_at ELSE now() END,updated_at=now()''',(identity,field,value,status,reason,requires_change))
        if status != 'approved' or (old and old['status'] != 'approved'):
            conn.execute('''INSERT INTO account_audit(target_id,action,reason,details)
                VALUES(%s,%s,%s,%s)''', (identity,'name_backfill' if backfill else 'name_submitted',reason,
                Jsonb({'source':field,'value':value,'status':status,
                       'previous_value':old['value'] if old else None,
                       'previous_status':old['status'] if old else None,
                       'previous_reason':old['reason'] if old else None})))
    if any(field != 'nickname' for field in fields):
        update_full_name(conn, identity)


def update_full_name(conn, identity):
    conn.execute('''INSERT INTO account_public_name(account_id,source,value,status,reason)
        SELECT a.id,'name',btrim(a.first_name||' '||a.last_name),coalesce(problem.status,'approved'),coalesce(problem.reason,'')
        FROM learner_account a LEFT JOIN LATERAL (
            SELECT status,reason FROM account_public_name
            WHERE account_id=a.id AND source IN ('first_name','last_name','middle_name')
                AND value<>'' AND status<>'approved'
            ORDER BY (status='rejected') DESC,source LIMIT 1
        ) problem ON true WHERE a.id=%s ON CONFLICT(account_id,source) DO UPDATE
        SET value=excluded.value,status=excluded.status,reason=excluded.reason,
            requires_change=false,reviewed_by=NULL,updated_at=now()
        WHERE (account_public_name.value,account_public_name.status,account_public_name.reason)
              IS DISTINCT FROM (excluded.value,excluded.status,excluded.reason)''', (identity,))


def backfill_names(conn):
    for row in conn.execute('SELECT id FROM learner_account WHERE deleted_at IS NULL ORDER BY id'):
        sync_names(conn,row['id'],backfill=True)


def backfill_nicknames(conn):
    for row in conn.execute("SELECT id FROM learner_account WHERE deleted_at IS NULL AND nickname<>'' ORDER BY id"):
        sync_names(conn, row['id'], backfill=True, fields=('nickname',))
