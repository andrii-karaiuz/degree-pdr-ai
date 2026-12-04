"""Private quality reports tied to server-verified learning material."""
from typing import Annotated, Literal
from uuid import UUID
import re

from fastapi import Depends, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .accounts import lock_member
from .notification_delivery import add_notice

Kind = Literal['question','theory','video','application']
Status = Literal['new','in_progress','resolved','rejected']
CATEGORIES = {
    'question': {'answer','explanation','wording','image','other_question'},
    'theory': {'rule_text','illustration','layout','broken_link','other_theory'},
    'video': {'timecode','wrong_fragment','playback','other_video'},
    'application': {'control','display','progress','other_technical'},
}
ALL_CATEGORIES = set.union(*CATEGORIES.values())
MAX_ID = 9223372036854775807


def plain_text(value):
    value=value.strip()
    if any(ord(ch)<32 and ch not in '\n\r\t' or ord(ch)==127 for ch in value):
        raise ValueError('Видаліть службові символи')
    if re.search(r'(?i)\bbearer\s+\S+|\b(?:password|access_token|refresh_token|pdr_session|csrf_token)\s*[=:]',value):
        raise ValueError('Видаліть паролі й дані сеансу з тексту')
    return value


class QuestionContext(BaseModel):
    model_config=ConfigDict(extra='forbid')
    kind: Literal['question']
    run_id: UUID
    question_id: int = Field(gt=0,le=MAX_ID,strict=True)


class TheoryContext(BaseModel):
    model_config=ConfigDict(extra='forbid')
    kind: Literal['theory']
    block_id: int = Field(gt=0,le=MAX_ID,strict=True)


class VideoContext(BaseModel):
    model_config=ConfigDict(extra='forbid')
    kind: Literal['video']
    video_id: int = Field(gt=0,le=MAX_ID,strict=True)
    start: int = Field(default=0,ge=0,le=86400,strict=True)


class ApplicationContext(BaseModel):
    model_config=ConfigDict(extra='forbid')
    kind: Literal['application']
    page: Literal['tests','theory','exam','cabinet','notifications']


