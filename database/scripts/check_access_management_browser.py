"""Check code delivery with real Chrome and the named isolated PostgreSQL only."""
import csv
import io
import json
import socket
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect,sync_playwright
from check_accounts_browser import CHROME,LOCAL,OUT,account_panel,confirm,connect,DATABASE,login,prepare,registration,state,update_role


def run(api_origin,read_code):
    errors=[]
    suffix=uuid4().hex[:10]
    report={'database':DATABASE,'isolated':True,'widths':[320,390,768,1440]}
    with sync_playwright() as p,TemporaryDirectory(prefix='pdr-codes-') as downloads:
        browser=p.chromium.launch(executable_path=CHROME,headless=True)
        expect.set_options(timeout=12000)
        def page():
            context=browser.new_context(viewport={'width':1440,'height':1000},timezone_id='Europe/Kyiv',
                permissions=['clipboard-read','clipboard-write'])
            context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
            def route_request(route):
                url=urlsplit(route.request.url)
                if f'{url.scheme}://{url.netloc}'!=LOCAL:route.abort()
                elif url.path.startswith('/api/'):
                    route.fulfill(response=route.fetch(url=api_origin+url.path+('?' + url.query if url.query else '')))
                else:route.continue_()
            context.route('**/*',route_request)
            tab=context.new_page()
            tab.set_default_timeout(15000)
            tab.on('pageerror',lambda error:errors.append(str(error)))
            return tab
        def call(tab,path,body=None,method='GET'):
            token=state(tab.context,api_origin)['csrf_token']
            return tab.context.request.fetch(api_origin+'/api/account'+path,method=method,
                headers={'X-CSRF-Token':token},data=body)
        def capture(tab,name):
            assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            tab.screenshot(path=str(OUT/f'codes-{name}.png'),animations='disabled')
        operator=page()
        email=f'codes-admin-{suffix}@test.invalid'
        admin_id=registration(operator,LOCAL,api_origin,email,read_code)
        with connect(write=True) as conn:
            assert conn.info.dbname==DATABASE
            update_role(conn,admin_id,'admin')
        operator.reload()
        login(operator,LOCAL,email)
        account_panel(operator).get_by_role('button',name='Адмінпанель',exact=True).click()
        view=operator.get_by_role('region',name='Адмінпанель',exact=True)
        tabs=view.get_by_role('navigation',name='Розділи адмінпанелі')
        form=view.get_by_role('region',name='Створення кодів')
        form.get_by_label('Кількість кодів').fill('6')
        with operator.expect_response(lambda r:r.url.endswith('/api/account/admin/codes') and r.request.method=='POST') as created:
            form.get_by_role('button',name='Створити коди',exact=True).click()
        assert created.value.ok;batch=created.value.json()['items'];number=batch[0]['number']
        expect(view.get_by_role('region',name='Масові дії з пристроями')).to_have_count(0)
        def row(n=number):
            return view.get_by_role('row').filter(has=operator.get_by_text(f'{n:04d}',exact=True))
        row().get_by_role('button',name=f'Додати покупця до запису {number}').click()
        entry=row().get_by_role('textbox')
        entry.fill('Не зберігати');entry.press('Escape');expect(row().get_by_role('textbox')).to_have_count(0)
        row().get_by_role('button',name=f'Додати покупця до запису {number}').click()
        row().get_by_role('textbox').fill('Петро Коваль')
        row().get_by_role('button',name='Зберегти',exact=True).click()
        expect(row()).to_contain_text('Петро Коваль')
        record=call(operator,f'/admin/students/{number}').json();purchase=record['purchased_on'];assert purchase
        view.get_by_label('Пошук',exact=True).fill(str(number));view.get_by_role('button',name='Знайти',exact=True).click()
        view.get_by_label('Статус').select_option('pending');view.get_by_label('Сортування').select_option('oldest')
        nav=view.get_by_role('navigation',name='Стан записів')
        nav.get_by_role('button',name='Архів',exact=True).click()
        expect(view.get_by_label('Пошук',exact=True)).to_have_value(str(number))
        expect(view.get_by_label('Статус')).to_have_value('pending');expect(view.get_by_label('Сортування')).to_have_value('oldest')
        nav.get_by_role('button',name='Поточні записи',exact=True).click()
        expect(row()).to_contain_text('Петро Коваль')
        row().get_by_text(f'{number:04d}',exact=True).click()
        expect(view.get_by_role('region',name='Картка доступу').get_by_label('Дата купівлі')).to_have_value(purchase)
        view.get_by_role('button',name='← До списку',exact=True).click()
        expect(view.get_by_label('Статус')).to_have_value('pending')
        expect(view.get_by_label('Пошук',exact=True)).to_have_value(str(number))
        view.get_by_label('Пошук',exact=True).fill('');view.get_by_role('button',name='Знайти',exact=True).click()
        view.get_by_label('Статус').select_option('all');view.get_by_label('Сортування').select_option('newest')
        header=view.get_by_role('checkbox',name='Вибрати всі записи сторінки')
        header.check();assert view.get_by_role('checkbox').count()>1
        header.uncheck()
        owner=page();registration(owner,LOCAL,api_origin,f'access-management-{suffix}@test.invalid',read_code)
        owner.get_by_label('8-значний код').fill(batch[0]['code']);owner.get_by_role('button',name='Активувати',exact=True).click()
        expect(owner.get_by_text('Активний',exact=True)).to_be_visible()
        operator.reload()
        row().get_by_role('checkbox',name=f'Вибрати запис {number:04d}').check()
        operations=view.get_by_role('region',name='Дії з доступами',exact=True)
        operations.get_by_role('button',name='Відкликати доступ',exact=True).click()
        preview=operations.get_by_role('region',name='Попередній перегляд доступів')
        execute=preview.get_by_role('button',name='Виконати: Відкликати доступ')
        expect(execute).to_be_disabled();confirm(operator,preview)
        expect(execute).to_be_disabled()
        preview.get_by_label('Перевірочна фраза доступів').fill('ПІДТВЕРДЖУЮ ВІДКЛИКАННЯ')
        execute.click();expect(operations.get_by_role('status')).to_contain_text('Оброблено записів: 1')
        assert not state(owner.context,api_origin)['account']['school_access']
        row().get_by_role('checkbox',name=f'Вибрати запис {number:04d}').check()
        operations.get_by_role('button',name='Архівувати',exact=True).click()
        preview.get_by_role('button',name='Виконати: Архівувати').click()
        expect(operations.get_by_role('status')).to_contain_text('Оброблено записів: 1')
        expect(row()).to_have_count(0)
        view.get_by_role('navigation',name='Стан записів').get_by_role('button',name='Архів',exact=True).click()
        expect(row()).to_be_visible()
        view.get_by_role('navigation',name='Стан записів').get_by_role('button',name='Поточні записи',exact=True).click()
        # Delete only free records, using the exact record range.
        lo,hi=batch[1]['number'],batch[2]['number']
        operations.get_by_label('Номери записів або діапазони').fill(f'{lo:04d}-{hi:04d}')
        operations.get_by_role('button',name='Видалити',exact=True).click()
        expect(preview.get_by_role('heading',name='Видалити · 2 записів',exact=True)).to_be_visible()
        confirm(operator,preview)
        preview.get_by_label('Перевірочна фраза доступів').fill('ПІДТВЕРДЖУЮ ВИДАЛЕННЯ')
        preview.get_by_role('button',name='Виконати: Видалити').click()
        expect(operations.get_by_role('status')).to_contain_text('Оброблено записів: 2')
        for n in [lo,hi]:assert call(operator,f'/admin/students/{n}').status==404
        assert call(owner,'/admin/access-actions/preview',{'action':'delete','numbers':str(number)},'POST').status==403
        capture(operator,'access-management-desktop')
        for width in [320,390,768,1440]:
            operator.set_viewport_size({'width':width,'height':1000})
            assert operator.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            if width==390:capture(operator,'access-management-mobile')
        tabs.get_by_role('button',name='Пристрої',exact=True).click()
        expect(view.get_by_role('region',name='Масові дії з пристроями')).to_be_visible()
        assert not errors,errors
        report.update(inline_name=True,escape=True,date_preserved=True,archive_filters_preserved=True,
            return_to_list=True,page_selection=True,bulk_revoke=True,bulk_archive=True,range_delete=True,
            confirmation_phrase=True,device_actions_only_in_devices=True,learner_api_blocked=True,
            chrome=browser.version,page_errors=errors)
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
                    time.sleep(.05)
                assert server.started
                report=run(api_origin,mailbox.__getitem__)
                (OUT/'access-management-browser.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                print(json.dumps(report,ensure_ascii=False))
            finally:
                server.should_exit=True
                thread.join(timeout=10)


if __name__=='__main__':main()
