"""Account/code links and admin grants reuse the existing atomic redemption."""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .accounts import code_digest, lock_member
from .account_admin import read_school_code, redeem_school_code, student_audit


class GrantPro(BaseModel):
    model_config=ConfigDict(extra='forbid')
    code_id:UUID
    confirmed:bool=Field(strict=True)


def account_activations(conn,identities,settings,actor,*,latest_only=False):
    if not identities:
        return {}
    fields='DISTINCT ON (account_id) *' if latest_only else '*'
    rows=conn.execute(f"""WITH events AS (
        SELECT c.redeemed_by AS account_id,c.id AS event_id,c.id AS code_id,c.student_number,
            c.redeemed_at AS activated_at,c.revoked_at,c.encrypted_code,c.digest,NULL::text AS payment_state,
            (SELECT CASE WHEN l.details->>'activation_method' IN ('self','admin') THEN l.details->>'activation_method'
                WHEN l.actor_id=c.redeemed_by THEN 'self' ELSE NULL END
             FROM account_audit l WHERE l.object_id=c.id AND l.action='code_redeemed' ORDER BY l.id LIMIT 1) AS method
        FROM school_activation_code c WHERE c.redeemed_by=ANY(%s::uuid[])
        UNION ALL
        SELECT o.account_id,o.id,NULL,NULL,o.paid_at,NULL,NULL,NULL,o.state,'liqpay'
        FROM liqpay_pro_order o JOIN learner_account a ON a.id=o.account_id
        WHERE o.account_id=ANY(%s::uuid[]) AND o.paid_at IS NOT NULL AND (o.mode='live' OR a.is_test)
    ) SELECT {fields} FROM events ORDER BY account_id,activated_at DESC NULLS LAST,event_id DESC""",
        (identities,identities)).fetchall()
    history={}
    for event in rows:
        identity=event.pop('account_id')
        event.pop('event_id')
        encrypted,digest=event.pop('encrypted_code'),event.pop('digest')
        event['code']=None
        if event['code_id']:
            event['code'],event['code_unavailable']=read_school_code(settings,encrypted,digest)
            if event['code']:
                student_audit(conn,'code_viewed',actor,event['student_number'],identity,object_id=event['code_id'])
        history.setdefault(identity,[]).append(event)
    return history


def install_account_grants(router,learning,settings,member):
    @router.get('/admin/users/{identity}/available-codes')
    def available(identity:UUID,request:Request,response:Response,q:str=Query(default='',max_length=160),
                  offset:int=Query(default=0,ge=0),store=Depends(learning)):
        actor=member(request,store,admin=True)
        query=q.strip()
        match=code_digest(settings,query) if len(query)==8 and query.isascii() and query.isdigit() else ''
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,admin=True)
            if not conn.execute('SELECT 1 FROM learner_account WHERE id=%s AND deleted_at IS NULL',(identity,)).fetchone():
                raise HTTPException(404,'Акаунт не знайдено')
            rows=conn.execute("""SELECT c.id,c.student_number AS number,c.encrypted_code,c.digest,s.full_name AS buyer
                FROM school_activation_code c JOIN school_student s ON s.number=c.student_number
                WHERE c.redeemed_by IS NULL AND c.revoked_at IS NULL AND NOT c.legacy_expired
                    AND s.archived_at IS NULL AND s.deleted_at IS NULL AND s.merged_into IS NULL
                    AND c.encrypted_code IS NOT NULL
                    AND (%s='' OR c.digest=%s OR position(%s in c.student_number::text)>0 OR position(lower(%s) in lower(s.full_name))>0)
                ORDER BY c.issued_at DESC,c.id LIMIT 26 OFFSET %s""",(query,match,query,query,offset)).fetchall()
            items=[]
            for row in rows[:25]:
                row['code'],hint=read_school_code(settings,row.pop('encrypted_code'),row.pop('digest'))
                if not row['code']:raise HTTPException(503,hint)
                student_audit(conn,'code_viewed',actor['id'],row['number'],object_id=row['id'])
                items.append(row)
        response.headers['Cache-Control']='no-store'
        return {'items':items,'has_more':len(rows)>25,'offset':offset}

    @router.post('/admin/users/{identity}/grant-pro')
    def grant(identity:UUID,body:GrantPro,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True,admin=True,recent=True)
        if not body.confirmed:raise HTTPException(422,'Підтвердьте користувача та вибраний код')
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,identity,admin=True,recent=True)
            target=conn.execute('SELECT role,school_access,school_until,deleted_at,blocked_until FROM learner_account WHERE id=%s',(identity,)).fetchone()
            if not target or target['deleted_at']:raise HTTPException(404,'Чинний акаунт не знайдено')
            now=datetime.now(timezone.utc)
            if target['blocked_until'] and target['blocked_until']>now:raise HTTPException(409,'Спочатку розблокуйте акаунт')
            if target['role']=='admin' or (target['school_access'] and (target['school_until'] is None or target['school_until']>now)):
                raise HTTPException(409,'Акаунт уже має активний доступ автошколи')
            code=conn.execute('SELECT digest FROM school_activation_code WHERE id=%s',(body.code_id,)).fetchone()
            if not code or not redeem_school_code(conn,identity,code['digest'],actor_id=actor['id']):
                raise HTTPException(409,'Код уже використаний або недоступний. Виберіть інший')
            from .account_users import user_detail
            return user_detail(conn,identity,settings,actor['id'])
