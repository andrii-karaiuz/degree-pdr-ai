"""Admin account register, public-name decisions, and temporary account blocking."""
from datetime import date, datetime, time, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from .accounts import ACTIVE_PRO_SQL, lock_member

OVERVIEW=f"""WITH users AS (
    SELECT a.id,a.user_number,a.first_name,a.last_name,a.middle_name,
        btrim(concat_ws(' ',nullif(a.last_name,''),nullif(a.first_name,''),nullif(a.middle_name,''))) AS full_name,
        a.nickname,coalesce(e.subject,CASE WHEN a.login LIKE '%%@%%' THEN a.login END) AS email,
        coalesce(phone.subject,a.phone) AS phone,(e.subject IS NOT NULL) AS email_verified,
        (phone.subject IS NOT NULL) AS phone_verified,a.created_at,a.last_login_at,a.is_test,
        a.blocked_until,a.ranking_hidden_until,a.deleted_at,
        CASE WHEN a.deleted_at IS NOT NULL THEN 'deleted' WHEN a.blocked_until>now() THEN 'blocked' ELSE 'active' END AS status,
        CASE WHEN a.role='admin' THEN 'admin' WHEN {ACTIVE_PRO_SQL}
            THEN 'pro' ELSE 'basic' END AS access,a.school_until,
        CASE WHEN NOT a.leaderboard_visible THEN 'hidden' ELSE a.leaderboard_name_source END AS leaderboard_mode,
        coalesce(s.unique_questions,0) AS unique_questions,coalesce(s.perfect_topics,0) AS perfect_topics,
        coalesce(s.passed_exams,0) AS passed_exams,coalesce(s.points,0) AS points,r.position,
        CASE WHEN nullif(btrim(m.value),'') IS NOT NULL THEN m.status END AS moderation_status,m.reason AS moderation_reason,
        (SELECT count(*) FROM trusted_account_device WHERE account_id=a.id) AS device_count,
        (SELECT number FROM school_student WHERE account_id=a.id AND deleted_at IS NULL AND merged_into IS NULL LIMIT 1) AS student_number
    FROM learner_account a LEFT JOIN account_identity e ON e.account_id=a.id AND e.provider='email'
    LEFT JOIN account_identity phone ON phone.account_id=a.id AND phone.provider='phone'
    LEFT JOIN study_pilot_participant p ON p.account_id=a.id
    LEFT JOIN account_rating_totals s ON s.account_id=a.id
    LEFT JOIN account_public_ranking r ON r.id=a.id
    LEFT JOIN account_public_name m ON m.account_id=a.id AND m.source=a.leaderboard_name_source
) """
ORDER={'name':'full_name','nickname':'nickname','email':'email','phone':'phone','rank':'position',
       'points':'points','access':'access','created':'created_at'}
LETTERS="'АБВГҐДЕЁЄЖЗИІЇЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ', 'абвгґдеёєжзиіїйклмнопрстуфхцчшщъыьэюя'"


