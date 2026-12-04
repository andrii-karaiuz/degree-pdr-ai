"""Signed previews and atomic operations on existing school access records."""
import json
import secrets
import time
from datetime import datetime,timezone,timedelta
from typing import Literal

from fastapi import Depends,HTTPException,Request
from pydantic import BaseModel,ConfigDict,Field

from .accounts import lock_member

PHRASES={'revoke':'ПІДТВЕРДЖУЮ ВІДКЛИКАННЯ','delete':'ПІДТВЕРДЖУЮ ВИДАЛЕННЯ','archive':'ПІДТВЕРДЖУЮ АРХІВАЦІЮ'}


class AccessPreview(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action:Literal['revoke','archive','delete']
    numbers:str=Field(min_length=1,max_length=2000)
    archived:bool=False
    status:Literal['all','free','pending','active','revoked']='all'
    selected_numbers:list[int]=Field(default_factory=list,max_length=1000)


class AccessExecute(AccessPreview):
    token:str=Field(pattern=r'^[0-9]{16}\.[0-9a-f]{64}$')
    phrase:str=Field(default='',max_length=80)


def has_purchase(conn,row):
    if row['full_name'].strip() or row['purchased_on']:
        return True
    return bool(conn.execute('''SELECT 1 FROM account_audit WHERE student_number=%s AND (
        nullif(details->>'full_name','') IS NOT NULL OR nullif(details->>'purchased_on','') IS NOT NULL OR
        nullif(details->'before'->>'full_name','') IS NOT NULL OR nullif(details->'before'->>'purchased_on','') IS NOT NULL OR
        nullif(details->'after'->>'full_name','') IS NOT NULL OR nullif(details->'after'->>'purchased_on','') IS NOT NULL)
        LIMIT 1''',(row['number'],)).fetchone())


def records(conn,body,actor,validate=True):
    from .school_record_search import number_filter
    criteria,args=number_filter(body.numbers,'s.number')
    if any(n<1 or n>9223372036854775807 for n in body.selected_numbers):
        raise HTTPException(422,'Некоректні номери вибраних записів')
    if body.selected_numbers:
        criteria=f'({criteria} OR s.number=ANY(%s::bigint[]))'
        args=(*args,body.selected_numbers)
    rows=conn.execute(f'''SELECT s.*,a.role,a.school_access,a.school_until,i.subject AS email,
        EXISTS(SELECT 1 FROM school_activation_code c WHERE (c.student_number=s.number OR c.original_student_number=s.number)
            AND c.redeemed_by IS NOT NULL) AS ever_redeemed
        FROM school_student s JOIN school_student_overview v ON v.number=s.number
        LEFT JOIN learner_account a ON a.id=s.account_id
        LEFT JOIN account_identity i ON i.account_id=s.account_id AND i.provider='email'
        WHERE {criteria} AND (%s::boolean IS NULL OR (s.archived_at IS NOT NULL)=%s)
        AND (%s='all' OR (CASE WHEN v.status IN ('revoked','expired') THEN 'revoked'
            WHEN v.status='pending' AND s.full_name='' THEN 'free' ELSE v.status END)=%s)
        ORDER BY s.number LIMIT 1001''',(*args,body.archived,body.archived,body.status,body.status)).fetchall()
    if len(rows)>1000:raise HTTPException(422,'Оберіть не більше 1000 наявних записів')
    for row in rows:
        reason=None
        if row['account_id']==actor['id'] or row['role']=='admin':
            reason='Адміністративний акаунт захищено від масових дій'
        elif body.action=='revoke' and (not row['account_id'] or not (row['activated_at'] or row['ever_redeemed']) or not row['school_access'] or
            (row['school_until'] and row['school_until']<=datetime.now(timezone.utc))):
            reason='Немає активованого чинного навчального доступу'
        elif body.action=='archive' and row['archived_at']:
            reason='Запис уже в архіві'
        elif body.action=='delete' and (row['account_id'] or row['activated_at'] or row['ever_redeemed'] or has_purchase(conn,row)):
            reason='Є акаунт, активація або історія покупки. Видалення заборонено'
        row['eligible']=reason is None;row['reason']=reason
        if validate and reason:
            raise HTTPException(409,f"Запис {row['number']:04d}: {reason}")
    if validate and not rows:raise HTTPException(409,'Немає записів для виконання операції. Оновіть перегляд')
    return rows


def signed(settings,actor,body,stamp,rows):
    from .account_routes import auth_proof
    return str(stamp)+'.'+auth_proof(settings,json.dumps([str(actor['id']),str(actor['device_id']),
        body.model_dump(mode='json'),stamp,rows],sort_keys=True,default=str,ensure_ascii=False))


def install_access_actions(router,learning,settings,member):
    @router.post('/admin/access-actions/preview')
    def preview(body:AccessPreview,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True,admin=True)
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            rows=records(conn,body,actor,validate=False)
            stamp=time.time_ns()//1000
            return {'items':[{'number':r['number'],'full_name':r['full_name'],'email':r['email'],'eligible':r['eligible'],'reason':r['reason']} for r in rows],
                'count':len(rows),'eligible_count':sum(r['eligible'] for r in rows),'blocked_count':sum(not r['eligible'] for r in rows),'action':body.action,'phrase':PHRASES[body.action],
                'token':signed(settings,actor,body,stamp,rows)}

    @router.post('/admin/access-actions/execute')
    def execute(body:AccessExecute,request:Request,store=Depends(learning)):
        from .account_admin import lock_student_codes,student_audit
        sensitive=True
        actor=member(request,store,write=True,admin=True,recent=sensitive)
        stamp=int(body.token.split('.')[0])
        if not 0<=time.time_ns()//1000-stamp<300_000_000:
            raise HTTPException(409,'Попередній перегляд застарів')
        if body.phrase!=PHRASES[body.action]:
            raise HTTPException(422,'Введіть точну перевірочну фразу')
        query=AccessPreview(**body.model_dump(exclude={'token','phrase'}))
        with store.pool.connection() as conn,conn.transaction():
            first=records(conn,query,actor)
            current=lock_member(conn,request,actor,*(r['account_id'] for r in first if r['account_id']),admin=True,recent=sensitive)
            if sensitive and current['reauthenticated_until']-timedelta(minutes=5)<datetime.fromtimestamp(stamp/1_000_000,timezone.utc):
                raise HTTPException(403,'Підтвердьте особу після попереднього перегляду')
            for row in first:
                lock_student_codes(conn,row['number'])
            numbers=[r['number'] for r in first]
            conn.execute('SELECT number FROM school_student WHERE number=ANY(%s::bigint[]) ORDER BY number FOR UPDATE',(numbers,)).fetchall()
            rows=records(conn,query,actor)
            if not secrets.compare_digest(body.token,signed(settings,actor,query,stamp,rows)):
                raise HTTPException(409,'Записи змінилися. Повторіть попередній перегляд')
            for row in rows:
                number=row['number']
                if body.action in ('archive','delete'):
                    column='archived_at' if body.action=='archive' else 'deleted_at'
                    conn.execute(f'UPDATE school_student SET {column}=now() WHERE number=%s',(number,))
                    conn.execute('''UPDATE school_activation_code SET revoked_at=now() WHERE student_number=%s
                        AND redeemed_by IS NULL AND revoked_at IS NULL''',(number,))
                if row['account_id']:
                    conn.execute('UPDATE learner_account SET school_access=false,school_until=NULL WHERE id=%s',(row['account_id'],))
                student_audit(conn,'bulk_access_'+body.action,actor['id'],number,row['account_id'],
                    {'batch_count':len(rows),'full_name':row['full_name'],'purchased_on':str(row['purchased_on']) if row['purchased_on'] else None},affected_accounts=1)
            return {'affected_records':len(rows),'action':body.action}
