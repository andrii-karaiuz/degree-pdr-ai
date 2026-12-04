"""Exercise school contacts and student lifecycle in Chrome against the isolated DB only."""
import json
import socket
import time
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from check_accounts_browser import (
    CHROME, LOCAL, OUT, account_panel, confirm, connect, DATABASE, login, prepare,
    registration, state, update_role,
)


def run(api_origin, read_code):
    report={'database':DATABASE,'isolated':True,'url':LOCAL,'widths':[320,390,768,1440]}
    suffix=uuid4().hex[:10]
    email=f'lifecycle-{suffix}@test.invalid'
    admin_email=f'lifecycle-admin-{suffix}@test.invalid'
    errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=CHROME,headless=True)
        expect.set_options(timeout=15000)

        def new_page(**options):
            context=browser.new_context(timezone_id='Europe/Kyiv',**options)
            context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
            def route_api(route):
                url=urlsplit(route.request.url)
                if f'{url.scheme}://{url.netloc}'!=LOCAL:
                    route.abort()
                elif url.path.startswith('/api/'):
                    route.fulfill(response=route.fetch(url=api_origin+url.path+('?' + url.query if url.query else '')))
                else:
                    route.continue_()
            context.route('**/*',route_api)
            page=context.new_page()
            page.set_default_timeout(15000)
            page.on('pageerror',lambda error:errors.append(str(error)))
            return page

        def call(page,path,body=None,method='GET'):
            headers={'X-CSRF-Token':state(page.context,api_origin)['csrf_token']}
            return page.context.request.fetch(api_origin+'/api/account'+path,method=method,headers=headers,data=body)

        def screenshot(page,name):
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1'),name
            page.screenshot(path=str(OUT/f'lifecycle-{name}.png'),animations='disabled')

        owner=new_page(viewport={'width':1440,'height':1000},permissions=['clipboard-read','clipboard-write'])
        registration(owner,LOCAL,api_origin,email,read_code)
        panel=account_panel(owner)
        panel.get_by_role('button',name="Зв'язатися з нами",exact=True).click()
        contacts=panel.locator('.school-purchase-panel')
        expect(contacts.locator('.school-purchase-phone')).to_have_text('+380 68 77 800 77')
        expect(contacts.get_by_role('link',name='Телефон',exact=True)).to_have_attribute('href','tel:+380687780077')
        expect(contacts.get_by_role('link',name='Viber',exact=True)).to_have_attribute('href','viber://chat?number=%2B380687780077')
        expect(contacts.get_by_role('link',name='Telegram',exact=True)).to_have_attribute('href','https://t.me/driveschools')
        expect(contacts.get_by_role('link',name='WhatsApp',exact=True)).to_have_attribute('href','https://wa.me/380687780077')
        expect(contacts.get_by_role('status')).to_have_count(0)
        contacts.get_by_role('button',name='Скопіювати номер телефону').click()
        expect(contacts.get_by_role('status')).to_have_text('Номер скопійовано')
        assert owner.evaluate('navigator.clipboard.readText()')=='+380687780077'
        expect(contacts.get_by_role('status')).to_have_count(0,timeout=5000)
        contacts.scroll_into_view_if_needed()
        screenshot(owner,'contacts-desktop')
        for width in (768,390,320):
            owner.set_viewport_size({'width':width,'height':900})
            contacts.scroll_into_view_if_needed()
            assert owner.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        mobile=new_page(**p.devices['Pixel 7'],storage_state=owner.context.storage_state())
        mobile.goto(LOCAL+'/#parameters')
        mobile.get_by_role('button',name="Зв'язатися з нами",exact=True).click()
        expect(mobile.locator('.school-purchase-phone a')).to_have_attribute('href','tel:+380687780077')
        mobile.locator('.school-purchase-panel').scroll_into_view_if_needed()
        screenshot(mobile,'contacts-mobile')
        report['contacts']={'links':True,'centered_field':True,'clipboard':True,'transient_feedback':True,'android_dial_link':True}

        operator=new_page(viewport={'width':1440,'height':1000})
        admin_id=registration(operator,LOCAL,api_origin,admin_email,read_code)
        with connect(write=True) as conn:
            assert conn.info.dbname==DATABASE
            update_role(conn,admin_id,'admin')
        operator.reload()
        login(operator,LOCAL,admin_email)
        account_panel(operator).get_by_role('button',name='Адмінпанель',exact=True).click()
        view=operator.get_by_role('region',name='Адмінпанель',exact=True)
        tabs=view.get_by_role('navigation',name='Розділи адмінпанелі')
        tabs.get_by_role('button',name='Коди доступу',exact=True).click()
        form=view.get_by_role('region',name='Створення кодів',exact=True)
        today=operator.evaluate("(()=>{const d=new Date();return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')})()")
        expect(form.get_by_label('Дата купівлі')).to_have_value(today)
        confirm(operator,form)
        form.get_by_label('Кількість').fill('2')
        form.get_by_label('Ім’я покупця').fill('Перевірка архіву')
        with operator.expect_response(lambda r:r.url.endswith('/api/account/admin/codes') and r.request.method=='POST') as issued:
            form.get_by_role('button',name='Створити партію').click()
        assert issued.value.ok,issued.value.text()
        active,pending=issued.value.json()['items']
        operator.get_by_role('dialog').get_by_role('button',name='Готово',exact=True).click()
        tabs.get_by_role('button',name='Учні',exact=True).click()

        def open_student(number):
            view.get_by_label('Пошук',exact=True).fill(str(number))
            view.get_by_role('button',name='Знайти',exact=True).click()
            view.get_by_role('button',name=f'Відкрити учня {number:04d}',exact=True).click()
            card=view.get_by_role('region',name='Картка учня',exact=True)
            expect(card).to_be_visible()
            return card

        number=active['number']
        path=f'/admin/students/{number}'
        card=open_student(number)
        expect(card).to_contain_text('Створив: '+admin_email)
        expect(card.get_by_label('Дата купівлі')).to_have_value(today)
        card.get_by_label('Дата купівлі').fill('2020-02-03')
        card.get_by_label('Ім’я та прізвище').fill('Олена Тестова')
        card.get_by_role('button',name='Зберегти',exact=True).click()
        expect(card.get_by_role('status')).to_contain_text('збережено')
        view.get_by_role('button',name='← До списку',exact=True).click()
        card=open_student(number)
        expect(card.get_by_label('Дата купівлі')).to_have_value('2020-02-03')
        assert call(owner,'/activate',{'code':active['code']},'POST').ok
        view.get_by_role('button',name='← До списку',exact=True).click()
        card=open_student(number)
        expect(card).to_contain_text(email)
        screenshot(operator,'student-card-desktop')
        card.get_by_role('button',name='Архівувати учня',exact=True).click()
        confirmation=card.get_by_role('region',name='Підтвердження дії з учнем',exact=True)
        expect(confirmation).to_contain_text('Акаунт і результати навчання буде збережено')
        confirmation.get_by_role('button',name='Скасувати',exact=True).click()
        assert call(operator,path).json()['archived_at'] is None
        card.get_by_role('button',name='Архівувати учня',exact=True).click()
        confirmation.get_by_role('button',name='Підтвердити',exact=True).click()
        expect(card.get_by_role('status')).to_contain_text('архівовано')
        assert not state(owner.context,api_origin)['account']['school_access']
        assert state(owner.context,api_origin)['account']['authenticated']
        view.get_by_role('button',name='← До списку',exact=True).click()
        expect(view.get_by_role('button',name=f'Відкрити учня {number:04d}',exact=True)).to_have_count(0)
        view.get_by_label('Список учнів').select_option('archive')
        expect(view.get_by_role('button',name=f'Відкрити учня {number:04d}',exact=True)).to_be_visible()
        operator.set_viewport_size({'width':390,'height':900})
        screenshot(operator,'archive-mobile')
        card=open_student(number)
        card.get_by_role('button',name='Повернути до списку',exact=True).click()
        card.get_by_role('region',name='Підтвердження дії з учнем').get_by_role('button',name='Підтвердити',exact=True).click()
        expect(card.get_by_role('status')).to_contain_text('Доступ залишається відкликаним')
        assert not state(owner.context,api_origin)['account']['school_access']
        expect(card.get_by_label('Дата купівлі')).to_have_value('2020-02-03')
        view.get_by_role('button',name='← До списку',exact=True).click()
        expect(view.get_by_role('button',name=f'Відкрити учня {number:04d}',exact=True)).to_have_count(0)
        view.get_by_label('Список учнів').select_option('main')
        expect(view.get_by_role('button',name=f'Відкрити учня {number:04d}',exact=True)).to_be_visible()
        report['student']={'local_date_default':True,'date_preserved':True,'creator_email':True,
            'archive_confirmation':True,'access_revoked':True,'account_preserved':True,'archive_filter':True,
            'restore_does_not_grant_access':True}

        card=open_student(pending['number'])
        card.get_by_role('button',name='Видалити помилковий запис',exact=True).click()
        card.get_by_role('region',name='Підтвердження дії з учнем').get_by_role('button',name='Підтвердити',exact=True).click()
        expect(view.get_by_label('Пошук',exact=True)).to_be_visible()
        assert call(operator,f"/admin/students/{pending['number']}").status==404
        assert call(owner,'/activate',{'code':pending['code']},'POST').status==422
        report['delete']={'unlinked_only':True,'code_annulled':True}
        tabs.get_by_role('button',name='Журнал',exact=True).click()
        for action in ('Створено учня','Активовано код','Архівовано учня','Повернуто з архіву','Видалено помилковий запис'):
            expect(view.get_by_role('row').filter(has_text=action).first).to_be_visible()
        updated=view.get_by_role('row').filter(has_text='Змінено дані учня').first
        updated.get_by_text('Змінено дані учня',exact=True).click()
        expect(updated).to_contain_text('03.02.2020')
        expect(updated).to_contain_text(admin_email)
        for width in (320,390,768,1440):
            operator.set_viewport_size({'width':width,'height':1000})
            assert operator.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
        report.update(journal=True,page_errors=errors,chrome=browser.version)
        assert not errors,errors
        browser.close()
    return report


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    mailbox={}
    def deliver(_,channel,address,code):
        assert channel=='email' and address.endswith('@test.invalid')
        mailbox[address]=code
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0))
        api_origin=f'http://127.0.0.1:{listener.getsockname()[1]}'
        server=prepare(api_origin,LOCAL)
        with patch('backend.app.account_providers.deliver',side_effect=deliver):
            thread=Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True)
            thread.start()
            try:
                for _ in range(150):
                    if server.started:break
                    time.sleep(0.05)
                assert server.started
                report=run(api_origin,mailbox.__getitem__)
                (OUT/'lifecycle-browser.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                print(json.dumps(report,ensure_ascii=False))
            finally:
                server.should_exit=True
                thread.join(timeout=10)


if __name__=='__main__':
    main()
