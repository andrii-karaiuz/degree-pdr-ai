"""Run Chrome account checks with a disposable database and an optional local Vite frontend."""
import argparse
import csv
import io
import json
import re
import socket
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import quote, urlsplit
from urllib.request import urlopen

import uvicorn
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect, sync_playwright
from pydantic import SecretStr

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from backend.app.main import create_app
from author_notes_isolated import connect, settings, DATABASE
from category_postgres_importer import apply_migrations
from manage_account_admin import update_role

CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
OUT = ROOT/'database/generated/account-checks'
PASSWORD = 'Strong synthetic browser password 1'
LOCAL = 'http://127.0.0.1:5173'


def prepare(api_origin, browser_origin, smtp_port=None):
    with connect(write=True) as conn:
        assert conn.info.dbname == DATABASE
        apply_migrations(conn)
    config = settings().model_copy(update={
        'accounts_enabled':True, 'school_code_encryption_key':SecretStr('cHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHA='), 'public_origin':browser_origin, 'allowed_origins':[api_origin,browser_origin],
        'auth_secret':SecretStr('isolated-otp-'+'a'*40),
        'school_code_secret':SecretStr('isolated-activation-'+'b'*40),
        'smtp_host':'127.0.0.1' if smtp_port else 'mail.test.invalid', 'smtp_from':'no-reply@test.invalid',
        'smtp_port':smtp_port or 587, 'smtp_local_test':bool(smtp_port),
        'admin_alert_email':'', 'google_client_id':'', 'sms_sid':'',
    })
    app = create_app(config)
    if api_origin == browser_origin:
        assert (ROOT/'frontend/dist/index.html').is_file(), 'Run the frontend production build first'
        app.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True))
    return uvicorn.Server(uvicorn.Config(app, log_level='warning', access_log=False))


def state(context,origin):
    response=context.request.get(origin+'/api/session')
    assert response.ok,response.text()
    return response.json()


def bootstrap(context,origin):
    session=state(context,origin)
    headers={'X-CSRF-Token':session['csrf_token']}
    result=context.request.patch(origin+'/api/me/preferences',headers=headers,data={'categories':['B'], 'auto_advance':False})
    assert result.ok,result.text()
    result=context.request.put(origin+'/api/bookmarks/1004',headers=headers)
    assert result.ok,result.text()


def account_panel(page):
    return page.locator('.account-settings')


def check_secret_toggle(panel,label,value,secret='пароль'):
    field=panel.get_by_label(label,exact=True)
    field.fill(value)
    expect(field).to_have_attribute('type','password')
    panel.get_by_role('button',name='Показати '+secret,exact=True).click()
    expect(field).to_have_attribute('type','text')
    expect(field).to_have_value(value)
    panel.get_by_role('button',name='Приховати '+secret,exact=True).click()
    expect(field).to_have_attribute('type','password')


def mailpit_code(port,address):
    assert address.endswith('@test.invalid')
    base=f'http://127.0.0.1:{port}/api/v1'
    with urlopen(base+'/messages',timeout=5) as response:
        matches=[item for item in json.load(response)['messages']
                 if any(recipient['Address']==address for recipient in item['To'])]
    assert len(matches)==1,'Expected one Mailpit message for the synthetic recipient'
    with urlopen(base+'/message/'+quote(matches[0]['ID'],safe=''),timeout=5) as response:
        message=json.load(response)
    match=re.search(r'Код підтвердження ПДР: ([0-9]{8})\.',message['Text'])
    assert match,'The Mailpit message did not contain a verification code'
    return match.group(1)