class ReportWrite(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id: UUID
    category: str = Field(max_length=30)
    description: str = Field(min_length=10,max_length=2000)
    context: Annotated[QuestionContext|TheoryContext|VideoContext|ApplicationContext,Field(discriminator='kind')]

    @field_validator('description',mode='before')
    @classmethod
    def clean(cls,value):
        return plain_text(value) if isinstance(value,str) else value


class ReportUpdate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision: int = Field(gt=0,le=2147483647,strict=True)
    status: Literal['in_progress','resolved','rejected'] | None = None
    text: str = Field(default='',max_length=2000)

    @field_validator('text',mode='before')
    @classmethod
    def clean(cls,value):
        return plain_text(value) if isinstance(value,str) else value


def context_for(conn, owner, source):
    if isinstance(source,QuestionContext):
        row=conn.execute('''SELECT q.id AS question_id,q.source_key,r.id AS run_id,r.mode,r.run_type
            FROM learning_run r JOIN learning_run_question i ON i.run_id=r.id
            JOIN practice_question q ON q.id=i.question_id WHERE r.id=%s AND r.profile_id=%s AND i.question_id=%s''',
            (source.run_id,owner,source.question_id)).fetchone()
        if row:
            return {**row,'run_id':str(row['run_id']),'label':f'Запитання № {row["source_key"]}',
                    'href':f'#question/{row["source_key"]}'}
    elif isinstance(source,TheoryContext):
        row=conn.execute('''SELECT b.id AS block_id,b.locator,b.number AS point,s.number AS section_number,s.title
            FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id
            JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current WHERE b.id=%s''',(source.block_id,)).fetchone()
        if row:
            label=f'Розділ {row["section_number"]}'
            if row['point']:
                label+=f' · {row["point"]}'
            return {**row,'label':label,'href':f'#theory/section/{row["section_number"]}/{row["locator"]}'}
    elif isinstance(source,VideoContext):
        row=conn.execute('SELECT id AS video_id,youtube_id,title,duration_seconds FROM video_lecture WHERE id=%s',
                         (source.video_id,)).fetchone()
        if row and (row['duration_seconds'] is None or source.start<row['duration_seconds']):
            return {**row,'start':source.start,'label':row['title'],
                    'href':f'#theory/video/{source.video_id}/{source.start}'}
    else:
        labels={'tests':'Тести','theory':'Теорія','exam':'Іспит','cabinet':'Кабінет','notifications':'Сповіщення'}
        return {'page':source.page,'label':labels[source.page]}
    raise HTTPException(404,'Матеріал не знайдено або він недоступний у цьому сеансі')


REPORT_FIELDS = '''r.id,r.number,r.account_id,r.kind,r.category,r.status,r.context,r.revision,r.created_at,
    a.first_name,a.last_name,a.middle_name,
    (SELECT subject FROM account_identity WHERE account_id=r.account_id AND provider='email') AS email'''
TRANSITIONS = {'new':{'in_progress','resolved','rejected'},'in_progress':{'resolved','rejected'}}


def report_detail(conn,identity):
    row=conn.execute(f'''SELECT {REPORT_FIELDS},r.description FROM problem_report r
        JOIN learner_account a ON a.id=r.account_id WHERE r.id=%s''',(identity,)).fetchone()
    if not row:
        raise HTTPException(404,'Звернення не знайдено')
    row['events']=conn.execute('''SELECT e.status,e.text,e.created_at,a.first_name,a.last_name
        FROM problem_report_event e JOIN learner_account a ON a.id=e.actor_id
        WHERE e.report_id=%s ORDER BY e.id''',(identity,)).fetchall()
    return row


def install_problem_routes(router,learning,member):
    @router.post('/problem-reports')
    def submit(body:ReportWrite,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        if body.category not in CATEGORIES[body.context.kind]:
            raise HTTPException(422,'Оберіть тип проблеми для цього матеріалу')
        owner=actor['id']
        with store.pool.connection() as conn,conn.transaction():
            current=lock_member(conn,request,actor)
            if body.context.kind=='video' and not (current['school_access'] or current['role']=='admin'):
                raise HTTPException(403,'Відеолекції доступні з PRO')
            existing=conn.execute('SELECT number FROM problem_report WHERE account_id=%s AND request_id=%s',
                                  (owner,body.request_id)).fetchone()
            if existing:
                return existing
            context=Jsonb(context_for(conn,owner,body.context))
            existing=conn.execute('''SELECT number FROM problem_report WHERE account_id=%s AND category=%s
                AND description=%s AND context=%s AND created_at>=now()-interval '10 minutes' LIMIT 1''',
                (owner,body.category,body.description,context)).fetchone()
            if existing:
                return existing
            counts=conn.execute('''SELECT count(*) AS daily,
                count(*) FILTER(WHERE created_at>=now()-interval '10 minutes') AS recent
                FROM problem_report WHERE account_id=%s AND created_at>=now()-interval '1 day' ''',(owner,)).fetchone()
            if counts['daily']>=12 or counts['recent']>=4:
                raise HTTPException(429,'Забагато звернень. Спробуйте трохи пізніше.')
            return conn.execute('''INSERT INTO problem_report(account_id,request_id,kind,category,description,context)
                VALUES(%s,%s,%s,%s,%s,%s) RETURNING number''',
                (owner,body.request_id,body.context.kind,body.category,body.description,context)).fetchone()

    @router.get('/admin/problem-reports')
    def list_reports(request:Request,response:Response,q:str=Query(default='',max_length=160),
                     category:str=Query(default='',max_length=30), status:Status|None=None,
                     offset:int=Query(default=0,ge=0,le=1000000),store=Depends(learning)):
        member(request,store,admin=True)
        response.headers['Cache-Control']='no-store'
        if category and category not in ALL_CATEGORIES:
            raise HTTPException(422,'Невідомий тип проблеми')
        query=q.strip().lower()
        with store.pool.connection() as conn:
            rows=conn.execute(f'''SELECT {REPORT_FIELDS} FROM problem_report r JOIN learner_account a ON a.id=r.account_id
                WHERE (%s='' OR r.category=%s) AND (%s::text IS NULL OR r.status=%s)
                AND (%s='' OR r.number::text=%s OR strpos(pdr_search_fold(concat_ws(' ',r.description,
                    r.context->>'label',a.first_name,a.last_name,(SELECT subject FROM account_identity
                    WHERE account_id=a.id AND provider='email'))),pdr_search_fold(%s))>0)
                ORDER BY (r.status='new') DESC,r.created_at DESC,r.number DESC LIMIT 31 OFFSET %s''',
                (category,category,status,status,query,query,query,offset)).fetchall()
        return {'items':rows[:30],'has_more':len(rows)>30}

    @router.get('/admin/problem-reports/{identity}')
    def read(identity:UUID,request:Request,response:Response,store=Depends(learning)):
        member(request,store,admin=True)
        response.headers['Cache-Control']='no-store'
        with store.pool.connection() as conn:
            return report_detail(conn,identity)

    @router.patch('/admin/problem-reports/{identity}')
    def update(identity:UUID,body:ReportUpdate,request:Request,response:Response,store=Depends(learning)):
        actor=member(request,store,write=True,admin=True)
        response.headers['Cache-Control']='no-store'
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,admin=True)
            row=conn.execute('SELECT * FROM problem_report WHERE id=%s FOR UPDATE',(identity,)).fetchone()
            if not row:
                raise HTTPException(404,'Звернення не знайдено')
            if row['revision']!=body.revision:
                raise HTTPException(409,'Звернення оновлено. Перезавантажте картку.')
            if body.status and body.status not in TRANSITIONS.get(row['status'],set()):
                raise HTTPException(409,'Цей перехід між статусами недоступний')
            if (body.status=='rejected' or body.status is None) and not body.text:
                raise HTTPException(422,'Вкажіть причину або текст примітки')
            conn.execute('UPDATE problem_report SET revision=revision+1,status=coalesce(%s,status) WHERE id=%s',
                         (body.status,identity))
            conn.execute('INSERT INTO problem_report_event(report_id,actor_id,status,text) VALUES(%s,%s,%s,%s)',
                         (identity,actor['id'],body.status,body.text))
            conn.execute('''INSERT INTO account_audit(actor_id,target_id,action,object_id,details)
                VALUES(%s,%s,%s,%s,%s)''',(actor['id'],row['account_id'],
                'problem_report_status' if body.status else 'problem_report_note',identity,
                Jsonb({'number':row['number'],'from':row['status'],'to':body.status})))
            if body.status in ('resolved','rejected'):
                outcome='Проблему виправлено.' if body.status=='resolved' else 'Звернення відхилено.'
                add_notice(conn,row['account_id'],f'problem-report:{identity}:{body.status}','account',
                           f'Звернення № {row["number"]} розглянуто',
                           f'{row["context"]["label"]}. {outcome}','#notifications')
            return report_detail(conn,identity)
