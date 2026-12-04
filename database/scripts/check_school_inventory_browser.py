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
        tabs.get_by_role('button',name='Коди доступу',exact=True).click()
        form=view.get_by_role('region',name='Створення кодів',exact=True)
        confirm(operator,form)
        form.get_by_label('Ім’я покупця').fill('')
        def issue(count=1,manual=''):
            form.get_by_label('Кількість',exact=True).fill(str(count))
            form.get_by_label('Власний код',exact=True).fill(manual)
            with operator.expect_response(lambda r:r.url.endswith('/api/account/admin/codes') and r.request.method=='POST') as response:
                form.get_by_role('button',name='Створити код' if count==1 else 'Створити партію',exact=True).click()
            assert response.value.ok,response.value.status
            assert response.value.headers['cache-control']=='no-store'
            return response.value.json()['items'],operator.get_by_role('dialog')
        batch,dialog=issue(10)
        assert len({item['code'] for item in batch})==10
        dialog.get_by_role('button',name='Готово',exact=True).click()
        operator.reload()
        tabs.get_by_role('button',name='Коди доступу',exact=True).click()
        view.get_by_label('Сортування').select_option('number')
        view.get_by_label('Статус').select_option('free')
        # Buyer name is intentionally absent when these codes are generated.
        number=batch[0]['number']
        view.get_by_label('Пошук',exact=True).fill(str(number))
        view.get_by_role('button',name='Знайти',exact=True).click()
        def code_row():
            return view.get_by_role('row').filter(has=operator.get_by_text(f'{number:04d}',exact=True))
        expect(code_row()).to_contain_text('Вільний')
        with connect(write=True) as conn:
            conn.execute("UPDATE school_activation_code SET issued_at=issued_at-interval '7 days' WHERE student_number=ANY(%s)",([i['number'] for i in batch],))
        code_row().get_by_role('button',name='Показати',exact=True).click()
        disclosure=view.get_by_role('region',name='Розкриття коду')
        confirm(operator,disclosure)
        dialog=operator.get_by_role('dialog')
        expect(dialog.get_by_text(batch[0]['code'],exact=True)).to_be_visible()
        dialog.get_by_role('button',name='Копіювати код',exact=True).click()
        expect(dialog.get_by_role('status')).to_contain_text('скопійовано')
        assert operator.evaluate('navigator.clipboard.readText()')==batch[0]['code']
        capture(operator,'inventory-reveal-desktop')
        dialog.get_by_role('button',name='Готово',exact=True).click()
        code_row().get_by_text(f'{number:04d}',exact=True).click()
        card=view.get_by_role('region',name='Картка учня')
        card.get_by_label('Ім’я та прізвище').fill('Петро Коваль')
        card.get_by_label('Дата купівлі').fill('2026-11-01')
        card.get_by_role('button',name='Зберегти',exact=True).click()
        expect(card.get_by_role('status')).to_contain_text('збережено')
        view.get_by_role('button',name='← До списку',exact=True).click()
        view.get_by_label('Статус').select_option('pending')
        expect(code_row()).to_contain_text('Петро Коваль')
        expect(code_row()).to_contain_text('Очікує активації')
        for sorting in ['newest','oldest','number']:
            view.get_by_label('Сортування').select_option(sorting)
            expect(code_row()).to_be_visible()
        capture(operator,'inventory-table-desktop')
        operator.set_viewport_size({'width':390,'height':900})
        capture(operator,'inventory-table-mobile')
        owner=page()
        learner_email=f'inventory-{suffix}@test.invalid'
        registration(owner,LOCAL,api_origin,learner_email,read_code)
        owner.get_by_label('8-значний код').fill(batch[0]['code'])
        owner.get_by_role('button',name='Активувати',exact=True).click()
        expect(owner.get_by_text('Активний',exact=True)).to_be_visible()
        other=page()
        registration(other,LOCAL,api_origin,f'inventory-other-{suffix}@test.invalid',read_code)
        assert call(other,'/activate',{'code':batch[0]['code']},'POST').status==422
        listing=call(operator,'/admin/codes?status=active&q='+str(number)).json()['items']
        record=next(r for r in listing if r['number']==number)
        assert record['email']==learner_email
        assert call(other,'/admin/codes/'+record['id']+'/reveal',{},'POST').status==403
        assert all('code' not in r and 'encrypted_code' not in r for r in listing)
        view.get_by_label('Статус').select_option('active')
        code_row().get_by_text(f'{number:04d}',exact=True).click()
        card.get_by_label('Ім’я та прізвище').fill('Петро Петренко')
        card.get_by_label('Дата купівлі').fill('2026-11-02')
        card.get_by_role('button',name='Зберегти',exact=True).click()
        expect(card.get_by_role('status')).to_contain_text('збережено')
        owner.goto(LOCAL+'/#exam')
        # Open the normal exam screen through the application's navigation.
        owner.get_by_role('navigation',name='Головна навігація').get_by_role('button',name='Іспит',exact=True).click()
        expect(owner.get_by_text('Запитання добираються за тематичними блоками. Їхній склад може відрізнятися від білетів офіційного іспиту ГСЦ МВС.',exact=True)).to_be_visible()
        assert not errors,errors
        report.update(batch_without_buyers=10,reveal_after_seven_days=True,copy=True,buyer_assignment=True,
            email_link=True,replay_blocked=True,edit_after_activation=True,filters=True,sorts=True,
            learner_reveal_blocked=True,exam_notice=True,page_errors=errors,chrome=browser.version)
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
                (OUT/'inventory-browser.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                print(json.dumps(report,ensure_ascii=False))
            finally:
                server.should_exit=True
                thread.join(timeout=10)


if __name__=='__main__':main()
