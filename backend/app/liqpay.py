"""One-time LiqPay Checkout for account-owned, permanent school access."""
import base64
import hashlib
import hmac
import json
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Request
from psycopg.errors import UniqueViolation

from .account_admin import student_audit
from .accounts import lock_member, research_access

AMOUNT = 648
CURRENCY = 'UAH'


def merchant_ready(settings):
    origin = urlsplit(settings.public_origin)
    if (settings.liqpay_mode == 'off' or not settings.liqpay_private_key or not settings.liqpay_public_key
            or origin.scheme != 'https' or not origin.hostname or origin.username or origin.password
            or origin.query or origin.fragment or origin.path not in ('', '/')):
        return False
    secret = settings.liqpay_private_key.get_secret_value()
    sandbox = settings.liqpay_mode == 'sandbox'
    return bool(secret and settings.liqpay_public_key.startswith('sandbox_') == sandbox
                and secret.startswith('sandbox_') == sandbox)


def signature(data, settings):
    secret = settings.liqpay_private_key.get_secret_value().encode()
    return base64.b64encode(hashlib.sha3_256(secret + data.encode('ascii') + secret).digest()).decode()


async def callback_fields(request: Request):
    if request.headers.get('content-type','').split(';')[0].lower() != 'application/x-www-form-urlencoded':
        raise HTTPException(415, 'Очікується форма LiqPay')
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 65536:
            raise HTTPException(413, 'Завеликий callback')
        body.extend(chunk)
    try:
        fields = parse_qs(body.decode('ascii'), strict_parsing=True, max_num_fields=2)
        if set(fields) != {'data','signature'} or any(len(v) != 1 or not v[0].isascii() for v in fields.values()):
            raise ValueError()
        return fields['data'][0], fields['signature'][0]
    except ValueError:
        raise HTTPException(400, 'Некоректна форма LiqPay')


