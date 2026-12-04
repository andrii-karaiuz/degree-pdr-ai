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
        expect(tabs.get_by_role('button')).to_have_count(3)
        tabs.get_by_role('button',name='Доступи',exact=True).click()
        form=view.get_by_role('region',name='Створення кодів')
        expect(form.get_by_label('Ім’я покупця')).to_have_count(0)
        expect(form.get_by_label('Поточний пароль')).to_have_count(0)
        form.get_by_label('Кількість кодів').fill('10')
        with operator.expect_response(lambda r:r.url.endswith('/api/account/admin/codes') and r.request.method=='POST') as created:
            form.get_by_role('button',name='Створити коди',exact=True).click()
        assert created.value.ok
        batch=created.value.json()['items'];number=batch[0]['number']
        expect(form.get_by_role('status')).to_have_text('Створено 10 кодів')
        expect(operator.get_by_role('dialog')).to_have_count(0)
        def row():
            return view.get_by_role('row').filter(has=operator.get_by_text(f'{number:04d}',exact=True))
        expect(row()).to_contain_text(batch[0]['code'])
        row().get_by_role('button',name=f'Копіювати код {number:04d}',exact=True).click()
        expect(view.get_by_role('status').filter(has_text='Код скопійовано')).to_be_visible()
        assert operator.evaluate('navigator.clipboard.readText()')==batch[0]['code']
        operator.reload()
        expect(row()).to_contain_text(batch[0]['code'])
        expect(view.get_by_label('Поточний пароль')).to_have_count(0)
        row().get_by_text(batch[0]['code'],exact=True).click()
        card=view.get_by_role('region',name='Картка доступу')
        expect(card.get_by_label('Дата купівлі')).to_have_value('')
        card.get_by_label('Ім’я та прізвище').fill('Петро Коваль')
        assert card.get_by_label('Дата купівлі').input_value()
        card.get_by_role('button',name='Зберегти',exact=True).click()
        expect(card.get_by_role('status')).to_contain_text('збережено')
        view.get_by_role('button',name='← До списку',exact=True).click()
        expect(row()).to_contain_text('Очікує активації')
        for sorting in ['oldest','newest']:
            view.get_by_label('Пошук',exact=True).fill(str(number))
            view.get_by_role('button',name='Знайти',exact=True).click()
            view.get_by_label('Сортування').select_option(sorting)
            expect(row()).to_be_visible()
        capture(operator,'unified-accesses-desktop')
        for width in [320,390,768,1440]:
            operator.set_viewport_size({'width':width,'height':900})
            assert operator.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            if width==390:capture(operator,'unified-accesses-mobile')
        owner=page();learner_email=f'unified-{suffix}@test.invalid'
        registration(owner,LOCAL,api_origin,learner_email,read_code)
        owner.get_by_label('8-значний код').fill(batch[0]['code'])
        owner.get_by_role('button',name='Активувати',exact=True).click()
        expect(owner.get_by_text('Активний',exact=True)).to_be_visible()
        assert call(owner,'/admin/accesses').status==403
        operator.reload()
        expect(row()).to_contain_text(learner_email)
        expect(row()).to_contain_text('1/3')
        row().get_by_text(batch[0]['code'],exact=True).click()
        expect(view.get_by_role('heading',name='Довірені пристрої · 1/3')).to_be_visible()
        assert not errors,errors
        report.update(unified=True,codes_created=10,no_modal=True,no_password_prompt=True,copy=True,
            buyer_date_on_assignment=True,activation=True,devices=True,learner_api_blocked=True,
            sorts=True,chrome=browser.version,page_errors=errors)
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
                (OUT/'unified-accesses-browser.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                print(json.dumps(report,ensure_ascii=False))
            finally:
                server.should_exit=True
                thread.join(timeout=10)


if __name__=='__main__':main()
