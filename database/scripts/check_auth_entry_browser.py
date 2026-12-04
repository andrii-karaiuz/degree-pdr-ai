"""Production frontend, real Chrome, loopback Mailpit and isolated PostgreSQL."""
import json
import re
import secrets
import socket
import time
from base64 import b64decode
from contextlib import contextmanager
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from check_accounts_browser import CHROME, OUT, prepare
from author_notes_isolated import connect


@contextmanager
def isolated_site():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0))
        origin=f'http://127.0.0.1:{listener.getsockname()[1]}'
        server=prepare(origin,origin,smtp_port=1025)
        thread=Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.1)
            assert server.started
            yield origin
        finally:
            server.should_exit=True
            thread.join(10)


def read_mail(email,previous=None):
    search='http://127.0.0.1:8025/api/v1/search?'+urlencode({'query':'to:'+email})
    for _ in range(50):
        with urlopen(search,timeout=3) as response:
            messages=json.load(response)['messages']
        for message in messages:
            if message['ID']==previous or not any(to['Address']==email for to in message['To']):continue
            with urlopen('http://127.0.0.1:8025/api/v1/message/'+message['ID'],timeout=3) as response:
                content=json.load(response)
            match=re.search(r'Код підтвердження ПДР: ([0-9]{8})\.',content['Text'])
            if match:return message['ID'],match[1]
        time.sleep(.2)
    raise AssertionError('Expected a new local Mailpit code')


def open_login(page):
    welcome_button=page.locator('.auth-welcome').get_by_role('button',name='Увійти',exact=True)
    form_heading=page.get_by_role('heading',name='Вхід до акаунта')
    expect(welcome_button.or_(form_heading)).to_be_visible()
    if welcome_button.is_visible():
        welcome_button.click()
    expect(form_heading).to_be_visible()


def register_input(page, label):
    return page.get_by_label(re.compile('^'+re.escape(label)+r'(?: \*)?$'))


def login(page,email,password):
    open_login(page)
    page.get_by_label('Email або номер телефону').fill(email)
    page.get_by_label('Пароль',exact=True).fill(password)
    page.get_by_role('button',name='Увійти',exact=True).click()


def logout(page):
    page.get_by_role('button',name='Кабінет',exact=True).last.click()
    page.get_by_role('button',name='Вийти',exact=True).click()
    expect(page.get_by_alt_text('Білий навчальний автомобіль')).to_be_visible()
    expect(page.locator('.bottom-nav')).to_have_count(0)


def account_post(context, origin, route, data=None):
    csrf=context.request.get(origin+'/api/session').json()['csrf_token']
    response=context.request.post(origin+'/api/account'+route,data=data,headers={'X-CSRF-Token':csrf})
    assert response.ok, (route,response.status)
    return response.json()


def fill_registration(page, origin, email, password, school_code, middle_name=''):
    page.goto(origin)
    page.get_by_role('button',name='Зареєструватися',exact=True).click()
    register_input(page,'Ім’я').fill('Олена')
    register_input(page,'Прізвище').fill('Бондар')
    page.get_by_label('По батькові',exact=True).fill(middle_name)
    register_input(page,'Email').fill(email)
    register_input(page,'Пароль').fill(password)
    register_input(page,'Повторіть пароль').fill(password)
    page.get_by_label('Код автошколи',exact=False).fill(school_code)
    page.get_by_role('checkbox',name=re.compile('^Погоджуюся з умовами')).check()


