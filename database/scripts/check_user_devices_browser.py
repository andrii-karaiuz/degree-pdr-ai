"""Exercise the user-device page in Chrome and the isolated account database."""
import re
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from author_notes_isolated import DATABASE, connect
from check_accounts_browser import CHROME, PASSWORD, ROOT
from check_cabinet_browser import api
from check_forum_browser import new_context
from check_phone_browser import site
from check_users_rating_browser import open_admin, signup
from manage_account_admin import update_role

OUT = ROOT/'database/generated/user-device-checks'


def open_devices(page, origin, email, user_number):
    nav = open_admin(page, origin)
    nav.get_by_role('button', name='Користувачі').click()
    page.get_by_role('searchbox', name='Пошук користувачів').fill(email)
    page.locator('.admin-users-table tbody tr').filter(has_text=email).click()
    card = page.get_by_role('region', name='Картка користувача')
    expect(card.get_by_text('2/3', exact=True)).to_be_visible()
    card.get_by_role('button', name='Пристрої та сеанси').click()
    panel = page.get_by_role('region', name='Пристрої користувача')
    expect(panel.get_by_role('heading', name=f'Пристрої користувача № {user_number:04d}')).to_be_visible()
    expect(card).to_be_hidden()
    expect(panel.get_by_text('Довірені пристрої: 2 із 3')).to_be_visible()
    expect(panel.get_by_role('heading', name='Chrome · Windows')).to_be_visible()
    expect(panel.get_by_role('heading', name='Chrome · Android')).to_be_visible()
    expect(panel.get_by_role('checkbox')).to_have_count(2)
    expect(panel.get_by_role('button', name='Завершити вибрані')).to_be_disabled()
    expect(panel.get_by_text('Попередній перегляд')).to_have_count(0)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
    return nav, panel


def capture(page, name):
    page.evaluate('window.scrollTo(0,0)')
    page.screenshot(path=str(OUT/(name+'.png')),full_page=True,scale='css',animations='disabled',
                    style='.bottom-nav, .skip-link { visibility:hidden }')


def check_unbind_phrase(page, device_row):
    device_row.get_by_role('button',name=re.compile('^Відв’язати пристрій')).click()
    dialog=page.get_by_role('dialog',name='Відв’язати пристрій?')
    dialog.get_by_label('Поточний пароль',exact=True).fill(PASSWORD)
    dialog.get_by_role('button',name='Підтвердити особу').click()
    dialog.get_by_label('Причина',exact=True).fill('Ізольована перевірка Chrome')
    phrase=dialog.get_by_role('textbox',name='Перевірочна фраза')
    submit=dialog.get_by_role('button',name='Підтвердити відв’язування')
    check=dialog.locator('.admin-phrase-check')
    expect(phrase).to_have_attribute('placeholder','admin')
    expect(phrase).to_have_value('')
    expect(submit).to_be_disabled()
    expect(check).to_have_count(0)
    assert phrase.evaluate("node => getComputedStyle(node, '::placeholder').color") == 'rgb(148, 149, 156)'
    phrase.fill('Admin')
    expect(phrase).to_have_value('Admin')
    expect(phrase).to_have_css('color','rgb(40, 40, 46)')
    expect(phrase).to_have_css('font-weight','400')
    expect(submit).to_be_disabled()
    expect(check).to_have_count(0)
    expect(dialog.get_by_role('alert')).to_have_count(0)
    border=phrase.evaluate('node => getComputedStyle(node).borderColor')
    phrase.fill('admin')
    expect(check).to_be_visible()
    expect(check).to_have_css('color','rgb(39, 129, 81)')
    expect(phrase).to_have_css('border-color',border)
    expect(submit).to_be_enabled()
    field_box,check_box=phrase.bounding_box(),check.bounding_box()
    assert field_box['x'] < check_box['x'] < check_box['x']+check_box['width'] < field_box['x']+field_box['width']
    phrase.clear()
    expect(check).to_have_count(0)
    expect(submit).to_be_disabled()
    phrase.fill('admin')
    return dialog,submit


