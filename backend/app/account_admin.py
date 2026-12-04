"""School access and the administrative student register."""
import secrets
from cryptography.fernet import Fernet, InvalidToken
from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from .accounts import code_digest, lock_member, public_account
from .school_device_actions import EndSessions, ExecuteRequest, PreviewRequest, devices_for, end_user_sessions, execute, preview, user_devices


class Activation(BaseModel):
    code: str = Field(pattern=r'^[0-9]{8}$')


class StudentDetails(BaseModel):
    model_config = ConfigDict(extra='forbid')
    full_name: str = Field(default='',max_length=160)
    purchased_on: date | None = None
    first_assignment: bool = False


class IssueCodes(StudentDetails):
    purchased_on: date | None = None
    code: str | None = Field(default=None,pattern=r'^[0-9]{8}$')
    count: int = Field(default=1,ge=1,le=1000)


class StudentLifecycle(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['archive','restore','delete']


StudentStatus = Literal['all','free','pending','active','revoked','expired']
CodeStatus = Literal['all','free','pending','active','available','activated','revoked','expired']
StudentSort = Literal['number','name','purchase','activation','devices','created']
STUDENT_COLUMNS = 'number,account_id,full_name,email,purchased_on,created_at,activated_at,status,device_count,archived_at'
STUDENT_ORDER = {'number':'number','name':'full_name','purchase':'purchased_on',
                 'activation':'activated_at','devices':'device_count','created':'created_at'}
PAGE_SIZE = 50


def school_search(query):
    lowered = "translate(lower({}), 'АБВГҐДЕЄЖЗИІЇЙКЛМНОПРСТУФХЦЧШЩЬЮЯ', 'абвгґдеєжзиіїйклмнопрстуфхцчшщьюя')"
    number_match = "ltrim(%s,'0')=number::text"
    return f"""(%s='' OR {number_match} OR position(%s in {lowered.format("coalesce(full_name,'')")})>0
                 OR position(%s in lower(coalesce(email,'')))>0 OR account_id::text=%s)""", (query,)*5


def student_detail(conn, number=None, account_id=None):
    if number is not None:
        row = conn.execute(f'SELECT {STUDENT_COLUMNS} FROM school_student_overview WHERE number=%s',(number,)).fetchone()
    else:
        row = conn.execute(f'SELECT {STUDENT_COLUMNS} FROM school_student_overview WHERE account_id=%s',(account_id,)).fetchone()
        if row is None:
            row = conn.execute("""SELECT NULL AS number,a.id AS account_id,'' AS full_name,i.subject AS email,
                NULL AS purchased_on,NULL AS created_at,NULL AS activated_at,NULL AS archived_at,'unregistered' AS status,
                0 AS device_count
                FROM learner_account a LEFT JOIN account_identity i ON i.account_id=a.id AND i.provider='email'
                WHERE a.id=%s""",(account_id,)).fetchone()
    if row is None:
        raise HTTPException(404,'Запис учня не знайдено')
    creator=conn.execute('''SELECT coalesce(i.subject,a.login) AS email FROM school_student s
        JOIN learner_account a ON a.id=s.created_by
        LEFT JOIN account_identity i ON i.account_id=a.id AND i.provider='email'
        WHERE s.number=%s''',(row['number'],)).fetchone()
    row['created_by_email']=creator['email'] if creator else None
    linked=conn.execute("""SELECT btrim(concat_ws(' ',nullif(last_name,''),nullif(first_name,''),nullif(middle_name,''))) AS full_name
        FROM learner_account WHERE id=%s""",(row['account_id'],)).fetchone() if row['account_id'] else None
    row['user_full_name']=linked['full_name'] if linked else None
    row['devices'] = devices_for(conn,[row['account_id']]) if row['account_id'] else []
    row['device_count'] = len(row['devices'])
    return row


def bind_purchase(conn, account_id, claim):
    number, activated_at = claim['student_number'],claim['redeemed_at']
    purchase = conn.execute('SELECT full_name,purchased_on,archived_at,deleted_at FROM school_student WHERE number=%s FOR UPDATE',
                            (number,)).fetchone()
    if not purchase or purchase['archived_at'] or purchase['deleted_at']:
        raise HTTPException(409,'Запис учня недоступний для активації')
    existing = conn.execute('SELECT number FROM school_student WHERE account_id=%s',(account_id,)).fetchone()
    if existing is None:
        conn.execute('UPDATE school_student SET account_id=%s,activated_at=%s WHERE number=%s',
                     (account_id,activated_at,number))
        return
    original_number = existing['number']
    if conn.execute('SELECT archived_at FROM school_student WHERE number=%s',(original_number,)).fetchone()['archived_at']:
        raise HTTPException(409,'Запис учня в архіві. Зверніться до автошколи')
    conn.execute("""UPDATE school_student SET full_name=coalesce(nullif(%s,''),full_name),
        purchased_on=coalesce(%s,purchased_on),activated_at=%s WHERE number=%s""",
        (purchase['full_name'],purchase['purchased_on'],activated_at,original_number))
    conn.execute('UPDATE school_student SET merged_into=%s WHERE number=%s',(original_number,number))
    conn.execute('UPDATE school_activation_code SET student_number=%s WHERE id=%s',(original_number,claim['id']))


def student_audit(conn, action, actor, number, target=None, details=None, object_id=None, affected_accounts=None):
    conn.execute('''INSERT INTO account_audit(action,actor_id,actor_email,student_number,target_id,object_id,details,affected_accounts)
        VALUES(%s,%s,(SELECT subject FROM account_identity WHERE account_id=%s AND provider='email'),%s,%s,%s,%s,%s)''',
        (action,actor,actor,number,target,object_id,Jsonb(details or {}),affected_accounts))


def code_cipher(settings):
    key=settings.school_code_encryption_key
    if not key:
        raise HTTPException(503,'Не налаштовано захищене зберігання кодів')
    try:
        return Fernet(key.get_secret_value().encode('ascii'))
    except (ValueError,UnicodeError):
        raise HTTPException(503,'Некоректна конфігурація захищеного зберігання кодів') from None


def read_school_code(settings,encrypted,digest):
    if not encrypted:return None,'Збережено лише відбиток'
    try:
        secret=code_cipher(settings).decrypt(encrypted.encode('ascii')).decode('ascii')
        if not secrets.compare_digest(code_digest(settings,secret),digest):raise InvalidToken
        return secret,None
    except (InvalidToken,UnicodeError,HTTPException):
        return None,'Не вдалося розшифрувати'


def issue_secret(conn, settings, actor, number, full_name, manual=None):
    cipher=code_cipher(settings)
    for _ in range(1 if manual else 15):
        code=manual or f'{secrets.randbelow(100000000):08d}'
        row=conn.execute('''INSERT INTO school_activation_code(digest,issued_by,student_number,original_student_number,encrypted_code)
            VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id''',
            (code_digest(settings,code),actor,number,number,cipher.encrypt(code.encode('ascii')).decode('ascii'))).fetchone()
        if row:
            student_audit(conn,'code_issued',actor,number,object_id=row['id'])
            return {'number':number,'code':code,'full_name':full_name}
    raise HTTPException(409,'Код уже існує' if manual else 'Не вдалося створити код. Спробуйте ще раз')


def lock_student_codes(conn, number):
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",('school-student:'+str(number),))


def available_school_code(conn, match):
    return conn.execute('''SELECT 1 FROM school_activation_code c JOIN school_student s ON s.number=c.student_number
        WHERE c.digest=%s AND c.redeemed_by IS NULL AND c.revoked_at IS NULL AND NOT c.legacy_expired
          AND s.archived_at IS NULL AND s.deleted_at IS NULL''', (match,)).fetchone() is not None


def redeem_school_code(conn, account_id, match, *, actor_id=None):
    candidate=conn.execute('SELECT student_number FROM school_activation_code WHERE digest=%s',(match,)).fetchone()
    if candidate:
        lock_student_codes(conn,candidate['student_number'])
    claimed=conn.execute("""UPDATE school_activation_code SET redeemed_by=%s,redeemed_at=now()
        WHERE digest=%s AND redeemed_by IS NULL AND revoked_at IS NULL AND NOT legacy_expired
        RETURNING id,student_number,redeemed_at""",(account_id,match)).fetchone()
    if not claimed:
        return None
    bind_purchase(conn,account_id,claimed)
    access=conn.execute('''UPDATE learner_account SET school_access=true,school_until=NULL WHERE id=%s
        RETURNING school_access,school_until''',(account_id,)).fetchone()
    number=conn.execute('SELECT student_number FROM school_activation_code WHERE id=%s',(claimed['id'],)).fetchone()['student_number']
    student_audit(conn,'code_redeemed',actor_id or account_id,number,account_id,object_id=claimed['id'],
                  details={'activation_method':'admin' if actor_id else 'self'})
    return access


def install_admin_routes(router,learning,settings,member):
    from .account_routes import audit, rate_limit

    @router.post('/activate')
    def activate(body:Activation,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        rate_limit(store,request,'activation',str(actor['id']),per_key=5,per_ip=25,seconds=3600)
        match=code_digest(settings,body.code)
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor)
            row=conn.execute('SELECT school_access,school_until FROM learner_account WHERE id=%s',(actor['id'],)).fetchone()
            if actor['role']=='admin' or (row['school_access'] and
                (row['school_until'] is None or row['school_until']>datetime.now(timezone.utc))):
                raise HTTPException(409,'Акаунт уже має активний доступ автошколи')
            access=redeem_school_code(conn,actor['id'],match)
            if not access:
                audit(conn,'activation_rejected',actor['id'],actor['id'])
        if not access:
            raise HTTPException(422,'Код недійсний або вже використаний')
        return public_account({**actor,**access},research_ids=getattr(store,'research_account_ids',()))

    def admin(request,store,write=False,recent=False):
        return member(request,store,write=write,admin=True,recent=recent)

    @router.get('/admin/students')
    def students(request:Request,q:str=Query(default='',max_length=254),status:StudentStatus='all',
                 sort:StudentSort='number',direction:Literal['asc','desc']='asc',
                 offset:int=Query(default=0,ge=0),archived:bool=False,store=Depends(learning)):
        admin(request,store)
        criteria,args=school_search(q.strip().lower())
        with store.pool.connection() as conn:
            rows=conn.execute(f'''SELECT {STUDENT_COLUMNS} FROM school_student_overview
                WHERE {criteria} AND (%s='all' OR (CASE WHEN status='pending' AND full_name='' THEN 'free' ELSE status END)=%s) AND (archived_at IS NOT NULL)=%s
                ORDER BY {STUDENT_ORDER[sort]} {direction} NULLS LAST,number LIMIT %s OFFSET %s''',
                (*args,status,status,archived,PAGE_SIZE+1,offset)).fetchall()
        return {'items':rows[:PAGE_SIZE],'has_more':len(rows)>PAGE_SIZE}

    @router.get('/admin/students/account/{account_id}')
    def by_account(account_id:UUID,request:Request,store=Depends(learning)):
        admin(request,store)
        with store.pool.connection() as conn:
            return student_detail(conn,account_id=account_id)

    @router.get('/admin/students/{number}')
    def one_student(number:int,request:Request,store=Depends(learning)):
        admin(request,store)
        with store.pool.connection() as conn:
            return student_detail(conn,number=number)

    @router.patch('/admin/students/{number}')
    def edit_student(number:int,body:StudentDetails,request:Request,store=Depends(learning)):
        actor=admin(request,store,write=True)
        with store.pool.connection() as conn,conn.transaction():
            student=student_detail(conn,number=number)
            target=student['account_id']
            lock_member(conn,request,actor,*([target] if target else []),admin=True)
            student=conn.execute('SELECT * FROM school_student WHERE number=%s FOR UPDATE',(number,)).fetchone()
            if student['account_id']!=target or student['deleted_at'] or student['merged_into']:
                raise HTTPException(409,'Запис змінився. Відкрийте його знову')
            full_name=body.full_name.strip() if 'full_name' in body.model_fields_set else student['full_name']
            if body.first_assignment and (student['full_name'].strip() or not full_name):
                raise HTTPException(409,'Ім’я вже заповнене або порожнє. Відкрийте картку доступу')
            purchased_on=body.purchased_on if 'purchased_on' in body.model_fields_set else student['purchased_on']
            if full_name and not student['full_name'] and not purchased_on:
                purchased_on=datetime.now(ZoneInfo('Europe/Kyiv')).date()
            saved=conn.execute('''UPDATE school_student SET full_name=%s,purchased_on=%s
                WHERE number=%s AND merged_into IS NULL AND deleted_at IS NULL AND account_id IS NOT DISTINCT FROM %s
                RETURNING number''',(full_name,purchased_on,number,target)).fetchone()
            if saved is None:
                raise HTTPException(409,'Запис змінився. Відкрийте його знову')
            student_audit(conn,'student_updated',actor['id'],number,target,
                {'before':{'full_name':student['full_name'],'purchased_on':str(student['purchased_on']) if student['purchased_on'] else None},
                 'after':{'full_name':full_name,'purchased_on':purchased_on.isoformat() if purchased_on else None}})
            return student_detail(conn,number=number)

    @router.post('/admin/students/{number}/revoke')
    def revoke_access(number:int,request:Request,store=Depends(learning)):
        actor=admin(request,store,write=True,recent=True)
        with store.pool.connection() as conn,conn.transaction():
            student=student_detail(conn,number=number)
            target=student['account_id']
            if target is None:
                raise HTTPException(409,'Спочатку активуйте доступ кодом автошколи')
            lock_member(conn,request,actor,target,admin=True,recent=True)
            if target==actor['id']:
                raise HTTPException(409,'Власний адміністративний доступ захищено')
            conn.execute('UPDATE learner_account SET school_access=false,school_until=NULL WHERE id=%s',(target,))
            student_audit(conn,'access_revoke',actor['id'],number,target)
            return student_detail(conn,number=number)

    @router.post('/admin/students/{number}/lifecycle')
    def lifecycle(number:int,body:StudentLifecycle,request:Request,store=Depends(learning)):
        actor=admin(request,store,write=True,recent=True)
        with store.pool.connection() as conn,conn.transaction():
            student=student_detail(conn,number=number)
            target=student['account_id']
            lock_member(conn,request,actor,*([target] if target else []),admin=True,recent=True)
            if target==actor['id']:
                raise HTTPException(409,'Власний адміністративний акаунт захищено')
            lock_student_codes(conn,number)
            conn.execute('''SELECT id FROM school_activation_code WHERE student_number=%s
                OR original_student_number=%s ORDER BY id FOR UPDATE''',(number,number)).fetchall()
            current=conn.execute('SELECT * FROM school_student WHERE number=%s FOR UPDATE',(number,)).fetchone()
            if current['account_id']!=target or current['deleted_at'] or current['merged_into']:
                raise HTTPException(409,'Запис змінився. Відкрийте картку знову')
            if body.action=='restore':
                if not current['archived_at']:
                    raise HTTPException(409,'Учень уже в основному списку')
                conn.execute('UPDATE school_student SET archived_at=NULL WHERE number=%s',(number,))
            else:
                if body.action=='archive' and (target is None or current['archived_at']):
                    raise HTTPException(409,'Архівувати можна активований запис поза архівом')
                redeemed=conn.execute('''SELECT 1 FROM school_activation_code
                    WHERE (student_number=%s OR original_student_number=%s) AND redeemed_by IS NOT NULL LIMIT 1''',
                    (number,number)).fetchone()
                from .school_access_actions import has_purchase
                if body.action=='delete' and (target or current['activated_at'] or redeemed or current['archived_at'] or has_purchase(conn,current)):
                    raise HTTPException(409,'Пов’язаний або активований запис можна лише архівувати')
                conn.execute('''UPDATE school_activation_code SET revoked_at=now()
                    WHERE (student_number=%s OR original_student_number=%s) AND redeemed_by IS NULL AND revoked_at IS NULL''',
                    (number,number))
                column='archived_at' if body.action=='archive' else 'deleted_at'
                conn.execute(f'UPDATE school_student SET {column}=now() WHERE number=%s',(number,))
                if target:
                    conn.execute('UPDATE learner_account SET school_access=false,school_until=NULL WHERE id=%s',(target,))
            student_audit(conn,'student_'+body.action,actor['id'],number,target,
                          {'full_name':current['full_name'],'purchased_on':str(current['purchased_on']) if current['purchased_on'] else None})
            return {'deleted':True} if body.action=='delete' else student_detail(conn,number=number)

    @router.post('/admin/codes')
    def issue(body:IssueCodes,request:Request,response:Response,store=Depends(learning)):
        actor=admin(request,store,write=True)
        if body.code and body.count!=1:
            raise HTTPException(422,'Власний код створюється окремо')
        rate_limit(store,request,'issue-code',str(actor['id']),per_key=50,per_ip=80,seconds=3600)
        result=[]
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,admin=True)
            purchase=body.purchased_on or (datetime.now(ZoneInfo('Europe/Kyiv')).date() if body.full_name.strip() else None)
            inserted=conn.execute('''INSERT INTO school_student(full_name,purchased_on,created_by)
                SELECT %s,%s,%s FROM generate_series(1,%s) RETURNING number''',
                (body.full_name.strip(),purchase,actor['id'],body.count)).fetchall()
            for student in inserted:
                number=student['number']
                student_audit(conn,'student_created',actor['id'],number,
                    details={'full_name':body.full_name.strip(),'purchased_on':purchase.isoformat() if purchase else None})
                result.append(issue_secret(conn,settings,actor['id'],number,body.full_name.strip(),body.code))
            conn.execute('''INSERT INTO account_audit(action,actor_id,actor_email,affected_accounts)
                VALUES(%s,%s,(SELECT subject FROM account_identity WHERE account_id=%s AND provider='email'),%s)''',
                         ('codes_issued',actor['id'],actor['id'],len(result)))
        response.headers['Cache-Control']='no-store'
        return {'items':result}

    @router.post('/admin/students/{number}/replace-code')
    def replace_code(number:int,request:Request,response:Response,store=Depends(learning)):
        actor=admin(request,store,write=True,recent=True)
        rate_limit(store,request,'issue-code',str(actor['id']),per_key=50,per_ip=80,seconds=3600)
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,admin=True,recent=True)
            # Activation locks code before student too. A concurrent redemption wins or is annulled atomically.
            lock_student_codes(conn,number)
            conn.execute('''SELECT id FROM school_activation_code WHERE student_number=%s
                OR original_student_number=%s ORDER BY id FOR UPDATE''',(number,number)).fetchall()
            student=conn.execute('SELECT * FROM school_student WHERE number=%s FOR UPDATE',(number,)).fetchone()
            if not student or student['deleted_at'] or student['merged_into']:
                raise HTTPException(404,'Запис учня не знайдено')
            redeemed=conn.execute('''SELECT 1 FROM school_activation_code WHERE
                (student_number=%s OR original_student_number=%s) AND redeemed_by IS NOT NULL LIMIT 1''',
                (number,number)).fetchone()
            if student['account_id'] or student['activated_at'] or student['archived_at'] or redeemed:
                raise HTTPException(409,'Замінити можна лише код неактивованого запису без акаунта')
            revoked=conn.execute('''UPDATE school_activation_code SET revoked_at=now()
                WHERE (student_number=%s OR original_student_number=%s) AND redeemed_by IS NULL AND revoked_at IS NULL
                RETURNING id''',(number,number)).fetchall()
            for old in revoked:
                student_audit(conn,'code_revoked',actor['id'],number,object_id=old['id'])
            item=issue_secret(conn,settings,actor['id'],number,student['full_name'])
        response.headers['Cache-Control']='no-store'
        return {'items':[item]}

    @router.get('/admin/accesses')
    def accesses(request:Request,response:Response,status:StudentStatus='all',offset:int=Query(default=0,ge=0),
                 direction:Literal['asc','desc']='desc',archived:bool=False,
                 q:str=Query(default='',max_length=2000),numbers:str=Query(default='',max_length=2000),
                 page_size:int=Query(default=10,ge=10,le=100),store=Depends(learning)):
        from .school_record_search import inventory_filter,number_filter
        actor=admin(request,store)
        if page_size not in (10,25,50,100):raise HTTPException(422,'Кількість записів на сторінці: 10, 25, 50 або 100')
        criteria,args=inventory_filter(q)
        numeric,numeric_args=number_filter(numbers)
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            lock_member(conn,request,actor,admin=True)
            cte='''WITH records AS (
                SELECT s.number,s.account_id,s.full_name,s.email,s.purchased_on,
                    c.issued_at AS created_at,s.activated_at,
                    s.archived_at,s.device_count,c.id,c.encrypted_code,c.digest,
                    login.last_login_at,
                    c.redeemed_by AS linked_account_id,c.redeemed_at AS code_activated_at,c.revoked_at AS code_revoked_at,
                    coalesce(user_email.subject,CASE WHEN linked.login LIKE '%%@%%' THEN linked.login END) AS user_email,
                    CASE WHEN c.redeemed_by IS NOT NULL THEN
                        btrim(concat_ws(' ',nullif(linked.last_name,''),nullif(linked.first_name,''),nullif(linked.middle_name,''))) END AS user_full_name,
                    CASE WHEN c.revoked_at IS NOT NULL OR s.status IN ('revoked','expired') THEN 'revoked'
                         WHEN s.status='active' THEN 'active' WHEN s.full_name='' THEN 'free' ELSE 'pending' END AS status
                FROM school_student_overview s LEFT JOIN LATERAL (
                    SELECT id,encrypted_code,digest,issued_at,redeemed_by,redeemed_at,revoked_at
                    FROM school_activation_code WHERE student_number=s.number
                    ORDER BY (redeemed_by IS NOT NULL) DESC,coalesce(redeemed_at,issued_at) DESC,id DESC LIMIT 1
                ) c ON true
                LEFT JOIN learner_account linked ON linked.id=c.redeemed_by
                LEFT JOIN account_identity user_email ON user_email.account_id=linked.id AND user_email.provider='email'
                LEFT JOIN (SELECT target_id,max(created_at) AS last_login_at FROM account_audit
                    WHERE action='sign_in' GROUP BY target_id) login ON login.target_id=s.account_id
            )'''
            where=f" WHERE {criteria} AND {numeric} AND (archived_at IS NOT NULL)=%s AND (%s='all' OR status=%s)"
            values=(*args,*numeric_args,archived,status,status)
            total=conn.execute(cte+' SELECT count(*) AS n FROM records'+where,values).fetchone()['n']
            pages=max(1,(total+page_size-1)//page_size)
            actual_offset=min(offset,(pages-1)*page_size)
            result=conn.execute(cte+' SELECT * FROM records'+where+
                f' ORDER BY created_at {direction} NULLS LAST,number {direction} LIMIT %s OFFSET %s',
                (*values,page_size,actual_offset)).fetchall()
            for row in result:
                encrypted=row.pop('encrypted_code');digest=row.pop('digest')
                row['code'],row['code_unavailable']=read_school_code(settings,encrypted,digest)
                if not row['id']:row['code_unavailable']='Код відсутній'
                if row['code']:student_audit(conn,'code_viewed',actor['id'],row['number'],object_id=row['id'])
        response.headers['Cache-Control']='no-store'
        return {'items':result,'has_more':actual_offset+len(result)<total,'total':total,
                'page_size':page_size,'offset':actual_offset,'page':actual_offset//page_size+1,'pages':pages}

    @router.get('/admin/codes')
    def codes(request:Request,status:CodeStatus='all',offset:int=Query(default=0,ge=0),
              sort:Literal['created','number']='created',direction:Literal['asc','desc']='desc',
              archived:bool=False,q:str=Query(default='',max_length=254),store=Depends(learning)):
        admin(request,store)
        criteria,args=school_search(q.strip().lower())
        with store.pool.connection() as conn:
            rows=conn.execute(f'''WITH items AS (
                SELECT c.id,c.student_number AS number,c.issued_at,c.redeemed_at,s.full_name,s.purchased_on,s.email,
                    s.account_id,s.archived_at,c.encrypted_code IS NOT NULL AS recoverable,
                    CASE WHEN c.revoked_at IS NOT NULL OR c.legacy_expired OR s.status='revoked' THEN 'revoked'
                         WHEN c.redeemed_by IS NOT NULL THEN 'active'
                         WHEN s.full_name='' THEN 'free' ELSE 'pending' END AS status
                FROM school_activation_code c JOIN school_student_overview s ON s.number=c.student_number
            ) SELECT id,number,issued_at,redeemed_at,full_name,purchased_on,email,status,recoverable
                FROM items WHERE {criteria} AND (archived_at IS NOT NULL)=%s
                AND (%s='all' OR status=%s OR (%s='available' AND status IN ('free','pending'))
                     OR (%s='activated' AND status='active'))
                ORDER BY {'number' if sort=='number' else 'issued_at'} {direction},id LIMIT %s OFFSET %s''',
                (*args,archived,status,status,status,status,PAGE_SIZE+1,offset)).fetchall()
        return {'items':rows[:PAGE_SIZE],'has_more':len(rows)>PAGE_SIZE}

    @router.post('/admin/codes/{code_id}/reveal')
    def reveal(code_id:UUID,request:Request,response:Response,store=Depends(learning)):
        actor=admin(request,store,write=True,recent=True)
        rate_limit(store,request,'reveal-code',str(actor['id']),per_key=120,per_ip=240,seconds=3600)
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,admin=True,recent=True)
            row=conn.execute('''SELECT c.*,s.full_name FROM school_activation_code c JOIN school_student s
                ON s.number=c.student_number WHERE c.id=%s AND s.deleted_at IS NULL AND s.archived_at IS NULL
                FOR UPDATE OF c''',(code_id,)).fetchone()
            if not row or row['redeemed_by'] or row['revoked_at'] or row['legacy_expired']:
                raise HTTPException(409,'Показати можна лише невикористаний чинний код')
            if not row['encrypted_code']:
                raise HTTPException(409,'Старий код збережено лише як відбиток. Скористайтеся заміною втраченого коду в картці учня')
            try:
                secret=code_cipher(settings).decrypt(row['encrypted_code'].encode('ascii')).decode('ascii')
                if not secrets.compare_digest(code_digest(settings,secret),row['digest']):
                    raise InvalidToken
            except (InvalidToken,UnicodeError):
                raise HTTPException(503,'Не вдалося розшифрувати код. Перевірте ключ шифрування') from None
            student_audit(conn,'code_viewed',actor['id'],row['student_number'],object_id=code_id)
        response.headers['Cache-Control']='no-store'
        return {'items':[{'number':row['student_number'],'code':secret,'full_name':row['full_name']}]}

    @router.delete('/admin/codes/{code_id}')
    def revoke_code(code_id:UUID,request:Request,store=Depends(learning)):
        actor=admin(request,store,write=True,recent=True)
        with store.pool.connection() as conn,conn.transaction():
            lock_member(conn,request,actor,admin=True,recent=True)
            row=conn.execute('''UPDATE school_activation_code SET revoked_at=now()
                WHERE id=%s AND redeemed_by IS NULL AND revoked_at IS NULL AND NOT legacy_expired RETURNING id,student_number''',
                (code_id,)).fetchone()
            if not row:
                raise HTTPException(409,'Відкликати можна лише доступний код')
            student_audit(conn,'code_revoked',actor['id'],row['student_number'],object_id=code_id)
        return {'revoked':True}

    @router.get('/admin/three-devices')
    def three_devices(request:Request,q:str=Query(default='',max_length=254),
                      offset:int=Query(default=0,ge=0),store=Depends(learning)):
        admin(request,store)
        criteria,args=school_search(q.strip().lower())
        with store.pool.connection() as conn:
            rows=conn.execute(f'''WITH trusted AS (
                SELECT d.account_id,max(d.last_seen_at) AS last_seen_at,
                       max(d.trusted_since) AS third_at
                FROM trusted_account_device d GROUP BY d.account_id HAVING count(*)=3
            ), overview AS (
                SELECT t.*,s.number,s.full_name,i.subject AS email,
                    coalesce(t.third_at,e.created_at) AS connected_at
                FROM trusted t LEFT JOIN school_student s ON s.account_id=t.account_id
                LEFT JOIN account_identity i ON i.account_id=t.account_id AND i.provider='email'
                LEFT JOIN LATERAL (SELECT max(ev.created_at) AS created_at
                    FROM account_admin_event ev JOIN account_device d ON d.id=ev.device_id
                    WHERE d.account_id=t.account_id) e ON true
            ) SELECT number,account_id,full_name,email,connected_at,last_seen_at,3 AS device_count
              FROM overview WHERE {criteria} ORDER BY connected_at DESC NULLS LAST,account_id LIMIT %s OFFSET %s''',
              (*args,PAGE_SIZE+1,offset)).fetchall()
        return {'items':rows[:PAGE_SIZE],'has_more':len(rows)>PAGE_SIZE}

    @router.get('/admin/users/{account_id}/devices')
    def devices_for_user(account_id:UUID,request:Request,response:Response,store=Depends(learning)):
        actor=admin(request,store)
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            result=user_devices(conn,account_id,actor)
        response.headers['Cache-Control']='no-store'
        return result

    @router.post('/admin/users/{account_id}/devices/end-sessions')
    def end_sessions(account_id:UUID,body:EndSessions,request:Request,response:Response,store=Depends(learning)):
        actor=admin(request,store,write=True)
        with store.pool.connection() as conn,conn.transaction():
            result=end_user_sessions(conn,request,actor,account_id,body)
        response.headers['Cache-Control']='no-store'
        return result

    @router.post('/admin/device-actions/preview')
    def preview_devices(body:PreviewRequest,request:Request,store=Depends(learning)):
        actor=admin(request,store,write=True)
        with store.pool.connection() as conn,conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            result=preview(conn,settings,actor,body)
        return result

    @router.post('/admin/device-actions/execute')
    def execute_devices(body:ExecuteRequest,request:Request,store=Depends(learning)):
        actor=admin(request,store,write=True,recent=True)
        with store.pool.connection() as conn,conn.transaction():
            return execute(conn,settings,request,actor,body)

    @router.get('/admin/audit')
    def journal(request:Request,offset:int=Query(default=0,ge=0),store=Depends(learning)):
        admin(request,store)
        with store.pool.connection() as conn:
            rows=conn.execute('''SELECT l.id,l.action,l.created_at,l.target_id,l.reason,l.affected_accounts,l.affected_devices,l.details,
                coalesce(l.student_number,s.number) AS number,coalesce(l.actor_email,e.subject,a.login) AS actor
                FROM account_audit l LEFT JOIN learner_account a ON a.id=l.actor_id
                LEFT JOIN account_identity e ON e.account_id=a.id AND e.provider='email'
                LEFT JOIN school_student s ON s.account_id=l.target_id
                ORDER BY l.id DESC LIMIT %s OFFSET %s''',(PAGE_SIZE+1,offset)).fetchall()
        return {'items':rows[:PAGE_SIZE],'has_more':len(rows)>PAGE_SIZE}

    from .school_access_actions import install_access_actions
    install_access_actions(router,learning,settings,member)