def check_registration_codes(browser, mobile, origin, admin, password):
    issued=account_post(admin,origin,'/admin/codes',{'full_name':'Тест реєстрації в Chrome'})['items'][0]
    secret=issued['code']
    with browser.new_context(**mobile) as first, browser.new_context(**mobile) as second:
        pro=first.new_page()
        basic=second.new_page()
        email=f'entry-{uuid4().hex}@test.invalid'
        second_email=f'entry-{uuid4().hex}@test.invalid'
        fill_registration(pro,origin,email,password,'abcdefgh','Олегівна')
        expect(pro.get_by_role('button',name='Надіслати код')).to_be_disabled()
        pro.get_by_label('Код автошколи',exact=False).fill(secret)
        pro.get_by_role('button',name='Надіслати код',exact=True).click()
        fill_registration(basic,origin,second_email,password,secret)
        basic.get_by_role('button',name='Надіслати код',exact=True).click()
        for page,address in ((pro,email),(basic,second_email)):
            otp=page.get_by_label('Код підтвердження',exact=True)
            expect(otp).to_be_visible()
            assert not page.context.request.get(origin+'/api/account').json()['authenticated']
            otp.fill(read_mail(address)[1])
        pro.get_by_role('button',name='Підтвердити код').click()
        expect(pro.locator('.bottom-nav')).to_be_visible()
        identity=first.request.get(origin+'/api/account').json()
        assert identity['school_access'] and identity['middle_name']=='Олегівна'
        audit=admin.request.get(origin+'/api/account/admin/audit')
        assert audit.ok,audit.status
        journal=audit.json()['items']
        assert any(row['action']=='code_redeemed' and row['target_id']==identity['id'] and row['actor']==email
                   and row['created_at'] for row in journal)
        basic.get_by_role('button',name='Підтвердити код').click()
        expect(basic.get_by_role('alert')).to_contain_text('Код автошколи вже використаний')
        basic.get_by_role('button',name='Завершити з базовим доступом').click()
        expect(basic.locator('.bottom-nav')).to_be_visible()
        identity=second.request.get(origin+'/api/account').json()
        assert not identity['school_access'] and identity['middle_name']==''
        check_ranking(basic,origin,identity)
        logout(basic)
        fill_registration(basic,origin,f'entry-{uuid4().hex}@test.invalid',password,secret)
        basic.get_by_role('button',name='Надіслати код',exact=True).click()
        expect(basic.get_by_role('alert')).to_contain_text('Код автошколи недійсний або вже використаний')


def check_ranking(page, origin, identity):
    ctx=page.context
    account_id=identity['id']
    with connect() as db:
        question=db.execute("SELECT id FROM practice_question WHERE source_key='1:1'").fetchone()['id']
    csrf=ctx.request.get(origin+'/api/session').json()['csrf_token']
    headers={'X-CSRF-Token':csrf}
    run=ctx.request.post(origin+'/api/runs',headers=headers,data={
        'request_id':str(uuid4()),'question_ids':[question],'size':1,'categories':['B'],'selection_filter':'all'})
    assert run.ok,run.text()
    run_id=run.json()['id']
    answer=ctx.request.post(origin+'/api/answers',headers=headers,data={
        'run_id':run_id,'attempt_id':str(uuid4()),'question_id':question,'selected_ordinal':1})
    assert answer.ok,answer.text()
    assert ctx.request.post(origin+'/api/runs/'+run_id+'/finish',headers=headers).ok
    with connect(write=True) as db:
        db.execute('UPDATE learner_account SET is_test=false WHERE id=%s',(account_id,))
        db.execute("UPDATE learning_run SET analytics_origin='learner' WHERE id=%s",(run_id,))
    try:
        page.goto(origin+'/#parameters/settings')
        expect(page.get_by_role('radio',name='Показувати псевдонім')).to_be_checked()
        page.get_by_role('link',name='створіть псевдонім в особистих даних').click()
        nickname='Водій'+uuid4().hex.translate(str.maketrans('0123456789abcdef','абвгдеєжзиіїйклм'))[:9]
        field=page.get_by_label('Псевдонім',exact=True)
        for alias in (nickname,nickname+'ко'):
            field.fill(alias)
            page.get_by_role('button',name='Зберегти особисті дані').click()
            expect(page.get_by_text('Особисті дані збережено.')).to_be_visible()
            assert ctx.request.get(origin+'/api/account').json()['nickname']==alias
        suffix=nickname[5:]
        page.get_by_label(re.compile(r'^Ім’я(?: \*)?$')).fill('Олена'+suffix)
        page.get_by_role('button',name='Зберегти особисті дані').click()
        expect(page.get_by_text('Особисті дані збережено.')).to_be_visible()
        full_name='Олена'+suffix+' Бондар'
        for option,name in [
          ('Показувати ім’я та прізвище',full_name),
          ('Не показувати мене в рейтингу',None),
          ('Показувати псевдонім',nickname+'ко')]:
            page.get_by_role('button',name='Назад',exact=True).click()
            page.get_by_role('button',name='Налаштування',exact=True).click()
            radio=page.get_by_role('radio',name=option)
            radio.click()
            expect(page.get_by_text('Налаштування рейтингу збережено.' if name else 'Вас приховано з рейтингу. Уся статистика збережена.')).to_be_visible()
            expect(radio).to_be_checked()
            page.get_by_role('button',name='Назад',exact=True).click()
            page.get_by_role('button',name='Топ користувачів',exact=True).click()
            if name:
                expect(page.get_by_role('rowheader',name=name,exact=True)).to_be_visible()
            other={full_name,nickname,nickname+'ко'}-{name}
            for alias in other:
                expect(page.get_by_role('rowheader',name=alias,exact=True)).to_have_count(0)
            data=ctx.request.get(origin+'/api/account/leaderboard?limit=100').json()['items']
            assert {row['display_name'] for row in data}.intersection(other)==set()
            assert all(set(row)=={'position','display_name','answered_unique'} for row in data)
    finally:
        with connect(write=True) as db:
            db.execute('UPDATE learner_account SET is_test=true WHERE id=%s',(account_id,))
            db.execute("UPDATE learning_run SET analytics_origin='test' WHERE id=%s",(run_id,))


