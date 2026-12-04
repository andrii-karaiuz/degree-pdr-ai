"""Editorially reviewed relationships between current, exact PDR definitions."""
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .accounts import lock_member
from .explanations import text_sha

LATEST = """SELECT DISTINCT ON (slug) slug,revision,status,content,reason,created_at
    FROM review_semantic_group_revision ORDER BY slug,revision DESC"""
RULES = """SELECT b.id,b.locator,b.body,s.number AS section
    FROM regulation_block b JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current
    JOIN regulation_section s ON s.id=b.section_id"""


def resolve_groups(conn, rows):
    locators={member['locator'] for row in rows for member in row['content']['members']}
    rules={(row['section'],row['locator']):row for row in conn.execute(
        RULES+' WHERE b.locator=ANY(%s)', (list(locators),))}
    result=[]
    for row in rows:
        content=row['content']
        members=[]
        for item in content['members']:
            rule=rules.get((item['section'],item['locator']))
            valid=bool(rule and text_sha(rule['body'])==item['sha256'])
            members.append({**item,'id':rule['id'] if rule else None,'current':valid,
                            'title':rule['body'].split(' - ',1)[0] if rule else item['locator']})
        result.append({**row,'members':members,'current':all(item['current'] for item in members)})
    return result


def semantic_families(conn):
    latest=conn.execute(f"SELECT * FROM ({LATEST}) groups WHERE status='reviewed'").fetchall()
    return [
        {key:row[key] for key in ('slug','revision')}
        | {key:row['content'][key] for key in ('title','subject','relation','rationale')}
        | {'rules':[member['id'] for member in row['members']]}
        for row in resolve_groups(conn,latest) if row['current']
    ]


class GroupDecision(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision: int = Field(ge=1)
    status: Literal['reviewed','withdrawn']
    reason: Annotated[str, StringConstraints(strip_whitespace=True,min_length=12,max_length=1500)]
    content_checked: bool = False


class GroupDraft(BaseModel):
    model_config=ConfigDict(extra='forbid')
    slug: Annotated[str,StringConstraints(pattern=r'^[a-z0-9][a-z0-9-]{2,79}$')]
    title: Annotated[str,StringConstraints(strip_whitespace=True,min_length=3,max_length=150)]
    relation: Literal['part_and_whole','contrast','participant_and_space','general_and_specific','related_situations']
    rationale: Annotated[str,StringConstraints(strip_whitespace=True,min_length=12,max_length=1500)]
    rule_ids: list[Annotated[int,Field(gt=0)]] = Field(min_length=2,max_length=12)


def insert_revision(conn, slug, revision, status, content, reason, actor):
    conn.execute('''INSERT INTO review_semantic_group_revision(slug,revision,status,content,reason,actor_id)
        VALUES(%s,%s,%s,%s,%s,%s)''',(slug,revision,status,Jsonb(content),reason,actor))
    conn.execute('''INSERT INTO account_audit(actor_id,action,reason,details)
        VALUES(%s,'review_semantic_group_changed',%s,%s)''',
        (actor,reason,Jsonb({'slug':slug,'revision':revision,'status':status})))


def lock_groups(conn):
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('review-semantic-groups',0))")


def install_semantic_routes(router, learning, member, check_exam):
    @router.get('/review/mapping/semantic-groups')
    def group_editor(request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store,admin=True)
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            check_exam(conn,actor['id'])
            rows=resolve_groups(conn,conn.execute(LATEST).fetchall())
            history={}
            for event in conn.execute('''SELECT slug,revision,status,reason,created_at,actor_id IS NOT NULL AS administrative
                FROM review_semantic_group_revision ORDER BY slug,revision DESC'''):
                history.setdefault(event['slug'],[]).append(event)
        response.headers['Cache-Control']='no-store'
        return {'groups':[{**row,'history':history[row['slug']]} for row in rows]}

    @router.post('/review/mapping/semantic-groups')
    def group_draft(body:GroupDraft,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True,admin=True,recent=True)
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,admin=True,recent=True)
            check_exam(conn,actor['id'])
            lock_groups(conn)
            if conn.execute('SELECT 1 FROM review_semantic_group_revision WHERE slug=%s',(body.slug,)).fetchone():
                raise HTTPException(409,'Група з таким ідентифікатором уже існує')
            rules={row['id']:row for row in conn.execute(RULES+' WHERE b.id=ANY(%s)',(body.rule_ids,))}
            if len(rules)!=len(body.rule_ids):
                raise HTTPException(422,'Вкажіть різні правила з чинної редакції ПДР')
            content={**body.model_dump(include={'title','relation','rationale'}),'subject':'pdr','members':[
                {'locator':rules[key]['locator'],'section':rules[key]['section'],'sha256':text_sha(rules[key]['body'])}
                for key in body.rule_ids]}
            insert_revision(conn,body.slug,1,'draft',content,body.rationale,actor['id'])
        return {'revision':1,'status':'draft'}

    @router.put('/review/mapping/semantic-groups/{slug}')
    def group_decision(slug:str,body:GroupDecision,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True,admin=True,recent=True)
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,admin=True,recent=True)
            check_exam(conn,actor['id'])
            lock_groups(conn)
            row=conn.execute(f'SELECT * FROM ({LATEST}) groups WHERE slug=%s',(slug,)).fetchone()
            if not row:
                raise HTTPException(404,'Групу понять не знайдено')
            if row['revision']!=body.revision or row['status']==body.status:
                raise HTTPException(409,'Оновіть редактор і перевірте поточний стан групи')
            if body.status=='reviewed':
                resolved=resolve_groups(conn,[row])[0]
                if not body.content_checked or not resolved['current']:
                    raise HTTPException(422,'Потрібна змістова перевірка чинних визначень')
                group_rules={entry['id'] for entry in resolved['members']}
                if any(group_rules.intersection(item['rules']) for item in semantic_families(conn)):
                    raise HTTPException(409,'Одне з правил уже належить до іншої чинної групи')
            revision=body.revision+1
            insert_revision(conn,slug,revision,body.status,row['content'],body.reason,actor['id'])
        return {'revision':revision,'status':body.status}
