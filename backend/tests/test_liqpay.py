"""Payment contract tests. Signed fixtures stay local; all learner writes roll back."""
import base64
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
from types import SimpleNamespace
import unittest
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.app.account_routes import build_router, claim_guest
from backend.app.accounts import DEVICE_COOKIE, SESSION_COOKIE, digest, start_device
from backend.app.identity import csrf_value
from backend.app.liqpay import merchant_ready
from backend.app.school_account_access import account_activations

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'database/scripts'))
from author_notes_isolated import connect, settings
from category_postgres_importer import apply_migrations


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Isolated PostgreSQL only')
class PaymentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with connect(write=True) as db:
            apply_migrations(db)

    def setUp(self):
        self.db=self.enterContext(connect(write=True))
        self.enterContext(self.db.transaction(force_rollback=True))
        self.config=settings().model_copy(update={
            'accounts_enabled':True, 'public_origin':'https://payments.example.test',
            'liqpay_mode':'sandbox','liqpay_checkout_enabled':True,
            'liqpay_public_key':'sandbox_'+secrets.token_hex(12),
            'liqpay_private_key':SecretStr('sandbox_'+secrets.token_hex(24))})
        store=SimpleNamespace(accounts_enabled=True,pool=SimpleNamespace(connection=lambda:nullcontext(self.db)))
        app=FastAPI()
        app.include_router(build_router(lambda:store,self.config))
        self.client=self.enterContext(TestClient(app))
        self.owner=uuid4()
        self.db.execute("""INSERT INTO anonymous_profile(id,token_sha256,expires_at)
            VALUES (%s,%s,now()+interval '1 hour')""",(self.owner,digest(str(self.owner))))
        claim_guest(self.db,self.owner,is_test=True)
        device=secrets.token_urlsafe(32)
        token=start_device(self.db,self.owner,device,'payment test')
        self.client.cookies.update({DEVICE_COOKIE:device,SESSION_COOKIE:token})
        self.csrf={'X-CSRF-Token':csrf_value(token)}

    def checkout(self):
        return self.client.post('/api/account/payment',headers=self.csrf)

    def order(self):
        response=self.checkout()
        self.assertEqual(response.status_code,200,response.text)
        signed=response.json()
        self.assertEqual(signed['signature'],self.sign(signed['data']))
        return json.loads(base64.b64decode(signed['data']))

    def sign(self,data):
        secret=self.config.liqpay_private_key.get_secret_value()
        return base64.b64encode(hashlib.sha3_256((secret+data+secret).encode()).digest()).decode()

    def notify(self,order,status='success',bad_signature=False,**changes):
        message={**order,'status':status,'payment_id':412,**changes}
        data=base64.b64encode(json.dumps(message).encode()).decode()
        return self.client.post('/api/account/payment/callback',data={
            'data':data,'signature':'invalid' if bad_signature else self.sign(data)})

    def test_checkout_and_asynchronous_success(self):
        order=self.order()
        self.assertEqual((order['amount'],order['currency'],order['action'],order['version']),(648,'UAH','pay',7))
        self.assertEqual(self.order()['order_id'],order['order_id'])
        self.assertFalse(self.client.get('/api/account/payment').json()['active'])
        self.assertEqual(self.notify(order,'processing').status_code,200)
        self.assertEqual(self.checkout().status_code,409)
        self.assertEqual(self.client.get('/api/account/payment').json()['state'],'pending')
        for status in ('success','success','failure','processing'):
            self.assertEqual(self.notify(order,status).status_code,200)
        self.assertTrue(self.client.get('/api/account').json()['school_access'])
        self.assertIsNone(self.client.get('/api/account').json()['school_until'])
        self.assertEqual(self.checkout().status_code,409)
        logs=self.db.execute("SELECT details,target_id FROM account_audit WHERE action='liqpay_paid' AND object_id=%s",
                             (order['order_id'],)).fetchall()
        self.assertEqual(len(logs),1)
        self.assertEqual(logs[0]['target_id'],self.owner)
        self.assertEqual(logs[0]['details']['amount'],648)
        self.assertEqual(logs[0]['details']['order_id'],order['order_id'])
        self.db.execute('UPDATE learner_account SET school_access=false WHERE id=%s',(self.owner,))
        self.assertEqual(self.notify(order).status_code,200)
        self.assertFalse(self.client.get('/api/account').json()['school_access'])
        self.assertEqual(self.notify(self.order()).status_code,409)  # payment ID already used

    def test_failure_and_validation(self):
        order=self.order()
        self.assertEqual(self.notify(order,bad_signature=True).status_code,403)
        for changes in ({'amount':'648.01'},{'currency':'USD'},{'action':'subscribe'},
                        {'public_key':'different'},{'payment_id':0}):
            with self.subTest(changes=changes):
                self.assertEqual(self.notify(order,**changes).status_code,422)
        self.assertEqual(self.notify(order,order_id=str(uuid4())).status_code,404)
        self.assertEqual(self.notify(order,'failure').status_code,200)
        self.assertEqual(self.client.get('/api/account/payment').json()['state'],'failed')
        self.assertNotEqual(order['order_id'],self.order()['order_id'])
        self.assertFalse(self.client.get('/api/account').json()['school_access'])

    def test_admin_user_views_show_paid_pro_without_a_code(self):
        order=self.order()
        self.assertEqual(self.notify(order).status_code,200)
        administrator=uuid4()
        self.db.execute("""INSERT INTO anonymous_profile(id,token_sha256,expires_at)
            VALUES (%s,%s,now()+interval '1 hour')""",(administrator,digest(str(administrator))))
        claim_guest(self.db,administrator,is_test=True)
        self.db.execute("UPDATE learner_account SET role='admin' WHERE id=%s",(administrator,))
        device=secrets.token_urlsafe(32)
        token=start_device(self.db,administrator,device,'payment admin test')
        self.client.cookies.update({DEVICE_COOKIE:device,SESSION_COOKIE:token})
        detail=self.client.get(f'/api/account/admin/users/{self.owner}')
        self.assertEqual(detail.status_code,200,detail.text)
        row=detail.json()
        self.assertEqual(row['access'],'pro')
        self.assertEqual(row['pro_codes'],[])
        activation=row['pro_activation']
        self.assertEqual(activation['method'],'liqpay')
        self.assertIsNotNone(activation['activated_at'])
        self.assertIsNone(activation['code'])
        latest=account_activations(self.db,[self.owner],self.config,administrator,latest_only=True)
        self.assertEqual(latest[self.owner][0]['method'],'liqpay')
        self.assertIsNone(latest[self.owner][0]['code'])

    def test_readiness_owner_and_sales_switch(self):
        self.assertEqual(self.client.post('/api/account/payment').status_code,403)
        self.db.execute('UPDATE learner_account SET is_test=false WHERE id=%s',(self.owner,))
        self.assertEqual(self.checkout().status_code,403)
        self.db.execute('UPDATE learner_account SET is_test=true WHERE id=%s',(self.owner,))
        order=self.order()
        self.config.liqpay_checkout_enabled=False
        self.assertEqual(self.checkout().status_code,503)
        self.assertEqual(self.notify(order).status_code,200)
        self.config.liqpay_mode='live'
        self.assertFalse(merchant_ready(self.config))
        self.config.liqpay_private_key=None
        self.assertFalse(self.client.get('/api/account/payment').json()['enabled'])
