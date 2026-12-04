"""Chrome checks for the cabinet, using only synthetic profiles in isolated PostgreSQL."""
import json
import re
import socket
import time
from contextlib import ExitStack
from pathlib import Path
from threading import Thread
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from check_accounts_browser import CHROME, OUT, PASSWORD, prepare, state
from author_notes_isolated import connect, DATABASE
from manage_account_admin import update_role


def csrf(context, origin):return {'X-CSRF-Token':state(context,origin)['csrf_token']}


def api(context, origin, path, data=None, method='post'):
    response=getattr(context.request,method)(origin+path,headers=csrf(context,origin),data=data)
    assert response.ok,(path,response.status,response.text())
    return response.json()


def answers(context, origin, ids):
    run=api(context,origin,'/api/runs',{'request_id':str(uuid4()),'question_ids':ids,
        'size':len(ids),'categories':['B'],'selection_filter':'all'})
    for question in run['questions']:
        api(context,origin,'/api/answers',{'run_id':run['id'],'attempt_id':str(uuid4()),
            'question_id':question['id'],'selected_ordinal':1})
    api(context,origin,'/api/runs/'+run['id']+'/finish')
    return run['id']


def signup(page, origin, mailbox, *, first='Дарина',last='Бондар'):
    address='cabinet-'+uuid4().hex+'@test.invalid'
    page.goto(origin+'/#parameters')
    page.get_by_role('button',name='Зареєструватися',exact=True).click()
    expect(page.get_by_text('Ваше ім’я та навчальні результати можуть відображатися',exact=False)).to_be_visible()
    page.get_by_label('Ім’я',exact=True).fill(first)
    page.get_by_label('Прізвище',exact=True).fill(last)
    page.get_by_label('Email',exact=True).fill(address)
    password=page.get_by_label('Пароль',exact=True);password.fill(PASSWORD)
    page.get_by_role('button',name='Показати пароль',exact=True).click();expect(password).to_have_attribute('type','text')
    page.get_by_role('button',name='Приховати пароль',exact=True).click()
    page.get_by_label(re.compile('^Повторіть пароль')).fill(PASSWORD)
    page.get_by_role('checkbox',name=re.compile('^Погоджуюся з умовами')).check()
    page.get_by_role('button',name='Надіслати код',exact=True).click()
    expect(page.get_by_label('Код підтвердження',exact=True)).to_be_visible()
    page.get_by_label('Код підтвердження',exact=True).fill(mailbox[address])
    page.get_by_role('button',name='Підтвердити код',exact=True).click()
    expect(page.get_by_role('heading',name='Доступ PRO',exact=True)).to_be_visible()
    return state(page.context,origin)['account'],address


def disclosure(page, text):page.locator('summary').filter(has_text=re.compile('^'+re.escape(text)+'$')).click()


def confirm(page):
    page.get_by_label('Поточний пароль',exact=True).fill(PASSWORD)
    page.get_by_role('button',name='Підтвердити особу',exact=True).click()