def check_installed_pwa(context,origin,email,password):
    cdp=context.new_cdp_session(context.pages[0])
    manifest_id=origin+'/'
    cdp.send('PWA.install',{'manifestId':manifest_id,'installUrlOrBundleUrl':manifest_id})
    try:
        cdp.send('PWA.changeAppUserSettings',{'manifestId':manifest_id,'displayMode':'standalone'})
        with context.expect_page() as launched:
            cdp.send('PWA.launch',{'manifestId':manifest_id,'url':origin+'/#parameters/profile'})
        window=launched.value
        expect(window.get_by_alt_text('Білий навчальний автомобіль')).to_be_visible()
        assert window.evaluate("matchMedia('(display-mode: standalone)').matches")
        login(window,email,password)
        expect(window.locator('.bottom-nav')).to_be_visible()
        expect(window).to_have_url(origin+'/#parameters/profile')
        window.close()
        with context.expect_page() as reopened:
            cdp.send('PWA.launch',{'manifestId':manifest_id})
        window=reopened.value
        expect(window.locator('.bottom-nav')).to_be_visible()
        logout(window)
        window.close()
    finally:
        cdp.send('PWA.uninstall',{'manifestId':manifest_id})
        cdp.detach()


def check_welcome_layout(page):
    welcome=page.locator('.auth-welcome')
    expect(welcome.get_by_alt_text('Білий навчальний автомобіль')).to_be_visible()
    assert welcome.evaluate("""root => {
        const [car, cones] = root.querySelectorAll('.auth-welcome-art img');
        const [first, second] = root.querySelectorAll('.auth-welcome-actions button');
        const brand = root.querySelector('.auth-welcome-brand');
        const headline = root.querySelector('h1');
        const box = item => item.getBoundingClientRect();
        const inside = item => box(item).left >= 0 && box(item).right <= box(root).right + 1
            && box(item).top >= 0 && box(item).bottom <= box(root).bottom + 1;
        const proportional = item => item.complete && item.naturalHeight > 0
            && Math.abs(box(item).width / box(item).height - item.naturalWidth / item.naturalHeight) < .01;
        return [car, cones, first, second, brand, headline].every(inside) && [car, cones].every(proportional)
            && document.documentElement.scrollWidth <= document.documentElement.clientWidth
            && box(first).height === box(second).height && box(brand).bottom <= box(headline).top
            && Math.abs(box(brand).left - box(headline).left) < 1 && box(headline).bottom <= box(car).top
            && (innerWidth < 960 || box(first).right <= box(car).left)
            && (innerWidth >= 960 || box(cones).bottom <= box(first).top);
    }"""), page.evaluate("({width:innerWidth,height:innerHeight,zoom:devicePixelRatio})")