class UserAction(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action:Literal['block','unblock','unlock_password']
    reason:str=Field(min_length=3,max_length=500)
    hours:int=Field(default=24,ge=1,le=720)


class NameDecision(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action:Literal['approve','reject','false_positive','require_change','hide','unhide']
    source:Literal['first_name','last_name','middle_name','nickname']
    value:str=Field(max_length=161)
    reason:str=Field(min_length=3,max_length=500)
    hours:int=Field(default=168,ge=1,le=720)
    updated_at:datetime | None=None


def record_device_denial(store,error):
    if not error.account_id:return
    with store.pool.connection() as conn:
        conn.execute("""INSERT INTO account_audit(target_id,action,reason,details)
            VALUES(%s,'fourth_device_denied','Уже зайнято три довірені слоти',%s)""",
            (error.account_id,Jsonb({'reason':'three_trusted_devices','limit':3})))


def user_detail(conn,identity,settings,actor):
    row=conn.execute(OVERVIEW+'''SELECT u.*,coalesce(a.login_retry_at>clock_timestamp(),false) AS login_locked
        FROM users u JOIN learner_account a ON a.id=u.id WHERE u.id=%s''',(identity,)).fetchone()
    if not row:raise HTTPException(404,'Акаунт не знайдено')
    row['public_names']=conn.execute('''SELECT source,value,status,reason,requires_change,changed_at,updated_at
        FROM account_public_name WHERE account_id=%s ORDER BY source''',(identity,)).fetchall()
    from .school_account_access import account_activations
    row['activation_history']=account_activations(conn,[row['id']],settings,actor).get(row['id'],[])
    row['pro_codes']=[{'id':event['code_id'],'student_number':event['student_number'],
                       'code':event['code'],'redeemed_at':event['activated_at'],'revoked_at':event['revoked_at'],
                       'method':event['method'],'code_unavailable':event['code_unavailable']}
                      for event in row['activation_history'] if event['code_id']]
    row['pro_activation']=row['activation_history'][0] if row['activation_history'] else None
    row['device_denials']=conn.execute("""SELECT created_at,reason FROM account_audit
        WHERE target_id=%s AND action='fourth_device_denied' ORDER BY id DESC LIMIT 20""",(identity,)).fetchall()
    row['rating_events']=conn.execute('''SELECT kind,subject,points,source_run,earned_at,evidence
        FROM account_rating_event WHERE account_id=%s ORDER BY earned_at DESC,kind,subject LIMIT 100''',(identity,)).fetchall()
    return row


def install_user_routes(router,learning,settings,member):
    def admin(request,store,write=False,recent=False):
        return member(request,store,write=write,admin=True,recent=recent)

    @router.get('/admin/users')
    def users(request:Request,response:Response,q:str=Query(default='',max_length=254),
              access:Literal['all','basic','pro','admin']='all',
              participation:Literal['all','public','hidden','excluded']='all',
              status:Literal['all','active','blocked','deleted','test']='all',
              registered_from:date|None=None,registered_to:date|None=None,
              moderation:bool=False,pending_only:bool=True,sort:Literal['name','nickname','email','phone','rank','points','access','created']='created',
              direction:Literal['asc','desc']='desc',offset:int=Query(default=0,ge=0),
              page_size:int=Query(default=10,ge=10,le=100),store=Depends(learning)):
        actor=admin(request,store)
        if page_size not in (10,25,50,100):raise HTTPException(422,'Оберіть 10, 25, 50 або 100 записів')
        if registered_from and registered_to and registered_from>registered_to:
            raise HTTPException(422,'Початкова дата має бути не пізніше кінцевої')
        where=[];args=[];query=q.strip().casefold()
        if query:
            where.append(f"""(position(%s in translate(lower(concat_ws(' ',full_name,first_name,last_name,middle_name,nickname,email,phone,id::text)),{LETTERS}))>0
                OR position(%s in regexp_replace(phone,'[^0-9]','','g'))>0
                OR user_number=%s)""")
            digits=''.join(c for c in query if c.isascii() and c.isdigit())
            number=int(digits) if query==digits else 0
            args.extend([query,digits if len(digits)>=7 else '!no-phone-match!',
                         number if 0<number<=2**63-1 else None])
        if access!='all':where.append('access=%s');args.append(access)
        if participation=='public':where.append('position IS NOT NULL')
        elif participation=='hidden':where.append("leaderboard_mode='hidden'")
        elif participation=='excluded':where.append("position IS NULL")
        if status=='test':where.append('is_test')
        elif status!='all':where.append('status=%s');args.append(status)
        if moderation:
            where.append("""EXISTS(SELECT 1 FROM account_public_name n
                WHERE n.account_id=users.id AND n.source<>'name' AND btrim(n.value)<>'' AND (%s=false OR n.status='pending'))""")
            args.append(pending_only)
        zone=ZoneInfo('Europe/Kyiv')
        if registered_from:where.append('created_at>=%s');args.append(datetime.combine(registered_from,time.min,zone))
        if registered_to:where.append('created_at<%s');args.append(datetime.combine(registered_to+timedelta(days=1),time.min,zone))
        clause=' WHERE '+' AND '.join(where) if where else ''
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            lock_member(conn,request,actor,admin=True)
            total=conn.execute(OVERVIEW+'SELECT count(*) AS n FROM users'+clause,args).fetchone()['n']
            pages=max(1,(total+page_size-1)//page_size);offset=min(offset,(pages-1)*page_size)
            rows=conn.execute(OVERVIEW+'SELECT * FROM users'+clause+
                f' ORDER BY {ORDER[sort]} {direction} NULLS LAST,id LIMIT %s OFFSET %s',(*args,page_size,offset)).fetchall()
            from .school_account_access import account_activations
            activations=account_activations(conn,[row['id'] for row in rows],settings,actor['id'],latest_only=True)
            reviews={}
            if moderation and rows:
                for name in conn.execute('''SELECT account_id,source,value,status,reason,requires_change,changed_at,updated_at
                    FROM account_public_name WHERE account_id=ANY(%s) AND source<>'name' AND btrim(value)<>''
                    AND (NOT %s OR status='pending') ORDER BY changed_at DESC,source''',([row['id'] for row in rows],pending_only)):
                    reviews.setdefault(name.pop('account_id'),[]).append(name)
            for row in rows:
                events=activations.get(row['id'])
                row['pro_activation']=events[0] if events else None
                if moderation:row['public_names']=reviews.get(row['id'],[])
        response.headers['Cache-Control']='no-store'
        return {'items':rows,'total':total,'pages':pages,'offset':offset,'has_more':offset+len(rows)<total}

    @router.get('/admin/users/{identity}')
    def detail(identity:UUID,request:Request,response:Response,store=Depends(learning)):
        actor=admin(request,store)
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,admin=True)
            result=user_detail(conn,identity,settings,actor['id'])
        response.headers['Cache-Control']='no-store'
        return result

    @router.post('/admin/users/{identity}/status')
    def change_status(identity:UUID,body:UserAction,request:Request,store=Depends(learning)):
        actor=admin(request,store,True,True)
        if identity==actor['id']:raise HTTPException(409,'Не можна блокувати власний акаунт')
        if not body.reason.strip():raise HTTPException(422,'Укажіть причину')
        from .account_routes import revoke_sessions
        with store.pool.connection() as conn,conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('account-admin-membership',0))")
            lock_member(conn,request,actor,identity,admin=True,recent=True)
            target=conn.execute('SELECT role,deleted_at,blocked_until FROM learner_account WHERE id=%s',(identity,)).fetchone()
            if not target or target['deleted_at']:raise HTTPException(404,'Чинний акаунт не знайдено')
            if body.action=='block' and target['role']=='admin':
                if conn.execute("""SELECT count(*) AS n FROM learner_account WHERE role='admin' AND deleted_at IS NULL
                    AND (blocked_until IS NULL OR blocked_until<=now()) AND id<>%s""",(identity,)).fetchone()['n']==0:
                    raise HTTPException(409,'Потрібен інший активний адміністратор')
            if body.action=='unlock_password':
                from .password_login_limit import RESET_SQL
                conn.execute(RESET_SQL,(identity,))
            else:
                conn.execute("UPDATE learner_account SET blocked_until=CASE WHEN %s='block' THEN clock_timestamp()+%s*interval '1 hour' ELSE NULL END WHERE id=%s",
                             (body.action,body.hours,identity))
                if body.action=='block':revoke_sessions(conn,identity)
            conn.execute('''INSERT INTO account_audit(actor_id,target_id,action,reason,details)
                VALUES(%s,%s,%s,%s,%s)''',(actor['id'],identity,'account_'+body.action,body.reason.strip(),
                    Jsonb({'hours':body.hours if body.action=='block' else None})))
            return user_detail(conn,identity,settings,actor['id'])

    @router.post('/admin/users/{identity}/moderation')
    def decide(identity:UUID,body:NameDecision,request:Request,store=Depends(learning)):
        actor=admin(request,store,True,True)
        if not body.reason.strip():raise HTTPException(422,'Укажіть причину рішення')
        if body.action=='require_change' and body.source!='nickname':
            raise HTTPException(422,'Вимогу зміни застосовуйте до псевдоніма')
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,identity,admin=True,recent=True)
            if not conn.execute('SELECT 1 FROM learner_account WHERE id=%s AND deleted_at IS NULL',(identity,)).fetchone():
                raise HTTPException(404,'Чинний акаунт не знайдено')
            row=conn.execute('SELECT * FROM account_public_name WHERE account_id=%s AND source=%s FOR UPDATE',
                             (identity,body.source)).fetchone()
            if (not row or not row['value'] or row['value']!=body.value or
                    (body.updated_at is not None and row['updated_at']!=body.updated_at)):
                raise HTTPException(409,'Значення або рішення змінилося. Оновіть картку й перевірте запис')
            from .name_moderation import classify, update_full_name
            approved=body.action in ('approve','false_positive')
            if approved and classify(row['value'],body.source)[0]=='rejected':
                raise HTTPException(422,'Це значення не можна схвалити. Запропонуйте користувачу змінити його')
            if body.action=='false_positive' and row['status']!='pending':
                raise HTTPException(409,'Позначити помилковим можна значення, яке очікує перевірки')
            if body.action in ('hide','unhide'):
                conn.execute("UPDATE learner_account SET ranking_hidden_until=CASE WHEN %s='hide' THEN clock_timestamp()+%s*interval '1 hour' ELSE NULL END WHERE id=%s",
                             (body.action,body.hours,identity))
            else:
                if body.action=='false_positive':
                    conn.execute('''INSERT INTO account_name_exception(account_id,source,value,reason,approved_by)
                        VALUES(%s,%s,%s,%s,%s) ON CONFLICT(account_id,source,value) DO UPDATE
                        SET reason=excluded.reason,approved_by=excluded.approved_by,created_at=now()''',
                        (identity,body.source,body.value,body.reason.strip(),actor['id']))
                elif not approved:
                    conn.execute('DELETE FROM account_name_exception WHERE account_id=%s AND source=%s AND value=%s',
                                 (identity,body.source,body.value))
                conn.execute('''UPDATE account_public_name SET status=%s,reason=%s,requires_change=%s,
                    reviewed_by=%s,updated_at=now() WHERE account_id=%s AND source=%s''',
                    ('approved' if approved else 'rejected',body.reason.strip(),
                     body.action=='require_change',actor['id'],identity,body.source))
                update_full_name(conn,identity)
            conn.execute('''INSERT INTO account_audit(actor_id,target_id,action,reason,details)
                VALUES(%s,%s,%s,%s,%s)''',(actor['id'],identity,'name_'+body.action,body.reason.strip(),
                    Jsonb({'source':body.source,'value':body.value,'previous_status':row['status'],'hours':body.hours})))
            return user_detail(conn,identity,settings,actor['id'])
