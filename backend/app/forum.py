"""Authenticated school Q&A and the separate moderation queue."""
import re
import unicodedata
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Depends, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from .account_routes import audit, rate_limit
from .account_users import LETTERS
from .accounts import digest, lock_member

Text = Annotated[str, StringConstraints(strip_whitespace=True)]
Status = Literal['draft', 'new', 'waiting', 'answered', 'published', 'hidden', 'rejected']
SUMMARY = 'id,kind,title,status,pinned,updated_at'
DETAIL = SUMMARY + ',question,answer,sources,video_url'
ADMIN_FIELDS = DETAIL + ',author_id,updated_by,created_at,rejection_reason,sort_order,revision'
CONTACT = re.compile(r'@|(?<!\d)\d(?:[ ().+-]*\d){8,}|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', re.I)
SPAM = re.compile(r'https?://|www\.|t\.me/|<[^>]+>', re.I)
ABUSE = re.compile(r'\b(?:сука|бля(?:ть|дь)?|хуй|пизд\w*|fuck\w*|shit)\b', re.I)


def normalized(text, *, multiline):
    text = unicodedata.normalize('NFC', text.replace('\r\n', '\n').replace('\r', '\n')).strip()
    if any(unicodedata.category(char).startswith('C') and char not in '\n\t' for char in text):
        raise ValueError('Текст містить неприпустимі символи')
    return text if multiline else ' '.join(text.split())


def validate_public_text(*parts, user_submission=False):
    text = ' '.join(parts)
    if CONTACT.search(text):
        raise HTTPException(422, 'Видаліть з тексту контактні дані та інші особисті ідентифікатори')
    if ABUSE.search(text) or user_submission and SPAM.search(text):
        raise HTTPException(422, 'Видаліть образи, рекламу та сторонні посилання')


def https_link(value):
    try:
        url = urlsplit(value)
        if (url.scheme == 'https' and url.hostname and not url.username and not url.password
                and not any(char.isspace() or char == '\\' for char in value)):
            return value
    except ValueError:
        pass
    raise ValueError('Вкажіть коректне посилання HTTPS')


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Question(Input):
    title: Text = Field(min_length=5, max_length=140)
    question: Text = Field(min_length=12, max_length=3000)
    consent: bool = Field(strict=True)

    @field_validator('title', 'question', mode='before')
    @classmethod
    def clean(cls, value, info):
        return normalized(value, multiline=info.field_name == 'question') if isinstance(value, str) else value


class Source(Input):
    label: Text = Field(min_length=2, max_length=120)
    url: Text = Field(max_length=600)

    @field_validator('url')
    @classmethod
    def url_is_safe(cls, value):
        return https_link(value)


class Faq(Input):
    title: Text = Field(min_length=5, max_length=140)
    answer: Text = Field(min_length=3, max_length=12000)
    sources: list[Source] = Field(default_factory=list, max_length=8)
    video_url: Text | None = Field(default=None, max_length=600)
    pinned: bool = False
    sort_order: int = Field(default=100, ge=0, le=100000)
    status: Literal['draft', 'published']

    @field_validator('video_url')
    @classmethod
    def video_is_safe(cls, value):
        return https_link(value) if value else None

    @field_validator('title', 'answer', mode='before')
    @classmethod
    def clean(cls, value, info):
        return normalized(value, multiline=info.field_name == 'answer') if isinstance(value, str) else value


class FaqEdit(Faq):
    revision: int = Field(ge=1)


class Review(Input):
    revision: int = Field(ge=1)
    status: Literal['waiting', 'answered', 'published', 'hidden', 'rejected']
    answer: Text = Field(default='', max_length=12000)
    rejection_reason: Text = Field(default='', max_length=500)
    pinned: bool = False
    privacy_reviewed: bool = Field(default=False, strict=True)

    @field_validator('answer', 'rejection_reason', mode='before')
    @classmethod
    def clean(cls, value):
        return normalized(value, multiline=True) if isinstance(value, str) else value


def private_response(response):
    response.headers['Cache-Control'] = 'no-store'


def page(rows, limit):
    return {'items': rows[:limit], 'has_more': len(rows) > limit}


