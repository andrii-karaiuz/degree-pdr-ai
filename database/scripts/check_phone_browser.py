"""Chrome + production UI + isolated PostgreSQL, with the Twilio HTTP boundary stubbed."""
import json
import re
import socket
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.parse import parse_qs
from uuid import uuid4

import uvicorn
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect, sync_playwright
from pydantic import SecretStr

from check_accounts_browser import CHROME, ROOT, PASSWORD, state
from check_cabinet_browser import api, answers
from author_notes_isolated import connect, settings, DATABASE
from category_postgres_importer import apply_migrations
from backend.app.account_providers import deliver as real_deliver
from backend.app.main import create_app

OUT=ROOT/'database/generated/phone-verification-checks'


def isolated_client_headers():
    suffix=uuid4().int
    return {'X-Forwarded-For':f'198.18.{suffix%256}.{suffix//256%256}'}


@contextmanager
def site(sms):
    mail={}
    messages=[]
    with connect(write=True) as c:
        assert c.info.dbname==DATABASE
        apply_migrations(c)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0))
        origin='http://127.0.0.1:'+str(listener.getsockname()[1])
        config=settings().model_copy(update={
            'accounts_enabled':True,'public_origin':origin,'allowed_origins':[origin],
            'auth_secret':SecretStr('isolated-phone-'+'a'*40),
            'school_code_secret':SecretStr('isolated-phone-'+'b'*40),
            'school_code_encryption_key':SecretStr('cHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHA='),
            'smtp_host':'mail.test.invalid','smtp_from':'no-reply@test.invalid','google_client_id':'',
            'sms_sid':'AC'+'a'*32 if sms else '', 'sms_token':SecretStr('isolated-only'),
            'sms_from':'+12025550199','admin_alert_email':'',
        })
        app=create_app(config)
        app.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True))
        server=uvicorn.Server(uvicorn.Config(app,log_level='warning',access_log=False))

        @contextmanager
        def twilio(request,timeout):
            assert request.full_url=='https://api.twilio.com/2010-04-01/Accounts/'+config.sms_sid+'/Messages.json'
            data=parse_qs(request.data.decode())
            target=data['To'][0]
            assert re.fullmatch(r'\+38068[0-9]{7}',target)
            code=re.search(r'([0-9]{8})',data['Body'][0]).group(1)
            messages.append({'to':target,'code':code})
            class Created:status=201
            yield Created()

        def deliver(config,channel,address,code):
            if channel=='email':
                assert address.endswith('@test.invalid')
                mail[address]=code
            else:
                real_deliver(config,channel,address,code)

        with patch('backend.app.account_providers.deliver',side_effect=deliver),patch('backend.app.account_providers.urlopen',side_effect=twilio):
            thread=Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started:break
                    time.sleep(.05)
                assert server.started
                yield origin,mail,messages
            finally:
                server.should_exit=True
                thread.join(10)


def labelled(page,label):
    return page.get_by_label(re.compile('^'+re.escape(label)+r'(?: \*)?$'))


def signup(page,origin,mail,width):
    email='phone-'+uuid4().hex+'@test.invalid'
    page.goto(origin+'/?auth=register#parameters/profile')
    labelled(page,'Ім’я').fill('Марія')
    labelled(page,'Прізвище').fill('Коваль')
    labelled(page,'Email').fill(email)
    labelled(page,'Пароль').fill(PASSWORD)
    labelled(page,'Повторіть пароль').fill(PASSWORD)
    card=page.get_by_role('region',name='Для учнів автошколи')
    expect(card.get_by_label('Код автошколи',exact=True)).to_be_empty()
    expect(card).to_contain_text('Вже навчаєтеся в нашій автошколі?')
    expect(card).to_contain_text('Немає коду? Його можна активувати пізніше в кабінеті.')
    expect(card.get_by_label('Код автошколи',exact=True)).not_to_have_attribute('required','')
    card.screenshot(path=str(OUT/('school-code-'+str(width)+'.png')))
    page.get_by_role('checkbox',name=re.compile('^Погоджуюся з умовами')).check()
    page.get_by_role('button',name='Надіслати код',exact=True).click()
    expect(labelled(page,'Код підтвердження')).to_be_visible()
    labelled(page,'Код підтвердження').fill(mail[email])
    page.get_by_role('button',name='Підтвердити код',exact=True).click()
    expect(page.get_by_role('region',name='Особисті дані')).to_be_visible()
    page.goto(origin+'/#parameters/profile')
    expect(page.get_by_role('region',name='Особисті дані')).to_be_visible()
    return email,state(page.context,origin)['account']['id']