def check_form_layout(page, heading):
    expect(page.get_by_role('heading',name=heading,exact=True)).to_be_visible()
    expect(page.locator('.auth-form input').first).to_be_visible()
    assert page.locator('.auth-form').evaluate("""form => {
        const fields = [...form.querySelectorAll('input, .account-password-toggle, .auth-forgot, .auth-transitions button, .account-recovery-links button')];
        const links = [...form.querySelectorAll('.auth-forgot, .auth-transitions button, .account-recovery-links button')];
        const styles = ['fontSize', 'fontWeight', 'lineHeight', 'padding'];
        const baseline = getComputedStyle(links[0]);
        return form.querySelector('input') && fields.every(field => {
            const {left,right,width,height} = field.getBoundingClientRect();
            return width > 0 && height > 0 && left >= 0 && right <= document.documentElement.clientWidth + 1;
        }) && document.documentElement.scrollWidth <= document.documentElement.clientWidth
            && links.every(link => styles.every(style => getComputedStyle(link)[style] === baseline[style]));
    }"""), heading


def check_native_zoom(context, page):
    page.set_viewport_size({'width':1440,'height':900})
    cdp=context.new_cdp_session(page)
    settings=context.new_page()
    settings.goto('chrome://settings/appearance')
    try:
        page.bring_to_front()
        for percent in (80,90,100,110,125,150,200):
            zoom=percent/100
            settings.evaluate('zoom => chrome.settingsPrivate.setDefaultZoom(zoom)',zoom)
            for _ in range(60):
                ratio,width,scale=page.evaluate('[devicePixelRatio,innerWidth,visualViewport.scale]')
                if abs(ratio-zoom)<.001 and abs(width*zoom-1440)<=2 and scale==1:
                    break
                time.sleep(.05)
            else:
                raise AssertionError(f'Chrome page zoom {percent}% did not apply: {ratio}, {width}, {scale}')
            check_welcome_layout(page)
            if percent in (100,125,150,200):
                # The capture clip uses device-independent pixels, including the page zoom.
                bounds=cdp.send('Page.getLayoutMetrics')['contentSize']
                capture=cdp.send('Page.captureScreenshot',{'format':'png','captureBeyondViewport':True,
                    'clip':{**bounds,'scale':1}})
                (OUT/f'auth-welcome-zoom-{percent}.png').write_bytes(b64decode(capture['data']))
            page.get_by_role('button',name='Увійти',exact=True).click()
            check_form_layout(page,'Вхід до акаунта')
            page.get_by_role('button',name='Забули пароль?').click()
            check_form_layout(page,'Відновлення доступу')
            page.get_by_role('button',name='Повернутися до входу').click()
            page.get_by_role('button',name='На початковий екран').click()
            page.get_by_role('button',name='Зареєструватися',exact=True).click()
            check_form_layout(page,'Реєстрація')
            page.get_by_role('button',name='На початковий екран').click()
    finally:
        settings.evaluate('chrome.settingsPrivate.setDefaultZoom(1)')
        settings.close()
        cdp.detach()
    assert page.evaluate('devicePixelRatio === 1 && innerWidth === 1440'), 'Chrome zoom did not reset'