def check_bulk_phrase(page, identity):
    page.get_by_role('button',name='Пристрої',exact=True).click()
    panel=page.get_by_role('region',name='Масові дії з пристроями')
    panel.get_by_label('Номери або ID').fill(identity)
    panel.get_by_role('button',name='Попередній перегляд').click()
    panel.get_by_label('Поточний пароль',exact=True).fill(PASSWORD)
    panel.get_by_role('button',name='Підтвердити особу').click()
    panel.get_by_label('Причина',exact=True).fill('Перевірка форми масових дій')
    phrase=panel.get_by_role('textbox',name='Перевірочна фраза')
    submit=panel.get_by_role('button',name='Завершити сеанси',exact=True)
    expected='ПІДТВЕРДЖУЮ ЗАВЕРШЕННЯ СЕАНСІВ'
    expect(phrase).to_have_attribute('placeholder',expected)
    hint=panel.locator('.admin-phrase-long-hint')
    expect(hint).to_be_visible()
    expect(hint).to_have_text(expected)
    assert hint.evaluate('node => node.scrollWidth <= node.clientWidth')
    expect(submit).to_be_disabled()
    phrase.fill(expected)
    expect(hint).to_be_hidden()
    expect(panel.locator('.admin-phrase-check')).to_be_visible()
    expect(submit).to_be_enabled()


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    with site(False) as (origin, mail, _), sync_playwright() as pw:
        with pw.chromium.launch(executable_path=CHROME, headless=True, args=['--disable-background-networking']) as browser:
            desktop = {'viewport':{'width':1440,'height':1000}}
            phone = pw.devices['Pixel 7'] | {'viewport':{'width':390,'height':844}}
            operator, learner, learner_phone = (new_context(browser, **options) for options in (desktop, desktop, phone))
            prefix = 'device-page-'+uuid4().hex[:12]
            admin_email = prefix+'-admin@test.invalid'
            email = prefix+'-learner@test.invalid'
            administrator = signup(operator,origin,mail,admin_email,'Ганна','Бондар')
            identity = signup(learner,origin,mail,email,'Олена','Водійко')
            with connect(write=True) as db:
                assert db.info.dbname == DATABASE
                update_role(db,administrator,'admin')
                number = db.execute('SELECT user_number FROM learner_account WHERE id=%s',(identity,)).fetchone()['user_number']
            api(operator,origin,'/api/account/login',{'login':admin_email,'password':PASSWORD})
            api(learner_phone,origin,'/api/account/login',{'login':email,'password':PASSWORD})
            route = '/api/account/admin/users/'+identity+'/devices'
            assert learner.request.get(origin+route).status==403

            page=operator.new_page()
            nav,panel=open_devices(page,origin,email,number)
            capture(page,'devices-desktop')
            panel.get_by_role('checkbox').nth(0).check()
            panel.get_by_role('checkbox').nth(1).check()
            panel.get_by_role('button', name='Завершити вибрані').click()
            dialog=page.get_by_role('dialog', name='Завершення сеансів')
            expect(dialog).to_contain_text('Буде завершено 2 сеанси.')
            expect(dialog.get_by_role('textbox')).to_have_count(0)
            capture(page,'devices-confirmation')
            dialog.get_by_role('button', name='Скасувати').click()

            mobile_operator=new_context(browser, storage_state=operator.storage_state(), **phone)
            mobile=mobile_operator.new_page()
            _,phone_panel=open_devices(mobile,origin,email,number)
            capture(mobile,'devices-mobile')
            mobile.set_viewport_size({'width':320,'height':844})
            assert mobile.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            mobile_row=phone_panel.locator('.admin-device-row').filter(has_text='Chrome · Android')
            mobile_unbind,_=check_unbind_phrase(mobile,mobile_row)
            mobile_unbind.screenshot(path=str(OUT/'device-phrase-mobile.png'),scale='css',animations='disabled')
            mobile_unbind.get_by_role('button',name='Скасувати').click()
            mobile_row.get_by_role('button',name=re.compile('^Завершити сеанс ')).click()
            mobile.get_by_role('dialog').get_by_role('button',name='Підтвердити').click()
            expect(mobile_row.get_by_text('Активних сеансів немає')).to_be_visible()
            expect(phone_panel.get_by_text('Довірені пристрої: 2 із 3')).to_be_visible()
            assert learner_phone.request.get(origin+'/api/me/preferences').status==401
            assert learner.request.get(origin+'/api/me/preferences').ok
            api(learner_phone,origin,'/api/account/login',{'login':email,'password':PASSWORD})
            check_bulk_phrase(mobile,identity)

            panel.get_by_role('button',name='До користувача').click()
            card=page.get_by_role('region',name='Картка користувача')
            expect(card.get_by_text('2/3',exact=True)).to_be_visible()
            card.get_by_role('button',name='Пристрої та сеанси').click()
            expect(panel.get_by_role('checkbox')).to_have_count(2)
            panel.get_by_role('checkbox').nth(0).check()
            panel.get_by_role('checkbox').nth(1).check()
            panel.get_by_role('button',name='Завершити вибрані').click()
            dialog.get_by_role('button',name='Підтвердити').click()
            expect(dialog).to_have_count(0)
            expect(panel.get_by_text('Завершено 2 сеанси.',exact=True)).to_be_visible()
            for client in (learner,learner_phone):
                info=client.request.get(origin+'/api/account')
                assert info.ok and not info.json()['authenticated']
            api(learner,origin,'/api/account/login',{'login':email,'password':PASSWORD})
            api(learner_phone,origin,'/api/account/login',{'login':email,'password':PASSWORD})

            panel.get_by_role('button',name='До користувача').click()
            card.get_by_role('button',name='Пристрої та сеанси').click()
            expect(panel.get_by_role('checkbox')).to_have_count(2)
            panel.get_by_role('button', name='Завершити всі сеанси').click()
            expect(dialog).to_contain_text('Буде завершено 2 сеанси.')
            dialog.get_by_role('button', name='Підтвердити').click()
            expect(dialog).to_have_count(0)
            expect(panel.get_by_text('Завершено 2 сеанси.',exact=True)).to_be_visible()
            expect(panel.get_by_text('Активних сеансів немає')).to_have_count(2)
            expect(panel.get_by_text('Довірені пристрої: 2 із 3')).to_be_visible()

            unbind,submit=check_unbind_phrase(page,panel.locator('.admin-device-row').filter(has_text='Chrome · Android'))
            unbind.screenshot(path=str(OUT/'device-phrase-desktop.png'),scale='css',animations='disabled')
            submit.click()
            expect(panel.get_by_text('Довірені пристрої: 1 із 3')).to_be_visible()
            panel.get_by_role('button',name='До користувача').click()
            expect(card.get_by_text('1/3',exact=True)).to_be_visible()
            nav.get_by_role('button',name='Журнал').click()
            page.get_by_text('Відв’язано пристрої',exact=True).first.click()
            expect(page.get_by_text('Сеанси (0): —',exact=True).first).to_be_visible()
            print(f'Chrome {browser.version}: desktop/mobile phrase states, exact confirmations, preserved slots, unbinding and audit.')


if __name__=='__main__':
    run()