def run(origin,mailbox):
    OUT.mkdir(parents=True,exist_ok=True)
    errors=[];report={'database':DATABASE,'real_user_writes':0}
    with sync_playwright() as p, TemporaryDirectory(prefix='pdr-cabinet-chrome-') as chrome_profile, ExitStack() as cleanup:
        context=cleanup.enter_context(p.chromium.launch_persistent_context(chrome_profile,executable_path=CHROME,headless=True,
            viewport={'width':1440,'height':1000}))
        browser=context.browser
        context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(origin+'/')
        page.wait_for_load_state('networkidle')
        api(context,origin,'/api/me/preferences',{'categories':['B']},method='patch')
        with connect() as c:
            ids=[row['id'] for row in c.execute("SELECT id FROM practice_question WHERE source_key IN ('1:1','1:2') ORDER BY id")]
        first_run=answers(context,origin,ids)
        before=context.request.get(origin+'/api/me/statistics?categories=B').json()
        account,email=signup(page,origin,mailbox)
        identity=account['id'];assert account['leaderboard_visible'] is True
        assert context.request.get(origin+'/api/me/statistics?categories=B').json()==before
        expect(page.locator('.header-account')).to_contain_text('ДБ')
        expect(page.locator('.cabinet-profile')).to_contain_text('Дарина Бондар')
        expect(page.locator('.cabinet-profile')).to_contain_text(email)
        expect(page.get_by_text('У закладках',exact=True)).to_have_count(0)
        assert identity not in page.locator('main').inner_text()
        report.update(registration_disclosure=True,guest_progress_preserved=True,initials=True,base_access=True)

        disclosure(page,'Особисті дані')
        page.get_by_label('Ім’я',exact=True).fill('Марія');page.get_by_label('Прізвище',exact=True).fill('Коваль')
        nickname='Водій'+uuid4().hex.translate(str.maketrans('0123456789abcdef','абвгдеєжзиіїйклм'))[:10]
        page.get_by_label('Псевдонім у рейтингу',exact=False).fill(nickname)
        page.locator('.account-profile-editor').get_by_label(re.compile('^Телефон')).fill('+380501234567')
        page.get_by_role('button',name='Зберегти особисті дані').click()
        expect(page.locator('.header-account')).to_contain_text('МК')
        expect(page.locator('.cabinet-profile')).to_contain_text('Марія Коваль')
        assert state(context,origin)['account']['phone_verified'] is False
        with connect(write=True) as c:
            assert c.info.dbname==DATABASE
            c.execute('UPDATE learner_account SET is_test=false WHERE id=%s',(identity,))
            c.execute("UPDATE learning_run SET analytics_origin='learner' WHERE id=%s",(first_run,))
        page.reload()
        top=page.get_by_role('region',name='Топ користувачів',exact=True)
        expect(top.get_by_text(nickname,exact=True)).to_be_visible()
        result=context.request.get(origin+'/api/account/leaderboard').json()
        assert all(set(row)=={'display_name','position','answered_unique'} for row in result['items'])
        assert email not in json.dumps(result) and identity not in json.dumps(result)
        row=top.get_by_role('row').filter(has_text=nickname);expect(row).to_contain_text('2')
        toggle=page.get_by_role('switch',name='Показувати мене в топі користувачів')
        expect(toggle).to_be_checked();toggle.click();expect(toggle).not_to_be_checked()
        expect(top.get_by_text(nickname,exact=True)).to_have_count(0)
        assert context.request.get(origin+'/api/me/statistics?categories=B').json()==before
        page.reload();expect(toggle).not_to_be_checked()
        repeat_run=answers(context,origin,[ids[0]])
        with connect(write=True) as c:c.execute("UPDATE learning_run SET analytics_origin='learner' WHERE id=%s",(repeat_run,))
        toggle.click();expect(toggle).to_be_checked();expect(top.get_by_text(nickname,exact=True)).to_be_visible()
        expect(top.get_by_role('row').filter(has_text=nickname)).to_contain_text('2')
        report.update(profile_saved=True,phone_unverified=True,ranking_no_private_data=True,
                      visibility_persisted=True,immediate_removal=True,rejoin_current_result=True,unique_questions=True)

        # Exercise the existing category selection against real preferences and statistics.
        overall=context.request.get(origin+'/api/me/statistics?categories=B').json()['overall']
        page.get_by_role('button',name=re.compile('^Вибір категорій')).click()
        page.get_by_role('checkbox',name='Категорія A',exact=True).check()
        page.get_by_role('button',name='Зберегти вибір',exact=True).click()
        expect(page.get_by_role('heading',name='Кабінет',exact=True)).to_be_visible()
        selected=context.request.get(origin+'/api/me/preferences').json()['categories']
        assert set(selected)=={'A','B'},selected
        changed_stats=context.request.get(origin+'/api/me/statistics').json()
        assert changed_stats['overall']==overall and set(changed_stats['selected_categories'])=={'A','B'}
        page.reload()
        expect(page.locator('.settings-category-progress')).to_contain_text('A, B')
        page.get_by_role('button',name=re.compile('^Вибір категорій')).click()
        page.get_by_role('checkbox',name='Категорія A',exact=True).uncheck()
        page.get_by_role('button',name='Зберегти вибір',exact=True).click()
        expect(page.get_by_role('heading',name='Кабінет',exact=True)).to_be_visible()
        assert context.request.get(origin+'/api/me/preferences').json()['categories']==['B']
        assert context.request.get(origin+'/api/me/statistics').json()['overall']==overall
        page.locator('.header-account').click()
        expect(page.get_by_role('heading',name='Кабінет',exact=True)).to_be_focused()
        assert page.url.endswith('#parameters'),page.url
        page.reload()
        expect(page.get_by_role('heading',name='Кабінет',exact=True)).to_be_visible()
        report.update(category_changes_persisted=True,category_statistics_preserved=True,header_opens_cabinet=True)

        for width in (320,390,768,1440):
            page.set_viewport_size({'width':width,'height':940})
            disclosure(page,'Особисті дані')
            for group in ('Тестування','Оформлення','Керування даними'):disclosure(page,group)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width
            expect(toggle).to_be_visible()
            page.evaluate('window.scrollTo(0,0)')
            page.screenshot(path=str(OUT/f'cabinet-expanded-{width}.png'),full_page=True,animations='disabled')
            for group in ('Особисті дані','Тестування','Оформлення','Керування даними'):disclosure(page,group)
            page.evaluate('window.scrollTo(0,0)')
            page.screenshot(path=str(OUT/f'cabinet-{width}.png'),full_page=True,animations='disabled')
        report['responsive_widths']=[320,390,768,1440]

        disclosure(page,'Особисті дані')
        expect(page.get_by_role('button',name='Змінити email',exact=True)).to_have_count(0)
        expect(page.get_by_label(re.compile(r'^Email(?: \*)?$'))).to_have_attribute('readonly','')
        assert state(context,origin)['account']['email']==email
        report['email_read_only']=True

        # Issue a real activation code as a synthetic administrator and redeem it through the UI.
        operator_context=browser.new_context()
        operator_context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        operator=operator_context.new_page()
        admin,admin_email=signup(operator,origin,mailbox,first='Адміністратор',last='Перевірки')
        with connect(write=True) as c:
            assert update_role(c,admin['id'],'admin')
        api(operator_context,origin,'/api/account/login',{'login':admin_email,'password':PASSWORD})
        issued=api(operator_context,origin,'/api/account/admin/codes',{'count':1,'full_name':'Покупець із журналу'})['items'][0]
        pro_before=context.request.get(origin+'/api/me/statistics').json()
        page.get_by_label('8-значний код',exact=True).fill(issued['code'])
        page.get_by_role('button',name='Активувати',exact=True).click()
        expect(page.get_by_text('PRO активний',exact=True)).to_be_visible()
        assert state(context,origin)['account']['school_access']
        assert context.request.get(origin+'/api/me/statistics').json()==pro_before
        expect(page.get_by_role('button',name='Активувати',exact=True)).to_have_count(0)
        expect(page.get_by_role('button',name="Зв'язатися з нами")).to_have_count(0)
        if page.locator('.account-profile-editor').get_attribute('open') is None:disclosure(page,'Особисті дані')
        page.get_by_label('Ім’я',exact=True).fill('Олена')
        page.get_by_role('button',name='Зберегти особисті дані',exact=True).click()
        expect(page.locator('.cabinet-name')).to_contain_text('Олена Коваль')
        with connect() as c:
            assert c.execute('SELECT full_name FROM school_student WHERE number=%s',(issued['number'],)).fetchone()['full_name']=='Покупець із журналу'
            assert str(c.execute('SELECT redeemed_by FROM school_activation_code WHERE student_number=%s',(issued['number'],)).fetchone()['redeemed_by'])==identity
        report.update(pro_state=True,real_code_activation=True,activation_preserves_progress=True,buyer_name_preserved=True)
        operator_context.close()
        with connect(write=True) as c:c.execute("UPDATE learner_account SET role='admin' WHERE id=%s",(identity,))
        page.reload();expect(page.get_by_role('button',name='Адмінпанель',exact=True)).to_be_visible()
        assert not any(r['display_name']==nickname for r in context.request.get(origin+'/api/account/leaderboard').json()['items'])
        page.get_by_role('button',name='Адмінпанель',exact=True).click()
        expect(page.locator('[data-screen="admin"]')).to_be_visible()
        report['admin_state_and_server_exclusion']=True
        with connect(write=True) as c:
            c.execute("UPDATE learner_account SET role='learner',is_test=true,first_name='',last_name='',nickname='' WHERE id=%s",(identity,))
        page.goto(origin+'/#parameters')
        expect(page.locator('.header-account')).to_contain_text('C')
        assert not any(r['display_name']==nickname for r in context.request.get(origin+'/api/account/leaderboard').json()['items'])
        report['legacy_without_name_and_test_exclusion']=True

        # Chromium installability checks the actual manifest and activated production service worker.
        page.evaluate("async()=>{await navigator.serviceWorker.ready;return true}")
        page.reload();page.wait_for_function('navigator.serviceWorker.controller!==null')
        manifest=context.request.get(origin+'/manifest.webmanifest').json()
        assert manifest['display']=='standalone' and manifest['background_color']=='#ffffff'
        for icon in manifest['icons']:assert context.request.get(origin+icon['src']).ok
        cdp=context.new_cdp_session(page);cdp.send('Page.enable')
        install=cdp.send('Page.getInstallabilityErrors')
        assert not install['installabilityErrors'],install
        page.goto(origin+'/');expect(page.locator('.header-account')).to_contain_text('C')
        expect(page.get_by_role('heading',name='Вхід до акаунта',exact=True)).to_have_count(0)
        context.set_offline(True);page.reload();expect(page.locator('.header-logo')).to_be_visible()
        context.set_offline(False);page.reload()
        cache_keys=page.evaluate("async()=>{let keys=[];for(const name of await caches.keys()){for(const req of await (await caches.open(name)).keys())keys.push(new URL(req.url).pathname)}return keys}")
        assert not any(key.startswith('/api/') for key in cache_keys)
        report.update(pwa_installability=True,pwa_offline_shell=True,private_api_not_cached=True,session_restored=True)

        page.goto(origin+'/#parameters')
        page.get_by_role('button',name='Вийти',exact=True).click()
        expect(page.get_by_role('button',name='Зареєструватися',exact=True)).to_be_visible()
        assert state(context,origin)['account']['authenticated'] is False
        expect(page.get_by_role('button',name='Видалити акаунт',exact=True)).to_have_count(0)
        # Delete a fresh synthetic profile only; the previous learning fixture remains inspectable.
        other=browser.new_context(**p.devices['Pixel 7'])
        other.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        victim=other.new_page();victim.on('pageerror',lambda error:errors.append(str(error)))
        victim_account,_=signup(victim,origin,mailbox)
        victim.get_by_role('button',name='Видалити акаунт',exact=True).click()
        dialog=victim.get_by_role('dialog',name='Видалити акаунт?')
        remove=dialog.get_by_role('button',name='Видалити акаунт',exact=True)
        expect(remove).to_be_disabled();dialog.get_by_role('button',name='Скасувати').click()
        assert state(other,origin)['account']['authenticated']
        victim.get_by_role('button',name='Видалити акаунт',exact=True).click()
        confirm(dialog);expect(remove).to_be_disabled()
        dialog.get_by_label('Для підтвердження введіть ВИДАЛИТИ').fill('ВИДАЛИТИ');remove.click()
        expect(victim.get_by_role('button',name='Зареєструватися',exact=True)).to_be_visible()
        assert state(other,origin)['account']['authenticated'] is False
        with connect() as c:assert c.execute('SELECT deleted_at FROM learner_account WHERE id=%s',(victim_account['id'],)).fetchone()['deleted_at']
        report.update(logout=True,deletion_cancelled_safely=True,deletion_after_fresh_identity_and_phrase=True,
                      mobile_user_agent=p.devices['Pixel 7']['user_agent'],chrome=browser.version,page_errors=errors)
        assert not errors,errors
        browser.close()
    return report


def main():
    mailbox={}
    def deliver(_,channel,address,code):
        assert channel=='email' and address.endswith('@test.invalid');mailbox[address]=code
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));origin=f'http://127.0.0.1:{listener.getsockname()[1]}'
        server=prepare(origin,origin)
        with patch('backend.app.account_providers.deliver',side_effect=deliver):
            thread=Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True);thread.start()
            try:
                for _ in range(150):
                    if server.started:break
                    time.sleep(.05)
                assert server.started
                result=run(origin,mailbox)
                (OUT/'cabinet-browser.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                print(json.dumps(result,ensure_ascii=True))
            finally:server.should_exit=True;thread.join(timeout=10)


if __name__=='__main__':main()