def install_payment_routes(router, learning, settings, member):
    def allowed(conn, account_id):
        return settings.liqpay_mode == 'live' or conn.execute(
            'SELECT is_test FROM learner_account WHERE id=%s', (account_id,)).fetchone()['is_test']

    def latest(conn, account_id):
        return conn.execute('''SELECT id,state FROM liqpay_pro_order
            WHERE account_id=%s AND mode=%s AND merchant=%s ORDER BY created_at DESC LIMIT 1''',
            (account_id, settings.liqpay_mode, settings.liqpay_public_key)).fetchone()

    @router.get('/payment')
    def payment(request: Request, store=Depends(learning)):
        actor = member(request, store)
        active = actor['school_access'] or actor['role'] == 'admin'
        enabled = False
        order = None
        if merchant_ready(settings) and not research_access(actor,getattr(store,'research_account_ids',())):
            with store.pool.connection() as conn:
                if allowed(conn, actor['id']):
                    order = latest(conn, actor['id'])
                    enabled = settings.liqpay_checkout_enabled and not active
        return {'enabled':enabled, 'active':active, 'state':order['state'] if order else None,
                'sandbox':settings.liqpay_mode == 'sandbox' and enabled}

    @router.post('/payment')
    def checkout(request: Request, store=Depends(learning)):
        actor = member(request, store, write=True)
        if not merchant_ready(settings) or not settings.liqpay_checkout_enabled:
            raise HTTPException(503, 'Онлайн-оплата поки недоступна')
        with store.pool.connection() as conn, conn.transaction():
            current = lock_member(conn, request, actor)
            if research_access(current,getattr(store,'research_account_ids',())):
                raise HTTPException(409, 'Навчальні функції доступні за дослідницьким дозволом')
            if current['role'] == 'admin' or current['school_access']:
                raise HTTPException(409, 'Доступ PRO уже активний')
            if not allowed(conn, actor['id']):
                raise HTTPException(403, 'Тестова оплата доступна лише для тестових акаунтів')
            order = latest(conn, actor['id'])
            if order and order['state'] == 'pending':
                raise HTTPException(409, 'Очікуємо підтвердження платежу')
            if not order or order['state'] != 'created':
                order = conn.execute('''INSERT INTO liqpay_pro_order
                    (id,account_id,mode,merchant,amount,currency,state) VALUES (%s,%s,%s,%s,%s,%s,'created')
                    RETURNING id''', (uuid4(),actor['id'],settings.liqpay_mode,settings.liqpay_public_key,
                    AMOUNT,CURRENCY)).fetchone()
        origin = settings.public_origin.rstrip('/')
        params = {'version':7, 'public_key':settings.liqpay_public_key, 'action':'pay', 'amount':AMOUNT,
                  'currency':CURRENCY, 'order_id':str(order['id']), 'description':'Одноразовий доступ PRO',
                  'server_url':origin+'/api/account/payment/callback', 'result_url':origin+'/#parameters'}
        data = base64.b64encode(json.dumps(params,ensure_ascii=False).encode()).decode()
        return {'data':data, 'signature':signature(data,settings)}

    @router.post('/payment/callback')
    def callback(fields=Depends(callback_fields), store=Depends(learning)):
        if not merchant_ready(settings):
            raise HTTPException(503, 'LiqPay не налаштовано')
        data, supplied = fields
        if not hmac.compare_digest(signature(data, settings), supplied):
            raise HTTPException(403, 'Невірний підпис LiqPay')
        try:
            message = json.loads(base64.b64decode(data,validate=True), parse_float=Decimal)
            order_id = UUID(message['order_id'])
            amount = Decimal(str(message['amount']))
            status = message['status']
            if not amount.is_finite() or not isinstance(status,str) or not status:
                raise ValueError()
        except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation):
            raise HTTPException(400, 'Некоректні параметри платежу')
        if message.get('public_key') != settings.liqpay_public_key or message.get('action') != 'pay':
            raise HTTPException(422, 'Параметри продавця або операції не збігаються')
        with store.pool.connection() as conn, conn.transaction():
            owner = conn.execute('SELECT account_id FROM liqpay_pro_order WHERE id=%s',(order_id,)).fetchone()
            if not owner:
                raise HTTPException(404, 'Замовлення не знайдено')
            account_id = owner['account_id']
            # Checkout, callbacks and manual activation all lock the account first.
            account = conn.execute('SELECT deleted_at,is_test FROM learner_account WHERE id=%s FOR UPDATE',
                                   (account_id,)).fetchone()
            order = conn.execute('SELECT * FROM liqpay_pro_order WHERE id=%s FOR UPDATE',(order_id,)).fetchone()
            if (order['merchant'] != message['public_key'] or order['mode'] != settings.liqpay_mode
                    or order['amount'] != amount or order['currency'] != message.get('currency')):
                raise HTTPException(422, 'Параметри платежу не збігаються із замовленням')
            success = status == 'success' or (order['mode'] == 'sandbox' and status == 'sandbox')
            if success:
                raw_id = str(message.get('payment_id',''))
                if not raw_id.isascii() or not raw_id.isdecimal() or len(raw_id)>19 or not 0<int(raw_id)<2**63:
                    raise HTTPException(422, 'Некоректний ідентифікатор платежу')
                payment_id = int(raw_id)
                if order['paid_at']:
                    if order['payment_id'] != payment_id:
                        raise HTTPException(409, 'Інший платіж для зарахованого замовлення')
                    return {'accepted':True}
                if order['state'] in ('failed','reversed'):
                    raise HTTPException(409, 'Конфлікт фінальних статусів платежу')
                try:
                    conn.execute("""UPDATE liqpay_pro_order SET state='paid',payment_id=%s,paid_at=now()
                        WHERE id=%s""",(payment_id,order_id))
                except UniqueViolation:
                    raise HTTPException(409, 'Платіж уже прив’язаний до іншого замовлення')
                if account['deleted_at'] is None and (order['mode']=='live' or account['is_test']):
                    conn.execute('UPDATE learner_account SET school_access=true,school_until=NULL WHERE id=%s',
                                 (account_id,))
                student_audit(conn,'liqpay_paid',account_id,None,account_id,object_id=order_id,
                              details={'order_id':str(order_id),'amount':AMOUNT,'currency':CURRENCY,
                                       'mode':order['mode'],'account_id':str(account_id)})
            elif status == 'reversed':
                conn.execute("UPDATE liqpay_pro_order SET state='reversed' WHERE id=%s",(order_id,))
            elif order['state'] in ('created','pending'):
                state = 'failed' if status in ('error','failure','expired') else 'pending'
                conn.execute('UPDATE liqpay_pro_order SET state=%s WHERE id=%s',(state,order_id))
        return {'accepted':True}