def account(context,origin):return state(context,origin)['account']


def trust(identity):
    with connect() as c:
        return c.execute('SELECT id,device_sha256,slot,trusted_since FROM account_device WHERE account_id=%s ORDER BY id',(identity,)).fetchall()


def no_overflow(page):
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),page.viewport_size


def capture_phone(page, name, width):
    page.evaluate('document.activeElement?.blur()')
    page.screenshot(path=str(OUT/f'phone-{name}-{width}.png'),full_page=True,scale='css')


def confirm_phone(page,number,messages):
    profile=page.get_by_role('region',name='Особисті дані')
    labelled(profile,'Номер телефону').fill(number)
    before=len(messages)
    profile.get_by_role('button',name='Підтвердити номер',exact=True).click()
    identity=page.get_by_role('region',name='Підтвердження особи')
    # The existing identity confirmation remains required by the backend.
    if identity.is_visible():
        labelled(identity,'Поточний пароль').fill(PASSWORD)
        identity.get_by_role('button',name='Підтвердити особу',exact=True).click()
    expect(profile.get_by_label('SMS-код',exact=True)).to_be_visible()
    assert len(messages)==before+1
    assert messages[-1]['to']==number
    return profile,messages[-1]['code']


def login(page,origin,number):
    page.goto(origin+'/?auth=password#parameters/profile')
    labelled(page,'Email або номер телефону').fill(number)
    labelled(page,'Пароль').fill(PASSWORD)
    with page.expect_response(lambda response:response.url.endswith('/api/account/login')) as response:
        page.get_by_role('button',name='Увійти',exact=True).click()
    assert response.value.ok,response.value.text()
    expect(page.get_by_role('region',name='Особисті дані')).to_be_visible()


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    report={'database':DATABASE,'real_user_writes':0,'live_sms_sent':0,'scenarios':[]}
    errors=[]
    with sync_playwright() as p,site(True) as (origin,mail,messages):
        browser=p.chromium.launch(executable_path=CHROME,headless=True)
        report['chrome']=browser.version
        for width in (1440,390):
            options={'viewport':{'width':1440,'height':1000}} if width==1440 else {
                **p.devices['Pixel 7'],'viewport':{'width':390,'height':844}}
            context=browser.new_context(**options,permissions=['clipboard-read','clipboard-write'],
                                        extra_http_headers=isolated_client_headers())
            context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
            page=context.new_page()
            page.on('pageerror',lambda error:errors.append(str(error)))
            email,identity=signup(page,origin,mail,width)
            api(context,origin,'/api/me/preferences',{'categories':['B']},method='patch')
            with connect(write=True) as c:
                assert c.info.dbname==DATABASE
                c.execute("UPDATE learner_account SET school_access=true,school_until=now()+interval '30 days' WHERE id=%s",(identity,))
                ids=[r['id'] for r in c.execute("SELECT id FROM practice_question WHERE source_key IN ('1:1','1:2') ORDER BY id")]
            answers(context,origin,ids)
            page.reload()
            stats=context.request.get(origin+'/api/me/statistics?categories=B').json()
            pro=account(context,origin)['school_until']
            devices=trust(identity)
            profile=page.get_by_role('region',name='Особисті дані')
            phone=labelled(profile,'Номер телефону')
            expect(profile.locator('.account-phone-prefix')).to_have_text('+380')
            for raw in ('+380681953488','380681953488','0681953488','+38 (068) 195-34-88'):
                phone.fill(raw)
                profile.get_by_role('button',name='Зберегти особисті дані').click()
                expect(profile.get_by_role('status')).to_have_text('Особисті дані збережено.')
                expect(phone).to_have_value('681953488')
                expect(phone).not_to_have_attribute('aria-invalid','true')
                assert account(context,origin)['phone']=='+380681953488'
                assert not account(context,origin)['phone_verified']
                expect(profile.get_by_text('Підтверджено',exact=True)).to_have_count(0)
            # Exercise a real clipboard paste with spaces and parentheses.
            page.evaluate("navigator.clipboard.writeText('+38 (068) 195 34 88')")
            phone.fill('');phone.focus();page.keyboard.press('Control+V')
            expect(phone).to_have_value('681953488')
            profile.get_by_role('button',name='Зберегти особисті дані').click()
            expect(phone).to_have_value('681953488')
            for invalid in ('0441234567','+38068195348','+38068abc3488'):
                phone.fill(invalid)
                phone.press('Tab')
                expect(profile.get_by_role('alert')).to_be_visible()
                expect(phone).to_have_attribute('aria-invalid','true')
                assert account(context,origin)['phone']=='+380681953488'
            old='+38068'+f'{uuid4().int%10_000_000:07d}'
            profile,code=confirm_phone(page,old,messages)
            expect(profile.get_by_text('Підтверджено',exact=True)).to_have_count(0)
            labelled(profile,'SMS-код').fill(f'{(int(code)+1)%100000000:08d}')
            profile.get_by_role('button',name='Підтвердити SMS-код').click()
            expect(profile.get_by_role('alert')).to_contain_text('Код неправильний')
            assert not account(context,origin)['phone_verified']
            labelled(profile,'SMS-код').fill(code)
            profile.get_by_role('button',name='Підтвердити SMS-код').click()
            expect(profile.get_by_text('Підтверджено',exact=True)).to_be_visible()
            assert account(context,origin)['phone']==old
            new='+38068'+f'{uuid4().int%10_000_000:07d}'
            profile,code=confirm_phone(page,new,messages)
            assert account(context,origin)['phone']==old
            expect(profile).to_contain_text('Новий номер не підтверджено. Чинний номер: '+old)
            expect(profile.get_by_text('Підтверджено',exact=True)).to_have_count(0)
            capture_phone(page,'pending',width)
            labelled(profile,'SMS-код').fill(code)
            profile.get_by_role('button',name='Підтвердити SMS-код').click()
            expect(profile.get_by_text('Підтверджено',exact=True)).to_be_visible()
            assert account(context,origin)['phone']==new
            capture_phone(page,'verified',width)
            no_overflow(page)
            # Preserve the actual browser's trusted device while checking all login formats.
            for destination in (new,new[1:],new[3:],email):
                api(context,origin,'/api/account/logout')
                login(page,origin,destination)
                current=account(context,origin)
                assert current['id']==identity and current['school_access'] and current['school_until']==pro
                assert context.request.get(origin+'/api/me/statistics?categories=B').json()==stats
                assert trust(identity)==devices
            report['scenarios'].append({'width':width,'normalization':True,'clipboard_paste':True,
                'invalid_mobile_rejected':True,'real_twilio_adapter_stubbed_at_http':True,'wrong_sms_rejected':True,
                'old_number_until_new_sms':True,'phone_password_login':True,'email_password_login':True,
                'id_progress_pro_trusted_devices_preserved':True,'no_horizontal_overflow':True})
            context.close()
        report['sms_adapter_requests']=len(messages)
        browser.close()
    with sync_playwright() as p,site(False) as (origin,mail,messages):
        browser=p.chromium.launch(executable_path=CHROME,headless=True)
        for width in (320,390,1440):
            context=browser.new_context(viewport={'width':width,'height':900},is_mobile=width<500,has_touch=width<500,
                                        extra_http_headers=isolated_client_headers())
            context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
            page=context.new_page()
            page.on('pageerror',lambda error:errors.append(str(error)))
            _,identity=signup(page,origin,mail,width)
            profile=page.get_by_role('region',name='Особисті дані')
            labelled(profile,'Номер телефону').fill('068 195 34 88')
            profile.get_by_role('button',name='Зберегти особисті дані').click()
            expect(profile.get_by_role('status')).to_have_text('Особисті дані збережено.')
            expect(profile.get_by_role('button',name='Підтвердити номер')).to_be_disabled()
            expect(profile).to_contain_text('SMS-провайдер не налаштований')
            expect(profile.get_by_text('Підтверджено',exact=True)).to_have_count(0)
            assert not account(context,origin)['phone_verified'] and not messages
            no_overflow(page)
            capture_phone(page,'unavailable',width)
            report['scenarios'].append({'width':width,'sms_unconfigured_shown':True,'draft_saved_unverified':True})
            context.close()
        browser.close()
    assert not errors,errors
    report['page_errors']=errors
    (OUT/'chrome-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=True))


if __name__=='__main__':run()
