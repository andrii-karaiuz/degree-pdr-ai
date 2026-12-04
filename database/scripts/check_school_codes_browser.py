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
        form.get_by_label('Ім’я покупця').fill('Олена Коваль')
        def issue(count=1,manual=''):
            form.get_by_label('Кількість',exact=True).fill(str(count))
            form.get_by_label('Власний код',exact=True).fill(manual)
            with operator.expect_response(lambda r:r.url.endswith('/api/account/admin/codes') and r.request.method=='POST') as response:
                form.get_by_role('button',name='Створити код' if count==1 else 'Створити партію',exact=True).click()
            assert response.value.ok,response.value.status
            assert response.value.headers['cache-control']=='no-store'
            return response.value.json()['items'],operator.get_by_role('dialog')
        single,dialog=issue()
        first=single[0]
        expect(dialog).to_contain_text('Учень '+f"{first['number']:04d}")
        expect(dialog).to_contain_text('Олена Коваль')
        expect(dialog.get_by_text(first['code'],exact=True)).to_be_visible()
        assert len(first['code'])==8 and first['code'].isdigit()
        dialog.get_by_role('button',name='Копіювати код',exact=True).click()
        expect(dialog.get_by_role('status')).to_contain_text('Код скопійовано')
        assert operator.evaluate('navigator.clipboard.readText()')==first['code']
        capture(operator,'single-desktop')
        for width in (320,390,768,1440):
            operator.set_viewport_size({'width':width,'height':1000})
            assert dialog.evaluate('(e)=>e.scrollWidth<=e.clientWidth+1')
            assert operator.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            if width==390:capture(operator,'single-mobile')
        dialog.get_by_role('button',name='Готово',exact=True).click()
        expect(operator.get_by_text(first['code'],exact=True)).to_have_count(0)
        operator.reload()
        expect(operator.get_by_text(first['code'],exact=True)).to_have_count(0)
        tabs.get_by_role('button',name='Коди доступу',exact=True).click()
        if form.get_by_label('Поточний пароль',exact=True).count():confirm(operator,form)
        form.get_by_label('Ім’я покупця').fill('Олена Коваль')

        # An explicit leading-zero code is retained; a duplicate must leave no student behind.
        manual='0'+str(uuid4().int%10000000).zfill(7)
        manual_items,dialog=issue(manual=manual)
        assert manual_items[0]['code']==manual
        dialog.get_by_role('button',name='Готово',exact=True).click()
        form.get_by_label('Власний код',exact=True).fill(manual)
        with operator.expect_response(lambda r:r.url.endswith('/api/account/admin/codes') and r.request.method=='POST') as duplicate:
            form.get_by_role('button',name='Створити код',exact=True).click()
        assert duplicate.value.status==409
        expect(form.get_by_role('alert')).to_contain_text('Код уже існує')
        form.get_by_label('Власний код',exact=True).fill('')

        batch,dialog=issue(3)
        assert len({item['code'] for item in batch})==3
        expect(dialog.get_by_role('row')).to_have_count(4)
        dialog.get_by_role('button',name='Копіювати код учня '+f"{batch[1]['number']:04d}").click()
        assert operator.evaluate('navigator.clipboard.readText()')==batch[1]['code']
        dialog.get_by_role('button',name='Копіювати всі коди',exact=True).click()
        expect(dialog.get_by_role('status')).to_contain_text('Коди скопійовано')
        assert operator.evaluate('navigator.clipboard.readText()').replace('\r\n','\n')=='\n'.join(item['code'] for item in batch)
        with operator.expect_download() as download:
            dialog.get_by_role('button',name='Завантажити CSV',exact=True).click()
        file=Path(downloads)/'codes.csv'
        download.value.save_as(file)
        rows=list(csv.reader(io.StringIO(file.read_text(encoding='utf-8-sig'))))
        assert rows[0]==['Номер учня','Код доступу','Покупець']
        assert rows[1:]==[[f"{item['number']:04d}",item['code'],'Олена Коваль'] for item in batch]
        capture(operator,'batch-desktop')
        operator.set_viewport_size({'width':320,'height':900})
        assert dialog.evaluate('(e)=>e.scrollWidth<=e.clientWidth+1')
        capture(operator,'batch-mobile')
        dialog.get_by_role('button',name='Готово',exact=True).click()

        # Replace a lost code on the SAME unactivated student card.
        tabs.get_by_role('button',name='Учні',exact=True).click()
        view.get_by_label('Пошук',exact=True).fill(str(first['number']))
        view.get_by_role('button',name='Знайти',exact=True).click()
        view.get_by_role('button',name='Відкрити учня '+f"{first['number']:04d}",exact=True).click()
        card=view.get_by_role('region',name='Картка учня',exact=True)
        card.get_by_role('button',name='Замінити втрачений код',exact=True).click()
        replacement=card.get_by_role('region',name='Заміна втраченого коду',exact=True)
        if replacement.get_by_label('Поточний пароль',exact=True).count():confirm(operator,replacement)
        with operator.expect_response(lambda r:r.url.endswith('/replace-code')) as replaced:
            replacement.get_by_role('button',name='Анулювати та видати новий код',exact=True).click()
        assert replaced.value.ok,replaced.value.status
        new_code=replaced.value.json()['items'][0]
        assert new_code['number']==first['number'] and new_code['code']!=first['code']
        operator.get_by_role('dialog').get_by_role('button',name='Готово',exact=True).click()
        owner=page()
        learner_email=f'codes-learner-{suffix}@test.invalid'
        registration(owner,LOCAL,api_origin,learner_email,read_code)
        owner.get_by_role('button',name="Зв'язатися з нами",exact=True).click()
        contacts=owner.locator('.school-purchase-links')
        expect(contacts.locator('img')).to_have_count(3)
        assert contacts.locator('img').evaluate_all('(imgs)=>imgs.every(i=>i.complete&&i.naturalWidth>0)')
        capture(owner,'contact-icons-desktop')
        owner.set_viewport_size({'width':390,'height':900})
        owner.locator('.school-purchase-panel').scroll_into_view_if_needed()
        capture(owner,'contact-icons-mobile')
        assert call(owner,'/activate',{'code':first['code']},'POST').status==422
        owner.get_by_label('8-значний код',exact=True).fill(new_code['code'])
        with owner.expect_response(lambda r:r.url.endswith('/api/account/activate')) as activated:
            owner.get_by_role('button',name='Активувати',exact=True).click()
        assert activated.value.ok,activated.value.status
        expect(owner.get_by_text('Активний',exact=True)).to_be_visible()
        record=call(operator,f"/admin/students/{first['number']}").json()
        assert record['email']==learner_email and record['activated_at']
        other=page()
        registration(other,LOCAL,api_origin,f'codes-other-{suffix}@test.invalid',read_code)
        assert call(other,'/activate',{'code':new_code['code']},'POST').status==422
        listing=call(operator,'/admin/codes').json()
        assert all('code' not in row and 'digest' not in row for row in listing['items'])
        assert call(owner,'/admin/codes').status==403
        report.update(single=True,batch=True,clipboard=True,csv=True,manual_code=True,duplicate_blocked=True,
            same_student_replacement=True,old_code_annulled=True,activation_email_link=True,reuse_blocked=True,
            secret_hidden_after_close_and_reload=True,contact_icons_loaded=True,chrome=browser.version,page_errors=errors)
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
                    time.sleep(.05)
                assert server.started
                report=run(api_origin,mailbox.__getitem__)
                (OUT/'codes-browser.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                print(json.dumps(report,ensure_ascii=False))
            finally:
                server.should_exit=True
                thread.join(timeout=10)


if __name__=='__main__':main()
