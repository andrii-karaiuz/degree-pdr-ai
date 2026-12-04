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
        form=view.get_by_role('region',name='Створення кодів')
        form.get_by_label('Кількість кодів').fill('12')
        with operator.expect_response(lambda r:r.url.endswith('/api/account/admin/codes') and r.request.method=='POST') as created:
            form.get_by_role('button',name='Створити коди',exact=True).click()
        assert created.value.ok;batch=created.value.json()['items'];number=batch[-1]['number']
        query=f"{batch[0]['number']:04d}-{batch[-1]['number']:04d}"
        search=view.get_by_label('Пошук',exact=True)
        search.fill(query)
        expect(view.get_by_text('Показано 1–10 із 12',exact=True)).to_be_visible()
        def row():return view.get_by_role('row').filter(has=operator.get_by_text(f'{number:04d}',exact=True))
        row().get_by_role('button',name=f'Додати покупця до запису {number}').click()
        entry=row().get_by_role('textbox');save=row().get_by_role('button',name='Зберегти',exact=True)
        expect(save).to_be_disabled();entry.fill('   ');expect(save).to_be_disabled()
        entry.fill('Не зберігати');entry.press('Escape');expect(row().get_by_role('textbox')).to_have_count(0)
        row().get_by_role('button',name=f'Додати покупця до запису {number}').click()
        entry.fill('Петро Коваль')
        def check_editor():
            input_box=entry.bounding_box();save_box=save.bounding_box();cancel=row().get_by_role('button',name='Скасувати введення імені').bounding_box()
            assert all(box is not None for box in (input_box,save_box,cancel))
            assert abs(input_box['y']-save_box['y'])<2 and abs(cancel['y']-input_box['y'])<2
            assert input_box['x']+input_box['width']<=save_box['x']+1
            assert cancel['x']+cancel['width']<=operator.viewport_size['width']
            assert operator.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        entry.scroll_into_view_if_needed();check_editor();capture(operator,'compact-buyer-desktop')
        for width in (320,390,768,1440):
            operator.set_viewport_size({'width':width,'height':1000});entry.scroll_into_view_if_needed();check_editor()
            if width==390:capture(operator,'compact-buyer-mobile')
        entry.press('Enter')
        expect(row()).to_contain_text('Петро Коваль');expect(row().get_by_role('textbox')).to_have_count(0)
        # Pagination controls remain aligned as page text changes.
        footer=view.get_by_label('Сторінки доступів');controls=footer.locator('.admin-pagination-controls')
        footer.scroll_into_view_if_needed()
        expect(footer.get_by_text('Сторінка 1 із 2',exact=True)).to_be_visible()
        before=controls.bounding_box();label_before=controls.locator('.admin-page-position').bounding_box()
        footer.get_by_role('button',name='Далі',exact=True).click()
        expect(footer.get_by_text('Сторінка 2 із 2',exact=True)).to_be_visible()
        after=controls.bounding_box();label_after=controls.locator('.admin-page-position').bounding_box()
        assert abs(before['x']-after['x'])<1 and abs(before['width']-after['width'])<1
        assert abs(label_before['x']-label_after['x'])<1 and abs(label_before['width']-label_after['width'])<1
        card_box=footer.locator('..').bounding_box()
        assert abs(after['x']+after['width']-(card_box['x']+card_box['width']-21))<3
        capture(operator,'compact-pagination-desktop')
        for width in (320,390,768,1440):
            operator.set_viewport_size({'width':width,'height':1000});footer.scroll_into_view_if_needed()
            for button in footer.get_by_role('button').all():
                box=button.bounding_box();assert box['x']>=0 and box['x']+box['width']<=width
            assert operator.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            if width==390:capture(operator,'compact-pagination-mobile')
        footer.get_by_role('button',name='Назад',exact=True).click()
        expect(footer.get_by_text('Сторінка 1 із 2',exact=True)).to_be_visible()
        expect(search).to_have_value(query)
        assert not errors,errors
        report.update(inline_enter_save=True,escape_cancel=True,blank_disabled=True,editor_buttons_same_row=True,
            pagination_right_aligned=True,pagination_stable_width=True,pagination_mobile=True,
            filters_preserved=True,chrome=browser.version,page_errors=errors)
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
                (OUT/'access-compact-browser.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                print(json.dumps(report,ensure_ascii=False))
            finally:
                server.should_exit=True
                thread.join(timeout=10)


if __name__=='__main__':main()