def registration(page,origin,api_origin,address,read_code):
    page.goto(origin+'/#parameters')
    panel=account_panel(page)
    panel.get_by_role('button',name='Зареєструватися',exact=True).click()
    page.get_by_label('Ім’я',exact=True).fill('Тестовий')
    page.get_by_label('Прізвище',exact=True).fill('Учень')
    page.get_by_label('Email',exact=True).fill(address)
    password=panel.get_by_label('Пароль',exact=True)
    send=panel.get_by_role('button',name='Надіслати код',exact=True)
    expect(send).to_be_disabled()
    password.fill('Twelve letters')
    expect(panel.locator('.account-password-requirements li[data-met="true"]')).to_have_count(1)
    expect(send).to_be_disabled()
    password.fill(PASSWORD)
    expect(panel.locator('.account-password-requirements li[data-met="true"]')).to_have_count(2)
    panel.get_by_label(re.compile('^Повторіть пароль')).fill(PASSWORD)
    panel.get_by_role('checkbox',name=re.compile('^Погоджуюся з умовами')).check()
    expect(send).to_be_enabled()
    check_secret_toggle(panel,'Пароль',PASSWORD)
    expect(panel.get_by_role('button',name='Закрити форму')).to_have_count(0)
    expect(panel.get_by_role('button',name='Маю резервний ключ')).to_have_count(0)
    challenge_url='**/api/account/challenge'
    def unavailable(route):
        route.fulfill(status=503,json={'detail':'Не вдалося доставити код. Спробуйте пізніше'})
    page.route(challenge_url,unavailable)
    try:
        send.click()
        expect(panel.get_by_role('alert')).to_contain_text('Не вдалося доставити код')
        expect(send).to_be_enabled()
    finally:
        page.unroute(challenge_url,unavailable)
    with page.expect_response(lambda response: response.url.endswith('/api/account/challenge')) as delivery:
        page.get_by_role('button',name='Надіслати код').click()
    assert delivery.value.ok,delivery.value.status
    assert set(delivery.value.request.post_data_json)=={'channel','purpose','destination','names','terms_version'}
    assert set(delivery.value.json())=={'id'}
    code=page.get_by_label('Код підтвердження')
    expect(code).to_be_visible()
    expected=read_code(address)
    code.fill(f'{(int(expected)+1)%100000000:08d}')
    with page.expect_response(lambda response: response.url.endswith('/challenge/verify')) as rejected:
        page.get_by_role('button',name='Підтвердити код').click()
    assert rejected.value.status==401
    expect(panel.get_by_role('alert')).to_contain_text('Код неправильний')
    assert state(page.context,api_origin)['account']['authenticated'] is False
    code.fill(expected)
    page.get_by_role('button',name='Підтвердити код').click()
    expect(panel.get_by_role('button',name='Вийти',exact=True)).to_be_visible()
    expect(panel.get_by_role('heading',name='Доступ PRO')).to_be_visible()
    expect(page.get_by_role('heading',name='Мій прогрес',exact=True)).to_have_count(1)
    return state(page.context,api_origin)['account']['id']


def login(page,origin,address,blocked=False):
    page.goto(origin+'/#parameters')
    header=page.get_by_role('banner')
    header.get_by_role('button',name='Увійти',exact=True).click()
    expect(page.get_by_role('heading',name='Вхід до акаунта')).to_be_visible()
    page.get_by_label('Email',exact=True).fill(address)
    panel=account_panel(page)
    expect(panel.get_by_role('button',name='Закрити форму')).to_have_count(0)
    check_secret_toggle(panel,'Пароль',PASSWORD)
    panel.get_by_role('button',name='Увійти',exact=True).click()
    if blocked:
        expect(page.get_by_role('alert').filter(has_text='3 пристрої')).to_be_visible()
    else:
        expect(account_panel(page).get_by_role('button',name='Вийти',exact=True)).to_be_visible()
        expect(header.get_by_role('button',name=re.compile(r'^Кабінет\.'))).to_be_visible()


def confirm(page,scope=None):
    check_secret_toggle(scope or account_panel(page),'Поточний пароль',PASSWORD)
    page.get_by_role('button',name='Підтвердити особу').click()
    expect(page.get_by_label('Поточний пароль')).to_have_count(0)


def check_guest_recovery(page,origin,email):
    page.goto(origin+'/#parameters')
    panel=account_panel(page)
    panel.get_by_role('button',name='Увійти',exact=True).click()
    panel.get_by_role('button',name='Відновити доступ',exact=True).click()
    expect(panel.get_by_role('heading',name='Відновлення доступу',exact=True)).to_be_visible()
    expect(panel.get_by_role('button',name='Закрити форму')).to_have_count(0)
    panel.get_by_role('button',name='Маю резервний ключ').click()
    check_secret_toggle(panel,'Ключ відновлення','a'*43,secret='ключ відновлення')
    panel.get_by_role('button',name='Відновити доступ за кодом').click()
    panel.get_by_label('Email',exact=True).fill(email)
    panel.get_by_role('button',name='Надіслати код').click()
    expect(panel.get_by_label('Код підтвердження')).to_be_visible()
    check_secret_toggle(panel,'Новий пароль',PASSWORD)
    expect(panel.locator('.account-password-requirements li[data-met="true"]')).to_have_count(2)
    panel.get_by_role('button',name='Повернутися до входу').click()
    expect(panel.get_by_role('heading',name='Вхід до акаунта')).to_be_visible()
    expect(panel.get_by_label('Пароль',exact=True)).to_have_value('')


def apply_device_action(page,scope,button,phrase,*,affected):
    scope.get_by_role('button',name='Попередній перегляд').click()
    preview=scope.locator('.admin-preview')
    expect(preview).to_contain_text(f'пристроїв {affected}.')
    confirm(page,preview.get_by_role('region',name='Підтвердження особи'))
    action=preview.get_by_role('button',name=button,exact=True)
    expect(action).to_be_disabled()
    preview.get_by_label('Причина').fill('Перевірка у Chrome')
    preview.get_by_label('Перевірочна фраза').fill(phrase)
    with page.expect_response(lambda response: response.url.endswith('/device-actions/execute')) as applied:
        action.click()
    assert applied.value.ok,applied.value.text()
    assert applied.value.json()['affected_devices']==affected
    expect(scope.get_by_role('status')).to_contain_text('Готово')