def admin_topic(conn, identity, *, lock=False):
    suffix = ' FOR UPDATE' if lock else ''
    row = conn.execute(f'SELECT {ADMIN_FIELDS} FROM forum_topic WHERE id=%s' + suffix, (identity,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Запитання не знайдено')
    return row


def require_revision(row, revision, kind):
    if row['kind'] != kind:
        raise HTTPException(404, 'Запитання не знайдено')
    if row['revision'] != revision:
        raise HTTPException(409, 'Запис уже змінено. Оновіть його та повторіть дію.')


def save_faq(conn, body, actor, existing=None):
    values = (body.title, body.answer, Jsonb([source.model_dump() for source in body.sources]),
              body.video_url, body.pinned, body.sort_order, body.status, actor)
    if existing:
        row = conn.execute(f"""UPDATE forum_topic SET title=%s,answer=%s,sources=%s,video_url=%s,
            pinned=%s,sort_order=%s,status=%s,updated_by=%s,updated_at=now(),revision=revision+1
            WHERE id=%s RETURNING {ADMIN_FIELDS}""", (*values, existing['id'])).fetchone()
    else:
        row = conn.execute(f"""INSERT INTO forum_topic(kind,title,answer,sources,video_url,pinned,sort_order,status,updated_by)
            VALUES('faq',%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {ADMIN_FIELDS}""", values).fetchone()
    action = 'forum_faq_' + body.status if not existing or existing['status'] != body.status else 'forum_faq_edited'
    audit(conn, action, actor, object_id=row['id'])
    return row


def install_forum_routes(router, learning, member):
    @router.get('/forum')
    def list_topics(request: Request, response: Response, view: Literal['faq', 'published', 'mine'] = 'faq',
                    q: str = Query(default='', max_length=140), offset: int = Query(default=0, ge=0),
                    limit: int = Query(default=20, ge=1, le=50), store=Depends(learning)):
        actor = member(request, store)
        kind = 'faq' if view == 'faq' else 'question'
        visible = 'author_id=%s' if view == 'mine' else "status='published'"
        params = (kind, actor['id']) if view == 'mine' else (kind,)
        query = unicodedata.normalize('NFC', q).strip().casefold()
        with store.pool.connection() as conn:
            rows = conn.execute(f"""SELECT {SUMMARY} FROM forum_topic WHERE kind=%s AND {visible}
                AND (%s='' OR position(%s in translate(lower(concat_ws(' ',title,question,answer)),{LETTERS}))>0)
                ORDER BY pinned DESC,sort_order,created_at DESC,id LIMIT %s OFFSET %s""",
                (*params, query, query, limit+1, offset)).fetchall()
        private_response(response)
        return page(rows, limit)

    @router.get('/forum/{identity}')
    def topic(identity: UUID, request: Request, response: Response, store=Depends(learning)):
        actor = member(request, store)
        with store.pool.connection() as conn:
            row = conn.execute(f"""SELECT {SUMMARY},question,sources,video_url,
                CASE WHEN status IN ('new','waiting','rejected') THEN '' ELSE answer END AS answer,
                coalesce(author_id=%s,false) AS own,
                CASE WHEN author_id=%s AND status='rejected' THEN rejection_reason END AS rejection_reason
                FROM forum_topic WHERE id=%s AND (status='published' OR author_id=%s)""",
                (actor['id'], actor['id'], identity, actor['id'])).fetchone()
        if row is None:
            raise HTTPException(404, 'Запитання не знайдено')
        if not row['own']:
            row.pop('rejection_reason')
        private_response(response)
        return row

    @router.post('/forum', status_code=201)
    def ask(body: Question, request: Request, response: Response, store=Depends(learning)):
        actor = member(request, store, write=True)
        if not body.consent:
            raise HTTPException(422, 'Підтвердьте, що запитання може бути опубліковано після перевірки')
        rate_limit(store, request, 'forum-question', str(actor['id']), per_key=5, per_ip=35, seconds=3600)
        validate_public_text(body.title, body.question, user_submission=True)
        key = digest(' '.join(body.question.casefold().split()))
        with store.pool.connection() as conn, conn.transaction():
            lock_member(conn, request, actor)
            if conn.execute("""SELECT 1 FROM forum_topic WHERE author_id=%s AND question_fingerprint=%s
                AND created_at>now()-interval '1 day' LIMIT 1""", (actor['id'], key)).fetchone():
                raise HTTPException(409, 'Ви вже надіслали це запитання. Перевірте «Мої запитання».')
            row = conn.execute(f"""INSERT INTO forum_topic(kind,author_id,title,question,question_fingerprint,status)
                VALUES('question',%s,%s,%s,%s,'new') RETURNING {SUMMARY}""",
                (actor['id'], body.title, body.question, key)).fetchone()
        private_response(response)
        return row

    @router.get('/admin/forum')
    def queue(request: Request, response: Response, kind: Literal['faq', 'question'] = 'question',
              status: Status | Literal['all'] = 'all', offset: int = Query(default=0, ge=0),
              q: str = Query(default='', max_length=140), store=Depends(learning)):
        member(request, store, admin=True)
        query = unicodedata.normalize('NFC', q).strip().casefold()
        with store.pool.connection() as conn:
            rows = conn.execute(f"""SELECT {SUMMARY},created_at,author_id,updated_by FROM forum_topic
                WHERE kind=%s AND (%s='all' OR status=%s)
                AND (%s='' OR position(%s in translate(lower(concat_ws(' ',title,question,answer)),{LETTERS}))>0)
                ORDER BY CASE WHEN kind='faq' THEN sort_order END,created_at DESC,id LIMIT 26 OFFSET %s""",
                (kind, status, status, query, query, offset)).fetchall()
        private_response(response)
        return page(rows, 25)

    @router.get('/admin/forum/{identity}')
    def read_admin(identity: UUID, request: Request, response: Response, store=Depends(learning)):
        member(request, store, admin=True)
        with store.pool.connection() as conn:
            row = admin_topic(conn, identity)
        private_response(response)
        return row

    @router.post('/admin/forum/faq', status_code=201)
    def create_faq(body: Faq, request: Request, response: Response, store=Depends(learning)):
        actor = member(request, store, admin=True, write=True)
        with store.pool.connection() as conn, conn.transaction():
            lock_member(conn, request, actor, admin=True)
            row = save_faq(conn, body, actor['id'])
        private_response(response)
        return row

    @router.patch('/admin/forum/faq/{identity}')
    def edit_faq(identity: UUID, body: FaqEdit, request: Request, response: Response, store=Depends(learning)):
        actor = member(request, store, admin=True, write=True)
        with store.pool.connection() as conn, conn.transaction():
            lock_member(conn, request, actor, admin=True)
            existing = admin_topic(conn, identity, lock=True)
            require_revision(existing, body.revision, 'faq')
            row = save_faq(conn, body, actor['id'], existing)
        private_response(response)
        return row

    @router.patch('/admin/forum/questions/{identity}')
    def review(identity: UUID, body: Review, request: Request, response: Response, store=Depends(learning)):
        actor = member(request, store, admin=True, write=True)
        if body.status in ('answered', 'published') and len(body.answer) < 3:
            raise HTTPException(422, 'Додайте відповідь')
        if body.status == 'rejected' and len(body.rejection_reason) < 3:
            raise HTTPException(422, 'Вкажіть причину відхилення')
        with store.pool.connection() as conn, conn.transaction():
            lock_member(conn, request, actor, admin=True)
            existing = admin_topic(conn, identity, lock=True)
            require_revision(existing, body.revision, 'question')
            if body.status == 'published':
                if not body.privacy_reviewed:
                    raise HTTPException(422, 'Підтвердьте перевірку тексту на особисті дані')
                validate_public_text(existing['title'], existing['question'], body.answer)
            row = conn.execute(f"""UPDATE forum_topic SET answer=%s,status=%s,pinned=%s,rejection_reason=%s,
                updated_by=%s,updated_at=now(),revision=revision+1 WHERE id=%s RETURNING {ADMIN_FIELDS}""",
                (body.answer, body.status, body.pinned, body.rejection_reason if body.status == 'rejected' else '',
                 actor['id'], identity)).fetchone()
            audit(conn, 'forum_question_'+body.status, actor['id'], existing['author_id'], identity)
        private_response(response)
        return row
