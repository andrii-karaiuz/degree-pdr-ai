"""Versioned, source-bound thematic material for the existing review queue."""
import json
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .accounts import lock_member
from .explanations import question_snapshots


SOURCE_FILE = Path(__file__).with_name('review_thematic_drafts.json')
CURRENT = """SELECT m.id,m.slug,m.domain,r.revision,r.status,r.content,r.created_at
    FROM review_thematic_material m JOIN LATERAL (
        SELECT * FROM review_thematic_revision WHERE material_id=m.id ORDER BY revision DESC LIMIT 1
    ) r ON true"""


def seed_thematic_materials(conn):
    for item in json.loads(SOURCE_FILE.read_text(encoding='utf-8')):
        identity = conn.execute('''INSERT INTO review_thematic_material(slug,domain) VALUES(%s,%s)
            ON CONFLICT(slug) DO NOTHING RETURNING id''', (item['slug'], item['domain'])).fetchone()
        if identity:
            conn.execute('''INSERT INTO review_thematic_revision(material_id,revision,status,content,reason)
                VALUES(%s,1,'draft',%s,%s)''', (identity['id'], Jsonb(item['content']),
                'Підготовлено за джерелами. Очікує редакційної перевірки.'))


def matching_questions(content, snapshots):
    return {
        entry['id'] for entry in content['questions']
        if snapshots.get(entry['id'], {}).get('sha256') == entry['sha256']
    }


def approved_materials(conn):
    rows = conn.execute(CURRENT + " WHERE r.status='approved' ORDER BY m.id").fetchall()
    snapshots = question_snapshots(conn, {link['id'] for row in rows for link in row['content']['questions']})
    materials, assignments = {}, {}
    for row in rows:
        # A disjoint namespace in the shared planner. No value here is a PDR
        # reference or is written to review_plan.block_id.
        key = -row['id']
        content = row['content']
        valid = matching_questions(content, snapshots)
        materials[key] = {'title': content['title'], 'objective': content['objective'],
                          'sections': content['sections'], 'sources': content['sources'],
                          'revision': row['revision'],
                          'concepts': {str(link['id']): link['concept'] for link in content['questions'] if link['id'] in valid}}
        for identity in sorted(valid):
            assignments.setdefault(identity, key)
    return materials, assignments


def public_material(material, question_ids, detailed=False):
    concepts = {material['concepts'].get(str(identity)) for identity in question_ids}
    return {
        'title': material['title'], 'objective': material['objective'],
        'sections': [
            {'heading': section['heading'], 'text': section['text'],
             **({'detail': section['detail']} if detailed and section['key'] in concepts else {})}
            for section in material['sections']
        ],
        'sources': [{key: source[key] for key in ('title', 'url')} for source in material['sources']],
    }


def editor_data(conn):
    rows = conn.execute(CURRENT + ' ORDER BY m.id').fetchall()
    snapshots = question_snapshots(conn, {link['id'] for row in rows for link in row['content']['questions']})
    history = {}
    for entry in conn.execute('''SELECT r.material_id,r.revision,r.status,r.reason,r.created_at,
        nullif(concat_ws(' ',a.first_name,a.last_name),'') AS editor
        FROM review_thematic_revision r LEFT JOIN learner_account a ON a.id=r.actor_id
        ORDER BY r.material_id,r.revision DESC'''):
        history.setdefault(entry['material_id'], []).append(entry)
    for row in rows:
        row['history'] = history.get(row['id'], [])
        row['current_question_ids'] = sorted(matching_questions(row['content'], snapshots))
    return rows


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=180)]
StudyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=750)]


class MaterialSection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: str
    heading: ShortText
    text: StudyText
    detail: StudyText


class EditorialChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=1)
    action: Literal['save_draft', 'approve', 'return_to_draft']
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=12, max_length=1500)]
    title: ShortText
    objective: ShortText
    sections: list[MaterialSection] = Field(min_length=1, max_length=8)
    content_checked: bool = False


def record_decision(conn, slug, body, actor):
    item = conn.execute('SELECT id FROM review_thematic_material WHERE slug=%s FOR UPDATE', (slug,)).fetchone()
    if not item:
        raise HTTPException(404, 'Тематичний матеріал не знайдено')
    row = conn.execute(CURRENT + ' WHERE m.id=%s', (item['id'],)).fetchone()
    if body.revision != row['revision']:
        raise HTTPException(409, 'Матеріал змінився. Оновіть редактор перед збереженням.')
    content = row['content']
    if [section.key for section in body.sections] != [section['key'] for section in content['sections']]:
        raise HTTPException(422, 'Збережіть наявні поняття та їх порядок')
    updated = {**content, 'title': body.title, 'objective': body.objective,
               'sections': [section.model_dump() for section in body.sections]}
    if body.action == 'approve':
        if not body.content_checked or row['status'] != 'draft' or updated != content:
            raise HTTPException(422, 'Збережіть чернетку та підтвердьте її змістову перевірку')
        ids = {entry['id'] for entry in content['questions']}
        if matching_questions(content, question_snapshots(conn, ids)) != ids:
            raise HTTPException(409, 'Є запитання, що змінилися. Потрібно заново звірити відповідності.')
    elif body.action == 'return_to_draft' and (row['status'] != 'approved' or updated != content):
        raise HTTPException(422, 'Повернути на перевірку можна поточну затверджену версію')
    status = 'approved' if body.action == 'approve' else 'draft'
    revision = row['revision'] + 1
    conn.execute('''INSERT INTO review_thematic_revision(material_id,revision,status,content,actor_id,reason)
        VALUES(%s,%s,%s,%s,%s,%s)''',
        (item['id'], revision, status, Jsonb(updated), actor, body.reason))
    conn.execute('''INSERT INTO account_audit(actor_id,action,reason,details)
        VALUES(%s,'review_thematic_changed',%s,%s)''', (actor, body.reason,
        Jsonb({'slug': slug, 'revision': revision, 'status': status, 'decision': body.action})))
    return {'revision': revision, 'status': status}


def install_thematic_routes(router, learning, member, check_exam):
    @router.get('/review/mapping/thematic')
    def thematic_editor(request: Request, response: Response, store=Depends(learning)):
        actor = member(request, store, admin=True)
        with store.pool.connection() as conn, conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            check_exam(conn, actor['id'])
            materials = editor_data(conn)
        response.headers['Cache-Control'] = 'no-store'
        return {'materials': materials}

    @router.put('/review/mapping/thematic/{slug}')
    def thematic_decision(slug: str, body: EditorialChange, request: Request, store=Depends(learning)):
        actor = member(request, store, write=True, admin=True, recent=True)
        with store.pool.connection() as conn, conn.transaction():
            lock_member(conn, request, actor, admin=True, recent=True)
            check_exam(conn, actor['id'])
            return record_decision(conn, slug, body, actor['id'])