def answer_and_open(page,origin,source_key,*,paid):
    page.goto(origin+'/#question/'+source_key,wait_until='domcontentloaded')
    expect(page.locator('[data-screen="quiz"]')).to_be_visible()
    explanation=page.get_by_role('button',name='Пояснення',exact=True)
    expect(explanation).to_be_disabled()
    page.locator('.answer-option').first.click()
    expect(explanation).to_be_enabled()
    with page.expect_response(lambda response: response.url.endswith('/explanation')) as info:
        explanation.click()
    assert info.value.status==(200 if paid else 403), info.value.text()
    if not paid:
        expect(page.get_by_role('link',name='Активувати в кабінеті')).to_be_visible()
        assert 'author_note' not in info.value.json() and 'videos' not in info.value.json()
    return info.value.json(), urlsplit(info.value.url).path


def assert_school_api(page,origin,paths,*,allowed):
    for path in paths:
        response=page.context.request.get(origin+path)
        assert response.status==(200 if allowed else 403),(path,response.status)
        if not allowed:
            assert response.headers['x-pdr-required-access']=='school',path
            assert set(response.json())=={'detail'},path


def open_review(page,origin,*,allowed):
    page.goto(origin+'/')
    page.get_by_role('button',name='Повторення (ШІ)',exact=True).click()
    if allowed:
        expect(page.get_by_role('heading',name='Персоналізоване повторення')).to_be_visible()
        expect(page.get_by_label('Поточне запитання')).to_contain_text('1 / 20')
    else:
        expect(page.get_by_role('dialog')).to_contain_text('Активуйте код автошколи для доступу до повторення')


def progress_snapshot(context,origin,finished_run):
    paths=['/api/me/statistics?categories=B','/api/me/history?categories=B',
           '/api/me/questions?selection_filter=saved&categories=B','/api/exams/history',
           '/api/runs/'+finished_run]
    snapshot=[]
    for path in paths:
        response=context.request.get(origin+path)
        assert response.ok,(path,response.status)
        snapshot.append(response.json())
    return snapshot


def check_live_guest():
    """Observe the actual Vite proxy without submitting credentials or practice data."""
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(executable_path=CHROME,headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1000})
        context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        context.route('**/api/**',lambda route: route.continue_() if route.request.method=='GET' else route.abort())
        page=context.new_page()
        with page.expect_response(lambda response: response.url==LOCAL+'/api/session') as loaded:
            page.goto(LOCAL+'/')
        assert loaded.value.ok and loaded.value.json()['account']['authenticated'] is False
        header=page.get_by_role('banner')
        entry=header.get_by_role('button',name='Увійти',exact=True)
        expect(entry).to_be_visible()
        with page.expect_response(lambda response: response.url==LOCAL+'/api/account/methods') as methods:
            page.get_by_role('button',name='Кабінет',exact=True).click()
        assert methods.value.ok,methods.value.status
        providers=methods.value.json()
        panel=account_panel(page)
        expect(panel.get_by_role('button',name='Увійти',exact=True)).to_be_visible()
        expect(panel.get_by_role('button',name='Зареєструватися',exact=True)).to_be_visible()
        expect(page.get_by_role('heading',name='Мій прогрес',exact=True)).to_have_count(1)
        assert page.locator('.account-access').first.get_attribute('aria-labelledby')=='account-heading'
        for width,label in ((1440,'desktop'),(390,'mobile'),(320,'320')):
            page.set_viewport_size({'width':width,'height':1000 if width>400 else 860})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            page.screenshot(path=str(OUT/f'local-settings-{label}.png'),animations='disabled')
        entry.click()
        expect(panel.get_by_role('heading',name='Вхід до акаунта')).to_be_visible()
        expect(panel.get_by_label('Пароль',exact=True)).to_be_visible()
        expect(panel.get_by_role('button',name='Закрити форму')).to_have_count(0)
        panel.get_by_role('button',name='Зареєструватися',exact=True).click()
        expect(panel.get_by_role('heading',name='Реєстрація')).to_be_visible()
        expect(panel.get_by_role('button',name='Маю резервний ключ')).to_have_count(0)
        if providers['email']:
            expect(panel.get_by_label('Email',exact=True)).to_be_visible()
            expect(panel.get_by_label('Пароль',exact=True)).to_be_visible()
        if not any(providers.values()):
            expect(panel.get_by_text('Реєстрація недоступна до налаштування',exact=False)).to_be_visible()
            expect(panel.get_by_role('button',name='Надіслати код')).to_have_count(0)
        panel.get_by_role('button',name='Уже маєте акаунт? Увійти').click()
        panel.get_by_role('button',name='Відновити доступ',exact=True).click()
        expect(panel.get_by_role('button',name='Маю резервний ключ')).to_be_visible()
        expect(panel.get_by_role('button',name='Закрити форму')).to_have_count(0)
        panel.get_by_role('button',name='Повернутися до входу').click()
        expect(panel.get_by_role('heading',name='Вхід до акаунта')).to_be_visible()
        browser.close()
    return {'url':LOCAL,'providers':providers,'single_progress_section':True,'entry_points':True,'widths':[1440,390,320]}