def run():
    email=f'entry-{uuid4().hex}@test.invalid'
    password=secrets.token_urlsafe(20)+'7'
    replacement=secrets.token_urlsafe(20)+'8'
    OUT.mkdir(exist_ok=True,parents=True)
    with isolated_site() as origin, TemporaryDirectory() as directory, sync_playwright() as pw:
        def launch():
            return pw.chromium.launch_persistent_context(directory,executable_path=CHROME,headless=False,
                                                         viewport={'width':1440,'height':900},args=['--hide-scrollbars'])
        ctx=launch()
        page=ctx.pages[0]
        requests=[]
        page.on('request',lambda r:requests.append(r.url))
        page.goto(origin+'/#parameters/settings')
        welcome=page.locator('.auth-welcome')
        car=welcome.get_by_alt_text('Білий навчальний автомобіль')
        expect(car).to_be_visible()
        expect(welcome.locator('.auth-welcome-cones')).to_be_visible()
        for css,width,height in [('.auth-welcome-car',826,492),('.auth-welcome-cones',238,143)]:
            assert welcome.locator(css).evaluate("""(img, [width,height]) => img.complete
                && img.naturalWidth === width && img.naturalHeight === height
                && new URL(img.src).origin === location.origin""",[width,height])
        road=welcome.locator('.auth-welcome-road')
        expect(road.locator('path')).to_have_count(3)
        assert road.evaluate("""road => {
            const [surface, near, far] = road.querySelectorAll('path');
            const start = near.getPointAtLength(0);
            const join = far.getPointAtLength(0);
            return start.x === join.x && start.y === join.y && getComputedStyle(surface).stroke === 'none'
                && parseFloat(getComputedStyle(near).strokeWidth) > parseFloat(getComputedStyle(far).strokeWidth)
                && [near, far].every(marking => {
                    const length = marking.getTotalLength();
                    return getComputedStyle(marking).strokeDasharray !== 'none'
                        && Array.from({length: 120}, (_, step) => length * step / 120)
                            .every(distance => surface.isPointInFill(marking.getPointAtLength(distance)));
                });
        }""")
        expect(page.locator('.auth-form')).to_have_count(0)
        check_native_zoom(ctx,page)
        sizes=[(320,568),(360,800),(390,844),(768,1024),(1024,768),(1440,900)]

        def capture(name, require_visible=None):
            for width,height in sizes:
                page.set_viewport_size({'width':width,'height':height})
                assert page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth'), (name,width)
                if name=='welcome':
                    check_welcome_layout(page)
                if require_visible:
                    box=require_visible.bounding_box()
                    assert box['y']+box['height']<=height, (name,width,box)
                page.screenshot(path=str(OUT/f'auth-{name}-{width}.png'),full_page=True)

        def check_transition(name):
            row=page.get_by_role('button',name=name,exact=True)
            expect(row).to_be_visible()
            assert row.evaluate("""button => {
                const [question, action] = button.children;
                const first = getComputedStyle(question);
                const second = getComputedStyle(action);
                return first.fontSize === second.fontSize && first.lineHeight === second.lineHeight
                    && first.color !== second.color && button.getBoundingClientRect().height >= 44;
            }""")
            return row

        signup=welcome.get_by_role('button',name='Зареєструватися',exact=True)
        capture('welcome')
        signup.click()
        expect(page.get_by_role('heading',name='Реєстрація')).to_be_visible()
        expect(page.get_by_text('Щонайменше 12 символів',exact=True)).to_be_visible()
        expect(page.get_by_text('Принаймні одна цифра',exact=True)).to_be_visible()
        expect(page.get_by_role('heading',name='КРАЩА АВТОШКОЛА ПОРУЧ З ВАМИ')).to_have_count(0)
        for label in ('Ім’я','Прізвище','Email','Пароль','Повторіть пароль'):
            expect(register_input(page,label)).to_have_attribute('required','')
            expect(page.locator('label').filter(has_text=re.compile(r'^'+re.escape(label)+r'\s*\*$'))).to_be_visible()
        for label in ('По батькові',"Код автошколи (необов'язково)"):
            expect(register_input(page,label)).not_to_have_attribute('required','')
            expect(page.locator('label').filter(has_text=re.compile('^'+re.escape(label)+'$'))).to_be_visible()
        capture('register')
        check_transition('Уже маєте акаунт? Увійти').press('Enter')
        expect(page.get_by_role('heading',name='Вхід до акаунта')).to_be_visible()
        expect(page.get_by_role('heading',name='КРАЩА АВТОШКОЛА ПОРУЧ З ВАМИ')).to_have_count(0)
        check_transition('Немає акаунта? Зареєструватися')
        page.get_by_role('button',name='Забули пароль?').click()
        expect(page.get_by_role('heading',name='Відновлення доступу',exact=True)).to_be_visible()
        expect(page.get_by_role('heading',name='КРАЩА АВТОШКОЛА ПОРУЧ З ВАМИ')).to_have_count(0)
        page.get_by_role('button',name='Повернутися до входу').click()
        page.get_by_role('button',name='На початковий екран').click()
        expect(car).to_be_visible()
        welcome.get_by_role('button',name='Увійти',exact=True).click()
        expect(page.get_by_role('heading',name='Вхід до акаунта')).to_be_visible()
        form=page.get_by_role('button',name='Увійти',exact=True)
        expect(form).to_be_visible()
        assert not any('/api/me/' in url or '/api/exams/' in url for url in requests)
        expect(page.locator('.bottom-nav')).to_have_count(0)
        expect(page.locator('.auth-wordmark-text > span')).to_have_text(['КОРПОРАЦІЯ','АВТОШКІЛ'])
        capture('login',form)
        page.get_by_label('Пароль',exact=True).fill(password)
        page.get_by_role('button',name='Показати пароль').click()
        expect(page.get_by_label('Пароль',exact=True)).to_have_attribute('type','text')
        page.get_by_role('button',name='Приховати пароль').click()
        expect(page.get_by_label('Пароль',exact=True)).to_have_attribute('type','password')
        # A legacy guest bookmark is personal to this isolated browser.
        csrf={'X-CSRF-Token':ctx.request.get(origin+'/api/session').json()['csrf_token']}
        assert ctx.request.put(origin+'/api/bookmarks/1004',headers=csrf).ok
        check_transition('Немає акаунта? Зареєструватися').click()
        expect(page.get_by_role('heading',name='Реєстрація')).to_be_visible()
        page.go_back()
        expect(form).to_be_visible()
        check_transition('Немає акаунта? Зареєструватися').click()
        register_input(page,'Ім’я').fill('Тест')
        register_input(page,'Прізвище').fill('Входу')
        register_input(page,'Email').fill(email)
        register_input(page,'Пароль').fill(password)
        send=page.get_by_role('button',name='Надіслати код')
        expect(send).to_be_disabled()
        repeat=register_input(page,'Повторіть пароль')
        repeat.fill('wrong-password1')
        expect(page.get_by_text('Паролі не збігаються',exact=True)).to_be_visible()
        expect(send).to_be_disabled()
        page.get_by_role('button',name='Показати повторний пароль').click()
        expect(repeat).to_have_attribute('type','text')
        expect(register_input(page,'Пароль')).to_have_attribute('type','password')
        page.get_by_role('button',name='Приховати повторний пароль').click()
        expect(repeat).to_have_attribute('type','password')
        repeat.fill(password)
        expect(send).to_be_disabled()
        page.get_by_role('checkbox',name=re.compile('^Погоджуюся з умовами')).check()
        expect(send).to_be_enabled()
        send.click()
        code_field=page.get_by_label('Код підтвердження',exact=True)
        expect(code_field).to_be_visible()
        previous,code=read_mail(email)
        code_field.fill(code)
        page.get_by_role('button',name='Підтвердити код').click()
        expect(page.locator('.bottom-nav')).to_be_visible()
        expect(page).to_have_url(origin+'/#parameters/settings')
        registered=ctx.request.get(origin+'/api/account').json()
        owner=registered['id']
        assert not registered['school_access'] and registered['middle_name']==''
        assert owner and ctx.request.get(origin+'/api/me/statistics').json()['overall']['bookmarked']==1
        ctx.close()
        ctx=launch()
        page=ctx.pages[0]
        page.goto(origin)
        expect(page.locator('.bottom-nav')).to_be_visible()
        expect(page.locator('.auth-welcome')).to_have_count(0)
        assert ctx.request.get(origin+'/api/account').json()['id']==owner
        logout(page)
        page.goto(origin+'/#parameters/profile')
        login(page,email,'incorrect-password-1')
        expect(page.get_by_role('alert')).to_contain_text('Неправильний')
        login(page,email,password)
        expect(page.locator('.bottom-nav')).to_be_visible()
        expect(page).to_have_url(origin+'/#parameters/profile')
        logout(page)
        open_login(page)
        page.get_by_role('button',name='Забули пароль?').click()
        page.get_by_label('Email',exact=True).fill(email)
        page.get_by_role('button',name='Надіслати код').click()
        expect(page.get_by_label('Код підтвердження')).to_be_visible()
        _,code=read_mail(email,previous)
        page.get_by_label('Код підтвердження').fill(code)
        page.get_by_label('Новий пароль',exact=True).fill(replacement)
        page.get_by_role('button',name='Підтвердити код').click()
        expect(page.locator('.bottom-nav')).to_be_visible()
        key=account_post(ctx,origin,'/recovery-keys')['keys'][0]
        logout(page)
        open_login(page)
        page.get_by_role('button',name='Забули пароль?').click()
        page.get_by_role('button',name='Маю резервний ключ').click()
        page.get_by_label('Ключ відновлення',exact=True).fill(key)
        page.get_by_role('button',name='Відновити доступ',exact=True).click()
        expect(page.locator('.bottom-nav')).to_be_visible()
        assert ctx.request.get(origin+'/api/account').json()['id']==owner
        logout(page)
        check_installed_pwa(ctx,origin,email,replacement)
        login(page,email,replacement)
        expect(page.locator('.bottom-nav')).to_be_visible()
        ctx.close()
        with pw.chromium.launch(executable_path=CHROME,headless=True) as browser:
            with browser.new_context(**pw.devices['Pixel 7']) as android:
                mobile=android.new_page()
                mobile.goto(origin)
                check_welcome_layout(mobile)
                mobile.screenshot(path=str(OUT/'auth-welcome-android.png'),full_page=True,scale='css')
                mobile.get_by_role('button',name='Увійти',exact=True).tap()
                check_form_layout(mobile,'Вхід до акаунта')
                mobile.get_by_role('button',name='На початковий екран').tap()
                mobile.get_by_role('button',name='Зареєструватися',exact=True).tap()
                check_form_layout(mobile,'Реєстрація')
            for slot in (2,3,4):
                other=browser.new_context(**pw.devices['Pixel 7'])
                mobile=other.new_page()
                mobile.goto(origin)
                login(mobile,email,replacement)
                if slot<4:expect(mobile.locator('.bottom-nav')).to_be_visible()
                else:
                    expect(mobile.get_by_role('alert')).to_contain_text('3 пристрої')
                    expect(mobile.locator('.bottom-nav')).to_have_count(0)
                other.close()
            with connect() as db:
                admin=db.execute("""SELECT i.subject FROM learner_account a JOIN account_identity i ON i.account_id=a.id
                    WHERE a.role='admin' AND a.deleted_at IS NULL AND i.provider='email' AND i.subject LIKE 'test-%@test.invalid'
                    AND a.password_hash IS NOT NULL AND (SELECT count(*) FROM account_device d
                    WHERE d.account_id=a.id AND d.slot IS NOT NULL)<3 ORDER BY i.verified_at DESC LIMIT 1""").fetchone()
            assert admin,'Run isolated backend account tests to provision their admin fixture'
            admin_page=browser.new_page()
            admin_page.goto(origin+'/#admin')
            login(admin_page,admin['subject'],'Synthetic strong test password 1')
            expect(admin_page.locator('.admin-page')).to_be_visible()
            check_registration_codes(browser,pw.devices['Pixel 7'],origin,admin_page.context,password)
    print('Passed Chrome zoom 80/90/100/110/125/150/200%, six widths, Android emulation, installed PWA, welcome and auth forms, Mailpit, backup key, rating, PRO registration and fallback, guest bookmark and device limit.')


if __name__=='__main__':
    run()
