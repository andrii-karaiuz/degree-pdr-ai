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
from urllib.parse import urlsplit,parse_qs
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
        expect(view.get_by_role('button',name='Масові дії',exact=True)).to_have_attribute('aria-expanded','false')
        expect(view.get_by_label('Номери записів або діапазони')).to_have_count(0)
        expect(view.get_by_label('Записів на сторінці')).to_have_value('10')
        def inventory_change(action,**wanted):
            def match(response):
                url=urlsplit(response.url);params=parse_qs(url.query,keep_blank_values=True)
                return url.path=='/api/account/admin/accesses' and all(params.get(k,[''])[0]==str(v) for k,v in wanted.items())
            with operator.expect_response(match) as result:action()
            assert result.value.ok,result.value.status
            return result.value.json()
        search=view.get_by_label('Пошук',exact=True)
        for query in ['000','0001-0005','0002, 0005, 0007-0010']:
            data=inventory_change(lambda:search.fill(query),q=query)
            if query=='000':assert all('000' in f"{r['number']:04d}" for r in data['items'])
            elif query=='0001-0005':assert all(1<=r['number']<=5 for r in data['items'])
            else:assert all(r['number'] in [2,5,7,8,9,10] for r in data['items'])
        inventory_change(lambda:search.fill(''),q='')
        for size in [25,50,100,10]:
            data=inventory_change(lambda:view.get_by_label('Записів на сторінці').select_option(str(size)),page_size=size)
            assert len(data['items'])==min(size,data['total'])
            assert data['pages']==max(1,(data['total']+size-1)//size)
        data=inventory_change(lambda:view.get_by_role('button',name='Далі →',exact=True).click(),offset=10)
        assert data['page']==2
        number=data['items'][0]['number']
        view.get_by_text(f'{number:04d}',exact=True).click()
        expect(view.get_by_role('region',name='Картка доступу')).to_be_visible()
        view.get_by_role('button',name='← До списку',exact=True).click()
        expect(view.get_by_text(f"Сторінка 2 із {data['pages']}",exact=True)).to_be_visible()
        form=view.get_by_role('region',name='Створення кодів')
        form.get_by_label('Кількість кодів').fill('5')
        with operator.expect_response(lambda r:r.url.endswith('/api/account/admin/codes') and r.request.method=='POST') as created:
            form.get_by_role('button',name='Створити коди',exact=True).click()
        assert created.value.ok;batch=created.value.json()['items'];survivor=batch[-1];number=survivor['number']
        toggle=view.get_by_role('button',name='Масові дії',exact=True);toggle.click()
        operations=view.get_by_role('region',name='Дії з доступами',exact=True)
        selector=operations.get_by_label('Номери записів або діапазони')
        delete_range=f"{batch[0]['number']:04d}-{batch[3]['number']:04d}"
        data=inventory_change(lambda:selector.fill(delete_range),numbers=delete_range)
        assert data['total']==4
        operations.get_by_role('button',name='Видалити',exact=True).click()
        preview=operations.get_by_role('region',name='Попередній перегляд доступів')
        confirm(operator,preview)
        preview.get_by_label('Перевірочна фраза доступів').fill('ПІДТВЕРДЖУЮ ВИДАЛЕННЯ')
        preview.get_by_role('button',name='Виконати: Видалити',exact=True).click()
        expect(operations.get_by_role('status')).to_contain_text('Оброблено записів: 4')
        # Missing numbers are ignored by the same live filter used for bulk previews.
        complete=f"{batch[0]['number']:04d}-{number:04d}"
        data=inventory_change(lambda:selector.fill(complete),numbers=complete)
        assert data['total']==1 and data['items'][0]['number']==number
        nav=view.get_by_role('navigation',name='Стан записів')
        data=inventory_change(lambda:nav.get_by_role('button',name='Архів',exact=True).click(),numbers=complete,archived='true')
        assert data['total']==0
        expect(selector).to_have_value(complete)
        data=inventory_change(lambda:nav.get_by_role('button',name='Поточні записи',exact=True).click(),numbers=complete,archived='false')
        assert data['total']==1
        def row():return view.get_by_role('row').filter(has=operator.get_by_text(f'{number:04d}',exact=True))
        operations.get_by_role('button',name='Відкликати доступ',exact=True).click()
        expect(preview).to_contain_text('Немає активованого чинного навчального доступу')
        expect(preview.get_by_role('button',name='Виконати: Відкликати доступ')).to_be_disabled()
        preview.get_by_role('button',name='Скасувати',exact=True).click()
        row().get_by_role('button',name=f'Додати покупця до запису {number}').click()
        buyer='Петро Коваль '+suffix
        row().get_by_role('textbox').fill(buyer)
        row().get_by_role('button',name='Зберегти',exact=True).click();expect(row()).to_contain_text(buyer)
        inventory_change(lambda:selector.fill(''),numbers='')
        data=inventory_change(lambda:search.fill(buyer),q=buyer)
        assert data['total']==1
        owner=page();registration(owner,LOCAL,api_origin,f'table-{suffix}@test.invalid',read_code)
        owner.get_by_label('8-значний код').fill(survivor['code']);owner.get_by_role('button',name='Активувати',exact=True).click()
        expect(owner.get_by_text('Активний',exact=True)).to_be_visible()
        identity=state(owner.context,api_origin)['account']['id']
        with connect(write=True) as conn:
            assert conn.info.dbname==DATABASE
            conn.execute("UPDATE account_audit SET created_at='2020-02-03T04:05:06Z' WHERE action='sign_in' AND target_id=%s",(identity,))
            conn.execute("UPDATE school_activation_code SET issued_at='2021-02-03T04:05:06Z' WHERE student_number=%s",(number,))
            conn.execute("UPDATE account_device SET last_seen_at='2030-01-01T00:00:00Z' WHERE account_id=%s",(identity,))
        operator.reload()
        inventory_change(lambda:operator.get_by_label('Пошук',exact=True).fill(buyer),q=buyer)
        activated=state(owner.context,api_origin)['account']['school_access']
        assert activated
        expect(row().get_by_role('cell').last).not_to_have_text('—')
        expect(row().get_by_role('cell').nth(-2)).to_contain_text('03.02.21')
        headings=view.get_by_role('columnheader').all_text_contents()
        assert headings==['Вибір','№ запису','Код','Покупець','Користувач','Статус','Створено','Активовано']
        capture(operator,'access-table-desktop')
        for width in [320,390,768,1440]:
            operator.set_viewport_size({'width':width,'height':1000})
            assert operator.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            if width==390:capture(operator,'access-table-mobile')
        assert call(owner,'/admin/accesses').status==403
        assert not errors,errors
        report.update(partial_000=True,exact_ranges=True,missing_records_ignored=True,mixed_selection=True,
            live_numeric_filter=True,archive_scope=True,server_pagination=[10,25,50,100],page_restored=True,
            activation_date_displayed=True,created_from_code=True,blocked_reasons=True,
            bulk_preview_delete=True,collapsed_by_default=True,learner_api_blocked=True,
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
                (OUT/'access-table-browser.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                print(json.dumps(report,ensure_ascii=False))
            finally:
                server.should_exit=True
                thread.join(timeout=10)


if __name__=='__main__':main()