def run_browser(origin,api_origin,read_code):
    from uuid import uuid4
    suffix=uuid4().hex[:12]
    learner_email=f'learner-{suffix}@test.invalid'
    admin_email=f'admin-{suffix}@test.invalid'
    other_email=f'other-{suffix}@test.invalid'
    page_errors=[]
    report={'url':origin,'database':DATABASE,'isolated':True,'widths':[320,390,768,1440]}
    with connect() as conn:
        lecture_id=conn.execute('SELECT id FROM video_lecture WHERE youtube_id=%s',
                                ('i4uReojV6OM',)).fetchone()['id']
    lecture_path=f'/api/theory/videos/{lecture_id}'
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=CHROME,headless=True)
        def new_page(**options):
            ctx=browser.new_context(**options)
            ctx.add_init_script("if(window===window.top)sessionStorage.setItem('pdr:splash:seen','1')")
            def isolated_requests(route):
                url=urlsplit(route.request.url)
                if f'{url.scheme}://{url.netloc}'!=origin:
                    route.abort()
                elif api_origin!=origin and url.path.startswith('/api/'):
                    # Only this temporary Chrome profile uses the disposable API.
                    # The user's Vite proxy and other tabs keep their regular API.
                    route.fulfill(response=route.fetch(url=api_origin+url.path+('?' + url.query if url.query else '')))
                else:
                    route.continue_()
            ctx.route('**/*',isolated_requests)
            page=ctx.new_page()
            page.on('pageerror',lambda error:page_errors.append(str(error)))
            return page

        expect.set_options(timeout=16000)
        owner=new_page(viewport={'width':1440,'height':1000})
        bootstrap(owner.context,api_origin)
        token=state(owner.context,api_origin)['csrf_token']
        practice=owner.context.request.post(api_origin+'/api/runs',headers={'X-CSRF-Token':token},
            data={'request_id':str(uuid4()),'categories':['B'],'size':1,'question_ids':[1004]})
        assert practice.ok,practice.status
        run_id=practice.json()['id']
        user_id=registration(owner,origin,api_origin,learner_email,read_code)
        same_run=owner.context.request.get(api_origin+'/api/runs/'+run_id)
        assert same_run.ok and same_run.json()['finished_at'] is None
        report.update(email_verification=True,wrong_code_rejected=True,auto_login=True,
                      password_checklist=True,password_toggle=True,delivery_error_visible=True,preserved_open_practice=True)
        response=owner.context.request.get(api_origin+'/api/theory/videos')
        assert response.status==403 and response.headers['x-pdr-required-access']=='school'
        owner.goto(origin+'/#theory/videos')
        expect(owner.get_by_role('link',name='Активувати в кабінеті')).to_be_visible()
        _,free_explanation=answer_and_open(owner,origin,'4:14',paid=False)
        owner.get_by_role('link',name='Активувати в кабінеті').click()
        expect(owner.get_by_role('heading',name='Доступ PRO')).to_be_visible()
        school_paths=(free_explanation,'/api/theory/videos',lecture_path,'/api/account/review?categories=B')
        assert_school_api(owner,api_origin,school_paths,allowed=False)
        expect(account_panel(owner).get_by_role('button',name='Адмінпанель',exact=True)).to_have_count(0)
        assert owner.context.request.get(api_origin+'/api/account/admin/students').status==403
        assert owner.context.request.get(api_origin+'/api/account/admin/codes').status==403
        token=state(owner.context,api_origin)['csrf_token']
        blocked_issue=owner.context.request.post(api_origin+'/api/account/admin/codes',
            data={'count':1},headers={'X-CSRF-Token':token})
        assert blocked_issue.status==403
        owner.goto(origin+'/#admin')
        expect(owner.get_by_text('Для цієї сторінки потрібен акаунт адміністратора.')).to_be_visible()
        expect(owner.get_by_role('button',name='Коди доступу')).to_have_count(0)
        open_review(owner,origin,allowed=False)
        report.update(free_paywall=True,learner_admin_route_denied=True)

        phone=new_page(**playwright.devices['Pixel 7'])
        login(phone,origin,learner_email)
        assert state(phone.context,api_origin)['account']['id']==user_id
        token=state(owner.context,api_origin)['csrf_token']
        finished=owner.context.request.post(api_origin+'/api/runs/'+run_id+'/finish',headers={'X-CSRF-Token':token})
        assert finished.ok,finished.status
        bookmarks=phone.context.request.get(api_origin+'/api/me/questions?selection_filter=saved')
        assert bookmarks.ok and any(q['id']==1004 for q in bookmarks.json()['items'])
        history=phone.context.request.get(api_origin+'/api/me/history').json()['items']
        assert any(item['source_key']=='4:14' for item in history)
        expect(account_panel(phone).locator('.account-security,.account-devices')).to_have_count(0)
        expect(account_panel(phone).get_by_text(user_id,exact=False)).to_have_count(0)
        expect(account_panel(phone).get_by_text('Введіть код, щоб активувати переваги PRO.')).to_be_visible()
        expect(account_panel(phone).get_by_label('8-значний код')).to_be_visible()
        account_panel(phone).locator('.account-profile-editor > summary').click()
        profile=account_panel(phone).get_by_role('button',name='Безпека та зміна пароля')
        profile.click()
        expect(account_panel(phone).get_by_label('Поточний пароль')).to_be_visible()
        profile.click()
        expect(account_panel(phone).locator('.account-security')).to_have_count(0)
        report.update(guest_progress_adopted=True,mobile_sync=True)

        third=new_page(user_agent='Mozilla/5.0 Firefox/150.0')
        login(third,origin,learner_email)
        fourth=new_page()
        login(fourth,origin,learner_email,blocked=True)
        expect(account_panel(fourth).get_by_role('alert')).to_contain_text('зверніться до адміністратора')
        report.update(devices=[1,2,3],fourth_rejected=True)

        operator=new_page(viewport={'width':1440,'height':1000})
        admin_id=registration(operator,origin,api_origin,admin_email,read_code)
        expect(account_panel(operator).get_by_role('button',name='Адмінпанель',exact=True)).to_have_count(0)
        with connect(write=True) as conn:
            assert update_role(conn,admin_id,'admin')
        # Promotion invalidates preexisting sessions and needs a fresh login.
        assert state(operator.context,api_origin)['account']['authenticated'] is False
        operator.reload()
        login(operator,origin,admin_email)
        admin_access=state(operator.context,api_origin)['account']
        assert admin_access['admin'] is True and admin_access['school_access'] is True
        expect(account_panel(operator).get_by_label('8-значний код',exact=True)).to_have_count(0)
        assert_school_api(operator,api_origin,('/api/theory/videos',lecture_path),allowed=True)
        operator.get_by_role('button',name='Адмінпанель').click()
        expect(operator.get_by_role('heading',name='Адмінпанель',exact=True)).to_be_visible()
        assert urlsplit(operator.url).fragment=='admin'
        admin_view=operator.locator('[data-screen="admin"]')
        tabs=admin_view.get_by_role('navigation',name='Розділи адмінпанелі')
        tabs.get_by_role('button',name='Пристрої',exact=True).click()
        operator.get_by_role('searchbox',name='Пошук').fill(learner_email)
        operator.get_by_role('button',name='Знайти',exact=True).click()
        row=admin_view.get_by_role('row').filter(has_text=learner_email)
        expect(row).to_contain_text('3/3')
        third.get_by_role('button',name='Вийти',exact=True).click()
        expect(account_panel(third).get_by_role('button',name='Зареєструватися',exact=True)).to_be_visible()
        login(fourth,origin,learner_email,blocked=True)
        login(third,origin,learner_email)
        with connect() as conn:
            notices=conn.execute('''SELECT count(*) AS total FROM account_admin_event e
                JOIN account_device d ON d.id=e.device_id WHERE d.account_id=%s''',(user_id,)).fetchone()
        assert notices['total']==1
        report.update(third_notice_once=True)

        tabs.get_by_role('button',name='Коди доступу',exact=True).click()
        confirm(operator,admin_view.get_by_role('region',name='Підтвердження особи'))
        form=admin_view.get_by_role('region',name='Створення кодів')
        from datetime import date, timedelta
        purchase=(date(2076,1,1)+timedelta(days=int(suffix[:6],16)%1000)).isoformat()
        form.get_by_label('Кількість').fill('3')
        form.get_by_label('Дата купівлі').fill(purchase)
        form.get_by_label('Ім’я покупця').fill('Тестовий учень')
        with operator.expect_response(lambda response: response.url.endswith('/admin/codes')
                                      and response.request.method=='POST') as issue:
            form.get_by_role('button',name='Створити партію').click()
        assert issue.value.ok,issue.value.status
        batch=issue.value.json()['items']
        assert len(batch)==len({item['code'] for item in batch})==3
        assert all(re.fullmatch(r'[0-9]{8}',item['code']) for item in batch)
        number=batch[0]['number']
        number_label=f'{number:04d}'
        code=batch[0]['code']
        with operator.expect_download() as exported:
            form.get_by_role('button',name='Завантажити CSV').click()
        exported_rows=list(csv.reader(io.StringIO(exported.value.path().read_text(encoding='utf-8-sig'))))
        assert all([f"{item['number']:04d}",item['code'],'Тестовий учень'] in exported_rows for item in batch)
        operator.get_by_role('dialog').get_by_role('button',name='Готово',exact=True).click()
        code_row=admin_view.get_by_role('row').filter(has=operator.get_by_role('button',name=number_label,exact=True))
        expect(code_row).to_contain_text('Доступний')
        manual='0'+f'{int(suffix,16)%10000000:07d}'
        form.get_by_label('Власний код').fill(manual)
        with operator.expect_response(lambda response: response.url.endswith('/admin/codes')
                                      and response.request.method=='POST') as manual_issue:
            form.get_by_role('button',name='Створити код',exact=True).click()
        assert manual_issue.value.ok and manual_issue.value.json()['items'][0]['code']==manual
        operator.get_by_role('dialog').get_by_role('button',name='Готово',exact=True).click()

        owner.goto(origin+'/#parameters')
        owner.get_by_label('8-значний код').fill(code)
        with owner.expect_response(lambda response: response.url.endswith('/api/account/activate')) as activation:
            owner.get_by_role('button',name='Активувати',exact=True).click()
        assert activation.value.ok,activation.value.status
        access=activation.value.json()
        assert access['id']==user_id and access['school_access'] is True and access['school_until'] is None
        expect(account_panel(owner).get_by_text('PRO активний',exact=True)).to_be_visible()
        operator.get_by_label('Статус',exact=True).select_option('activated')
        expect(code_row).to_contain_text('Активований')
        expect(admin_view.get_by_text(code,exact=True)).to_have_count(0)

        tabs.get_by_role('button',name='Учні',exact=True).click()
        operator.get_by_role('searchbox',name='Пошук').fill(learner_email)
        operator.get_by_role('button',name='Знайти',exact=True).click()
        row=admin_view.get_by_role('row').filter(has_text=learner_email)
        expect(row).to_contain_text(number_label)
        expect(row).to_contain_text('3/3')
        expect(row).not_to_contain_text(user_id)
        admin_desktop=OUT/'school-admin-students-desktop.png'
        admin_mobile=OUT/'school-admin-students-mobile.png'
        for width,height,path in ((1440,1000,admin_desktop),(390,860,admin_mobile)):
            operator.set_viewport_size({'width':width,'height':height})
            assert operator.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            operator.screenshot(path=str(path),animations='disabled')
        operator.set_viewport_size({'width':1440,'height':1000})
        report.update(admin_issue_and_activate=True,admin_code_statuses=['available','activated'],
                      access_indefinite=True,batch_size=len(batch),csv=True,manual_code=True)

        for width in report['widths']:
            owner.set_viewport_size({'width':width,'height':1000})
            assert owner.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        paid_desktop=OUT/('local-profile-desktop.png' if api_origin!=origin else 'account-desktop.png')
        owner.screenshot(path=str(paid_desktop),animations='disabled')
        phone.reload()
        expect(account_panel(phone).get_by_text('PRO активний',exact=True)).to_be_visible()
        expect(account_panel(phone).locator('.account-devices')).to_have_count(0)
        assert phone.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        paid_mobile=OUT/('local-profile-mobile.png' if api_origin!=origin else 'account-android-layout.png')
        phone.screenshot(path=str(paid_mobile),animations='disabled')
        report['screenshots']=[path.relative_to(ROOT).as_posix()
                               for path in (admin_desktop,admin_mobile,paid_desktop,paid_mobile)]
        session=phone.context.new_cdp_session(phone)
        manifest=session.send('Page.getAppManifest')
        assert manifest.get('url','').endswith('/manifest.webmanifest'),manifest
        assert not manifest.get('errors'),manifest.get('errors')
        installed_app=json.loads(manifest['data'])
        assert installed_app['display']=='standalone' and len(installed_app['icons'])==2
        report.update(android_manifest=True)
        if origin==api_origin:
            assert phone.locator('meta[http-equiv="Content-Security-Policy"]').count()==1
            # Chrome disables installation in independent incognito contexts.
            with TemporaryDirectory(prefix='chrome-install-',dir=OUT) as directory:
                assert Path(directory).resolve().parent==OUT.resolve()
                device=dict(playwright.devices['Pixel 7'])
                device.pop('default_browser_type',None)
                install_context=playwright.chromium.launch_persistent_context(directory,executable_path=CHROME,
                                                                            headless=True,**device)
                try:
                    preview=install_context.pages[0]
                    preview.goto(origin)
                    installability=install_context.new_cdp_session(preview).send('Page.getInstallabilityErrors')['installabilityErrors']
                    assert not installability,installability
                finally:
                    install_context.close()
            report.update(installability_errors=installability)

        payload,paid_note=answer_and_open(phone,origin,'4:14',paid=True)
        assert payload['author_note']['text']
        expect(phone.get_by_role('complementary',name='Примітка автошколи')).to_be_visible()
        payload,paid_video=answer_and_open(owner,origin,'26:10',paid=True)
        assert payload['videos'][0]['start_seconds']==3904 and payload['videos'][0]['video_id']==lecture_id
        school_paths+=(paid_note,paid_video)
        assert_school_api(owner,api_origin,school_paths,allowed=True)
        link=owner.locator('a[href^="#theory/video/"]').first
        assert '/3904/' in link.get_attribute('href')
        with owner.expect_popup() as opened:
            link.click()
        lecture=opened.value
        expect(lecture.locator('[data-screen="theory-video"]')).to_be_visible()
        iframe=lecture.locator('.theory-player iframe')
        expect(iframe).to_have_attribute('src',re.compile(r'[?&]start=3904(?:&|$)'))
        lecture.close()
        report.update(paid_note=True,lecture_start_seconds=3904)

        other=new_page()
        other_id=registration(other,origin,api_origin,other_email,read_code)
        assert other_id not in (user_id,admin_id)
        recovery=new_page()
        check_guest_recovery(recovery,origin,other_email)
        recovery.context.close()
        if account_panel(other).locator('.account-profile-editor').get_attribute('open') is None:
            account_panel(other).locator('.account-profile-editor > summary').click()
        account_panel(other).get_by_role('button',name='Безпека та зміна пароля').click()
        confirm(other)
        check_secret_toggle(account_panel(other),'Новий пароль',PASSWORD)
        expect(account_panel(other).locator('.account-password-requirements li[data-met="true"]')).to_have_count(2)
        if account_panel(other).locator('.account-profile-editor').get_attribute('open') is None:
            account_panel(other).locator('.account-profile-editor > summary').click()
        account_panel(other).get_by_role('button',name='Безпека та зміна пароля').click()
        other.get_by_label('8-значний код').fill(code)
        with other.expect_response(lambda response: response.url.endswith('/api/account/activate')) as replay:
            other.get_by_role('button',name='Активувати',exact=True).click()
        assert replay.value.status==422
        expect(account_panel(other).get_by_role('alert')).to_contain_text('вже використаний')
        assert_school_api(other,api_origin,('/api/theory/videos',lecture_path,'/api/account/review?categories=B'),allowed=False)
        report.update(code_replay_blocked=True)

        row.get_by_role('button',name='Відкрити учня '+number_label).click()
        target=admin_view.get_by_role('region',name='Картка учня')
        expect(target).to_contain_text(learner_email)
        target.get_by_label('Ім’я та прізвище').fill('Марія Коваль')
        target.get_by_label('Дата купівлі').fill(purchase)
        target.get_by_role('button',name='Зберегти').click()
        expect(target.get_by_role('status')).to_contain_text('збережено')
        admin_view.get_by_role('button',name='Пристрої та сеанси').click()
        devices=admin_view.get_by_role('region',name='Пристрої користувача')
        expect(devices.get_by_text('Довірені пристрої: 3 із 3')).to_be_visible()
        firefox=devices.locator('.admin-device-row').filter(has_text='Firefox')
        firefox.get_by_role('button',name=re.compile('^Відв’язати пристрій')).click()
        unbind=operator.get_by_role('dialog',name='Відв’язати пристрій?')
        unbind.get_by_label('Поточний пароль',exact=True).fill(PASSWORD)
        unbind.get_by_role('button',name='Підтвердити особу').click()
        unbind.get_by_label('Причина',exact=True).fill('Перевірка у Chrome')
        unbind.get_by_label('Перевірочна фраза').fill('admin')
        unbind.get_by_role('button',name='Підтвердити відв’язування').click()
        expect(devices.get_by_text('Довірені пристрої: 2 із 3')).to_be_visible()
        devices.get_by_role('button',name='До користувача').click()
        admin_view.get_by_role('button',name='Запис доступу PRO').click()
        assert third.context.request.get(api_origin+'/api/me/preferences').status==401
        login(fourth,origin,learner_email)
        assert state(fourth.context,api_origin)['account']['id']==user_id
        report.update(admin_unbind=True,freed_slot_reused=True,signed_out_slot_preserved=True,compact_account=True,
                      student_edit=True)

        open_review(owner,origin,allowed=True)
        request=owner.context.request
        headers={'X-CSRF-Token':state(owner.context,api_origin)['csrf_token']}
        finished_run=paid_video.split('/')[3]
        assert request.post(api_origin+'/api/runs/'+finished_run+'/finish',headers=headers).ok
        exam=request.post(api_origin+'/api/exams',headers=headers,
                          data={'category':'B','request_id':str(uuid4())})
        assert exam.ok,exam.status
        assert request.post(api_origin+'/api/exams/'+exam.json()['id']+'/finish',headers=headers).ok
        before=progress_snapshot(owner.context,api_origin,finished_run)
        statistics,history,saved,exams,completed=before
        assert statistics['overall']['answered_unique']>=2
        assert history['total']>=2 and any(item['run_id']==finished_run for item in history['items'])
        assert any(item['id']==1004 for item in saved['items'])
        assert any(entry['run_id']==exam.json()['id'] and entry['ended_at'] for entry in exams)
        assert completed['finished_at']
        target.get_by_role('button',name='Відкликати доступ',exact=True).click()
        with operator.expect_response(lambda response: response.url.endswith(f'/students/{number}/revoke')) as revoked:
            target.get_by_role('button',name='Підтвердити відкликання').click()
        assert revoked.value.ok,revoked.value.status
        expect(target.get_by_text('Відкликаний',exact=True)).to_be_visible()
        assert_school_api(owner,api_origin,school_paths,allowed=False)
        theory=request.get(api_origin+'/api/theory/sections/1')
        assert theory.ok
        section=theory.json()['section']
        assert section['blocks'] and section['videos']==[]
        assert all(not block['video_explanations'] for block in section['blocks'])
        assert progress_snapshot(owner.context,api_origin,finished_run)==before
        phone.goto(origin+'/#parameters')
        expect(account_panel(phone).get_by_text('Введіть код, щоб активувати переваги PRO.')).to_be_visible()
        phone.goto(origin+'/#theory/videos')
        expect(phone.get_by_role('link',name='Активувати в кабінеті')).to_be_visible()
        open_review(phone,origin,allowed=False)
        answer_and_open(owner,origin,'4:14',paid=False)
        expect(owner.get_by_role('complementary',name='Примітка автошколи')).to_have_count(0)
        redeemed=operator.context.request.get(api_origin+'/api/account/admin/codes?status=activated')
        assert redeemed.ok and any(row['number']==number and row['email']==learner_email for row in redeemed.json()['items'])
        other_headers={'X-CSRF-Token':state(other.context,api_origin)['csrf_token']}
        assert other.context.request.post(api_origin+'/api/account/activate',data={'code':code},headers=other_headers).status==422
        assert other.context.request.post(api_origin+'/api/account/activate',
            data={'code':batch[1]['code']},headers=other_headers).ok
        report.update(access_revoked=True,paid_api_statuses=[403,200,403],admin_api_for_learner=403,
                      preserved_after_revocation=['statistics','answer_history','bookmarks','exam_history','completed_test'])

        admin_view.get_by_role('button',name='← До списку').click()
        bulk=admin_view.get_by_role('region',name='Масові дії з пристроями')
        bulk.get_by_label('Відбір').select_option('date')
        bulk.get_by_label('Поле дати').select_option('purchase')
        bulk.get_by_label('Дата (Київ)').fill(purchase)
        bulk.get_by_role('button',name='Попередній перегляд').click()
        expect(bulk.locator('.admin-preview')).to_contain_text(number_label)
        bulk.get_by_label('Відбір').select_option('students')
        bulk.get_by_label('Номери або ID').fill(f"{number:04d}–{batch[1]['number']:04d}, {admin_id}")
        apply_device_action(operator,bulk,'Завершити сеанси','ПІДТВЕРДЖУЮ ЗАВЕРШЕННЯ СЕАНСІВ',affected=4)
        assert owner.context.request.get(api_origin+'/api/me/preferences').status==401
        assert other.context.request.get(api_origin+'/api/me/preferences').status==401
        assert state(operator.context,api_origin)['account']['admin']
        record=operator.context.request.get(api_origin+f'/api/account/admin/students/{number}').json()
        assert record['device_count']==3 and all(not d['signed_in'] for d in record['devices'])
        tabs.get_by_role('button',name='Журнал',exact=True).click()
        expect(admin_view.get_by_role('row').filter(has_text='Завершено сеанси').first).to_contain_text('Перевірка у Chrome')
        report.update(bulk_range=True,bulk_purchase_preview=True,bulk_sessions=4,own_admin_protected=True)
        report.update(adaptive_practice=True,chrome=browser.version,page_errors=page_errors)
        assert not page_errors,page_errors
        browser.close()
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--local',action='store_true',help='Check the running app at 127.0.0.1:5173, then exercise auth with the test DB')
    parser.add_argument('--mailpit',nargs=2,type=int,metavar=('SMTP_PORT','WEB_PORT'),
                        help='Deliver isolated test codes to a loopback Mailpit test inbox')
    args=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    guest=check_live_guest() if args.local else None
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0))
        api_origin=f'http://127.0.0.1:{listener.getsockname()[1]}'
        origin=LOCAL if args.local else api_origin
        smtp_port,mailpit_port=args.mailpit or (None,None)
        server=prepare(api_origin,origin,smtp_port)
        mailbox={}
        def deliver(_,channel,address,code):
            assert channel=='email' and address.endswith('@test.invalid')
            mailbox[address]=code
        thread=Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True)
        delivery=nullcontext() if smtp_port else patch('backend.app.account_providers.deliver',side_effect=deliver)
        with delivery:
            thread.start()
            try:
                for _ in range(150):
                    if server.started:break
                    time.sleep(0.05)
                assert server.started
                read_code=(lambda address: mailpit_code(mailpit_port,address)) if smtp_port else mailbox.__getitem__
                report=run_browser(origin,api_origin,read_code)
                report['email_delivery']='mailpit_smtp' if smtp_port else 'test_adapter'
            finally:
                server.should_exit=True
                thread.join(timeout=10)
    path=OUT/('local-browser.json' if args.local else 'browser.json')
    if guest is not None:
        report['live_guest']=guest
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
    main()

