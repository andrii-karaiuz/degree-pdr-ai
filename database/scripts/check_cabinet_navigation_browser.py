"""Real Chrome navigation checks against isolated PostgreSQL and the production frontend."""
import json,socket,time
from contextlib import ExitStack
from threading import Thread
from unittest.mock import patch
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect
from check_accounts_browser import prepare,CHROME,OUT,state,PASSWORD
from author_notes_isolated import connect,DATABASE

def run(origin,mailbox):
    with sync_playwright() as p, ExitStack() as cleanup:
        browser=cleanup.enter_context(p.chromium.launch(executable_path=CHROME,headless=True))
        context=browser.new_context(viewport={'width':1440,'height':1000})
        # Temporarily exclude the old synthetic ranking fixtures in this isolated database.
        with connect(write=True) as conn:
            assert conn.info.dbname==DATABASE
            excluded=conn.execute('UPDATE learner_account SET is_test=true WHERE NOT is_test RETURNING id').fetchall()
        def restore():
            with connect(write=True) as conn:
                for row in excluded:conn.execute('UPDATE learner_account SET is_test=false WHERE id=%s',(row['id'],))
        cleanup.callback(restore)
        csrf={'X-CSRF-Token':state(context,origin)['csrf_token']}
        email='navigation-'+uuid4().hex+'@test.invalid'
        terms=context.request.get(origin+'/api/account/methods').json()['registration_terms']['version']
        challenge=context.request.post(origin+'/api/account/challenge',headers=csrf,data={'purpose':'register','channel':'email','destination':email,'terms_version':terms}).json()
        response=context.request.post(origin+'/api/account/challenge/verify',headers=csrf,data={'id':challenge['id'],'code':mailbox[email],'password':PASSWORD,'first_name':'Марія','last_name':'Коваль','terms_version':terms})
        assert response.ok,response.text()
        context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(origin+'/#parameters')
        home=page.get_by_role('heading',name='Кабінет',exact=True)
        expect(home).to_be_visible()
        expect(page.locator('.cabinet-menu-card')).to_have_count(6)
        expect(page.locator('details:visible')).to_have_count(0)
        expect(page.locator('main form:visible')).to_have_count(0)
        expect(page.locator('main table:visible')).to_have_count(0)
        for key,title in [('pro','Доступ PRO'),('progress','Мій прогрес'),('leaderboard','Топ користувачів'),('categories','Категорії'),('profile','Особисті дані'),('settings','Налаштування')]:
            page.get_by_role('button',name=title,exact=True).click()
            assert page.url.endswith('/'+key),page.url
            expect(home).not_to_be_visible()
            expect(page.get_by_role('button',name='Назад',exact=True)).to_be_visible()
            if key=='leaderboard':
                result=context.request.get(origin+'/api/account/leaderboard');assert result.ok,result.text()
                assert result.json()=={'items':[]},result.text()
                expect(page.locator('.user-leaderboard')).to_be_visible()
                expect(page.locator('.user-leaderboard [role=alert]')).to_have_count(0)
                page.wait_for_function("!document.querySelector('.user-leaderboard .loading')")
                assert page.locator('.user-leaderboard table,.leaderboard-empty').count()==1
                expect(page.locator('.leaderboard-empty')).to_be_visible()
            page.reload();expect(page.get_by_role('button',name='Назад',exact=True)).to_be_visible()
            page.get_by_role('button',name='Назад',exact=True).click();expect(home).to_be_visible()
        # Unsaved profile draft survives the Back transition and browser Forward.
        page.get_by_role('button',name='Особисті дані',exact=True).click()
        page.get_by_label('Ім’я',exact=True).fill('Олена')
        page.get_by_role('button',name='Назад',exact=True).click()
        page.go_back();expect(page.get_by_label('Ім’я',exact=True)).to_have_value('Олена')
        page.go_forward();expect(home).to_be_visible()
        page.get_by_role('button',name='Категорії',exact=True).click()
        page.get_by_role('checkbox',name='Категорія B',exact=True).check()
        page.get_by_role('checkbox',name='Категорія A1',exact=True).check()
        expect(page.locator('.category-group')).to_have_count(5)
        assert '1762' not in page.locator('.category-groups').inner_text()
        page.get_by_role('button',name='Зберегти вибір',exact=True).click();expect(home).to_be_visible()
        prefs=context.request.get(origin+'/api/me/preferences').json();assert set(prefs['categories'])=={'B','A1'}
        for width,label in [(1440,'desktop'),(390,'phone')]:
            page.set_viewport_size({'width':width,'height':1000 if width==1440 else 844})
            for key,title in [('home','Кабінет'),('profile','Особисті дані'),('settings','Налаштування')]:
                if key!='home':page.get_by_role('button',name=title,exact=True).click()
                expect(page.locator('details:visible')).to_have_count(0)
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                page.evaluate('window.scrollTo(0,0)')
                page.screenshot(path=str(OUT/f'navigation-{key}-{label}.png'),full_page=True)
                if key!='home':page.get_by_role('button',name='Назад',exact=True).click()
        for width in (320,768):
            page.set_viewport_size({'width':width,'height':900})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        page.set_viewport_size({'width':390,'height':650})
        page.evaluate('window.scrollTo(0,120)');saved_y=page.evaluate('scrollY')
        assert saved_y>0
        page.evaluate("[...document.querySelectorAll('.cabinet-menu-card')].find(el=>el.textContent.includes('Особисті дані')).click()")
        expect(page.get_by_label('Ім’я',exact=True)).to_be_visible()
        page.get_by_role('button',name='Назад',exact=True).click()
        page.wait_for_function('(expected)=>Math.abs(scrollY-expected)<2',arg=saved_y)
        assert not errors,errors
        return {'passed':True,'chrome':browser.version,'screens':6,'direct_urls_reload_history':True,'draft_preserved':True,'scroll_restored':True,'categories_saved':True,'leaderboard_real_api':True,'empty_leaderboard':True,'screenshots':6,'widths':[320,390,768,1440],'errors':errors}

def main():
    OUT.mkdir(parents=True,exist_ok=True);mailbox={}
    def deliver(_,channel,address,code):mailbox[address]=code
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));origin=f'http://127.0.0.1:{listener.getsockname()[1]}'
        server=prepare(origin,origin)
        with patch('backend.app.account_providers.deliver',side_effect=deliver):
            thread=Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True);thread.start()
            try:
                for _ in range(150):
                    if server.started:break
                    time.sleep(.05)
                result=run(origin,mailbox)
                (OUT/'navigation-browser.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result))
            finally:server.should_exit=True;thread.join(timeout=10)
if __name__=='__main__':main()
