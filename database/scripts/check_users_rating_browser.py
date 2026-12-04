"""Real Chrome with the production build; synthetic accounts only in isolated PostgreSQL."""
import json
import re
import socket
import time
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect,sync_playwright
from check_accounts_browser import CHROME,ROOT,PASSWORD,prepare,state
from check_cabinet_browser import api
from author_notes_isolated import connect,DATABASE
from manage_account_admin import update_role

OUT=ROOT/'database/generated/users-rating-checks'


def signup(context,origin,mail,email,first,last,nickname=''):
    api(context,origin,'/api/session',method='get')
    terms=api(context,origin,'/api/account/methods',method='get')['registration_terms']['version']
    challenge=api(context,origin,'/api/account/challenge',{'channel':'email','purpose':'register','destination':email,
                                                          'terms_version':terms})
    api(context,origin,'/api/account/challenge/verify',{'id':challenge['id'],'code':mail[email],
        'password':PASSWORD,'first_name':first,'last_name':last,'middle_name':'Петрівна','terms_version':terms})
    if nickname:api(context,origin,'/api/account/profile',{'first_name':first,'last_name':last,'middle_name':'Петрівна','nickname':nickname},method='patch')
    api(context,origin,'/api/me/preferences',{'categories':['B']},method='patch')
    return state(context,origin)['account']['id']


def answer(context,origin,run,index,mode='practice'):
    qid=run['questions'][index]['id']
    with connect() as c:
        ordinal=c.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct',(qid,)).fetchone()['ordinal']
    body={'run_id':run['id'],'question_id':qid,'attempt_id':str(uuid4()),'selected_ordinal':ordinal}
    return api(context,origin,'/api/answers?mode='+mode,body)


def practice(context,origin,**fields):
    run=api(context,origin,'/api/runs',{'request_id':str(uuid4()),'size':1,'categories':['B'],'selection_filter':'all',**fields})
    for i in range(len(run['questions'])):answer(context,origin,run,i)
    api(context,origin,'/api/runs/'+run['id']+'/finish')
    return run


def sample119(context,origin,operator,identity):
    topics=context.request.get(origin+'/api/me/topics?categories=B').json()
    selected=sorted([t for t in topics if t['question_count']>=2],key=lambda t:t['question_count'])[:2]
    for topic in selected:practice(context,origin,topic_id=topic['id'],size=topic['question_count'])
    for _ in range(3):
        exam=api(context,origin,'/api/exams',{'request_id':str(uuid4()),'category':'B'})
        for i in range(20):answer(context,origin,exam,i,'exam')
        result=api(context,origin,'/api/exams/'+exam['id']+'/finish')
        assert result['exam']['status']=='passed'
        # Duplicate result reads and finish requests cannot award the instance twice.
        api(context,origin,'/api/exams/'+exam['id']+'/finish')
    detail=operator.request.get(origin+'/api/account/admin/users/'+identity).json()
    assert detail['unique_questions']<100
    practice(context,origin,size=100-detail['unique_questions'],selection_filter='new')
    detail=operator.request.get(origin+'/api/account/admin/users/'+identity).json()
    assert (detail['unique_questions'],detail['perfect_topics'],detail['passed_exams'],detail['points'])==(100,2,3,119),detail
    return detail


def open_admin(page,origin):
    page.goto(origin+'/#parameters')
    page.get_by_role('button',name='Адмінпанель',exact=True).click()
    expect(page.get_by_role('navigation',name='Розділи адмінпанелі')).to_be_visible()
    return page.get_by_role('navigation',name='Розділи адмінпанелі')


def capture(page,name):
    page.locator('h1:visible').first.click()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),page.viewport_size
    page.screenshot(path=str(OUT/(name+'.png')),full_page=True,animations='disabled')


def choose_action(page,label,region_label,reason):
    page.get_by_role('button',name=label,exact=True).click()
    region=page.get_by_role('region',name=region_label,exact=True)
    expect(region).to_be_visible()
    identity=region.get_by_role('region',name='Підтвердження особи',exact=True)
    if identity.is_visible():
        identity.get_by_label('Поточний пароль',exact=True).fill(PASSWORD)
        identity.get_by_role('button',name='Підтвердити особу',exact=True).click()
    region.get_by_label('Причина рішення',exact=True).fill(reason)
    region.get_by_role('button',name='Підтвердити рішення',exact=True).click()
    expect(page.get_by_text('Рішення збережено в журналі.',exact=True)).to_be_visible()


def run(origin,mail):
    OUT.mkdir(parents=True,exist_ok=True)
    errors=[];report={'database':DATABASE,'real_user_writes':0,'widths':[320,390,768,1440]}
    with connect(write=True) as db:
        assert db.info.dbname==DATABASE
        db.execute("""UPDATE learner_account a SET is_test=true WHERE EXISTS(
            SELECT 1 FROM account_identity i WHERE i.account_id=a.id AND i.provider='email' AND i.subject LIKE 'users-%%@test.invalid')""")
    suffix=uuid4().hex[:10];prefix='users-'+suffix
    alias='Водійка '+suffix.translate(str.maketrans('0123456789abcdef','абвгдеєжзиіїйклм'))
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=CHROME,headless=True)
        report['chrome']=browser.version
        def context(**options):
            # Distinct synthetic clients exercise unchanged production rate limits.
            synthetic=uuid4().int
            c=browser.new_context(timezone_id='Europe/Kyiv',
                extra_http_headers={'X-Forwarded-For':'198.18.'+str(synthetic%256)+'.'+str((synthetic//256)%256)},**options)
            c.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
            return c
        operator=context(viewport={'width':1440,'height':1000})
        admin_email=prefix+'-admin@test.invalid'
        admin_id=signup(operator,origin,mail,admin_email,'Назар','Адміненко')
        with connect(write=True) as c:
            assert c.info.dbname==DATABASE
            update_role(c,admin_id,'admin')
        api(operator,origin,'/api/account/login',{'login':admin_email,'password':PASSWORD})
        learner=context(viewport={'width':1440,'height':1000})
        email=prefix+'-pro@test.invalid'
        identity=signup(learner,origin,mail,email,'Олена','Бляхар',alias)
        issued=api(operator,origin,'/api/account/admin/codes',{'full_name':'Покупець ізольованого тесту'})['items'][0]
        api(learner,origin,'/api/account/activate',{'code':issued['code']})
        sample=sample119(learner,origin,operator,identity)
        for kind in ('basic','hidden','test'):
            c=context(viewport={'width':390,'height':844})
            alias={'basic':'Базовий Водій','hidden':'Прихований Водій','test':'Технічний Водій'}[kind]
            uid=signup(c,origin,mail,prefix+'-'+kind+'@test.invalid','Марко','Коваль',alias)
            practice(c,origin)
            if kind=='hidden':api(c,origin,'/api/account/leaderboard-mode',{'leaderboard_mode':'hidden'},method='patch')
            if kind=='test':
                with connect(write=True) as db:db.execute('UPDATE learner_account SET is_test=true WHERE id=%s',(uid,))
            c.close()
        before=learner.request.get(origin+'/api/me/statistics?categories=B').json()
        page=operator.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        nav=open_admin(page,origin)
        for label in ('Користувачі','Доступи','Пристрої','Модерація','Журнал'):
            expect(nav.get_by_role('button',name=label,exact=True)).to_be_visible()
        nav.get_by_role('button',name='Користувачі',exact=True).click()
        page.get_by_role('searchbox',name='Пошук користувачів',exact=True).fill(prefix)
        expect(page.locator('.admin-users-table tbody tr')).to_have_count(5)
        expect(page.locator('.admin-users-table')).to_contain_text('Базовий')
        expect(page.locator('.admin-users-table')).to_contain_text('Адміністратор')
        expect(page.locator('.admin-users-table')).to_contain_text('119')
        capture(page,'users-1440')
        for size in ('25','50','100','10'):
            with page.expect_response(lambda response: '/admin/users?' in response.url and 'page_size='+size in response.url) as result:
                page.get_by_label('Записів на сторінці').select_option(size)
            assert result.value.ok
        page.get_by_role('combobox',name='Доступ',exact=True).select_option('pro')
        page.get_by_role('searchbox',name='Пошук користувачів',exact=True).fill(email)
        expect(page.locator('.admin-users-table tbody tr')).to_have_count(1)
        page.locator('.admin-users-table tbody tr').filter(has_text='Бляхар Олена Петрівна').click()
        card=page.get_by_role('region',name='Картка користувача')
        expect(card.get_by_text('100 балів',exact=True)).to_be_visible()
        expect(card.get_by_text('2 × 5 = 10',exact=True)).to_be_visible()
        expect(card.get_by_text('3 × 3 = 9',exact=True)).to_be_visible()
        expect(card.get_by_text('119 балів',exact=True)).to_be_visible()
        capture(page,'user-card-1440')
        page.get_by_role('button',name='Пристрої та сеанси',exact=True).click()
        expect(page.get_by_role('region',name='Пристрої користувача')).to_be_visible()
        page.get_by_role('button',name='До користувача',exact=True).click()
        expect(card).to_be_visible()
        page.get_by_role('button',name='Запис доступу PRO',exact=True).click()
        expect(page.get_by_role('region',name='Картка доступу')).to_be_visible()
        page.get_by_role('button',name='← До списку',exact=True).click()
        page.get_by_role('button',name='← До списку користувачів',exact=True).click()
        expect(page.get_by_role('searchbox',name='Пошук користувачів',exact=True)).to_have_value(email)
        expect(page.get_by_role('combobox',name='Доступ',exact=True)).to_have_value('pro')
        # Review a deliberately ambiguous label; obvious prohibited labels are tested server-side.
        api(learner,origin,'/api/account/leaderboard-nickname',{'nickname':'f.u.c.kdriver'},method='patch')
        nav.get_by_role('button',name='Модерація',exact=True).click()
        page.get_by_role('searchbox',name='Пошук користувачів',exact=True).fill(email)
        expect(page.locator('.admin-moderation-list li')).to_have_count(1)
        page.get_by_role('button',name='Бляхар Олена Петрівна',exact=True).click()
        review=page.get_by_role('region',name='Модерація публічних імен')
        expect(review.get_by_text('Очікує перевірки',exact=True)).to_be_visible()
        # The name field is separately approved; scope each decision to the nickname row.
        names=page.locator('.admin-public-name').filter(has=page.get_by_role('heading',name='Публічний псевдонім: f.u.c.kdriver'))
        names.get_by_role('button',name='Схвалити',exact=True).click()
        region=page.get_by_role('region',name='Схвалення публічного імені')
        confirm=region.get_by_role('region',name='Підтвердження особи')
        confirm.get_by_label('Поточний пароль',exact=True).fill(PASSWORD)
        confirm.get_by_role('button',name='Підтвердити особу',exact=True).click()
        region.get_by_label('Причина рішення').fill('Ізольована перевірка схвалення')
        region.get_by_role('button',name='Підтвердити рішення').click()
        expect(review.get_by_text('Рішення збережено в журналі.',exact=True)).to_be_visible()
        assert operator.request.get(origin+'/api/account/admin/users/'+identity).json()['position'] is not None
        names.get_by_role('button',name='Тимчасово приховати з рейтингу',exact=True).click()
        region=page.get_by_role('region',name='Тимчасове приховування з рейтингу')
        region.get_by_label('Причина рішення').fill('Ізольована перевірка приховування')
        region.get_by_role('button',name='Підтвердити рішення').click()
        expect(review.get_by_text('Рішення збережено в журналі.',exact=True)).to_be_visible()
        assert operator.request.get(origin+'/api/account/admin/users/'+identity).json()['position'] is None
        names.get_by_role('button',name='Зняти приховування модератора',exact=True).click()
        region=page.get_by_role('region',name='Повернення до рейтингу')
        region.get_by_label('Причина рішення').fill('Ізольована перевірка повернення')
        region.get_by_role('button',name='Підтвердити рішення').click()
        expect(review.get_by_text('Рішення збережено в журналі.',exact=True)).to_be_visible()
        choose_action(page,'Вимагати зміну псевдоніма','Вимога змінити псевдонім','Ізольована вимога змінити псевдонім')
        assert state(learner,origin)['account']['nickname_change_required']
        api(learner,origin,'/api/account/leaderboard-nickname',{'nickname':alias},method='patch')
        page.get_by_role('button',name='← До списку імен та псевдонімів',exact=True).click()
        nav.get_by_role('button',name='Користувачі',exact=True).click()
        page.locator('.admin-users-table tbody tr').filter(has_text='Бляхар Олена Петрівна').click()
        choose_action(page,'Тимчасово заблокувати акаунт','Тимчасове блокування акаунта','Ізольоване блокування')
        blocked=operator.request.get(origin+'/api/account/admin/users/'+identity).json()
        assert blocked['access']=='pro' and blocked['points']==119 and blocked['status']=='blocked'
        choose_action(page,'Розблокувати акаунт','Розблокування акаунта','Ізольоване розблокування')
        api(learner,origin,'/api/account/login',{'login':email,'password':PASSWORD})
        assert learner.request.get(origin+'/api/me/statistics?categories=B').json()==before
        assert state(learner,origin)['account']['id']==identity
        for width in (390,320,768):
            mobile=context(**{**p.devices['Pixel 7'],'viewport':{'width':width,'height':900},'storage_state':operator.storage_state()})
            tab=mobile.new_page();tab.on('pageerror',lambda e:errors.append(str(e)))
            mobile_nav=open_admin(tab,origin);mobile_nav.get_by_role('button',name='Користувачі',exact=True).click()
            tab.get_by_role('searchbox',name='Пошук користувачів',exact=True).fill(prefix)
            expect(tab.locator('.admin-users-table tbody tr')).to_have_count(5)
            capture(tab,'users-'+str(width))
            tab.get_by_role('searchbox',name='Пошук користувачів',exact=True).fill(email)
            expect(tab.locator('.admin-users-table tbody tr')).to_have_count(1)
            tab.locator('.admin-users-table tbody tr').filter(has_text='Бляхар Олена Петрівна').click()
            expect(tab.get_by_text('119 балів',exact=True)).to_be_visible()
            capture(tab,'user-card-'+str(width))
            tab.get_by_role('button',name='← До списку користувачів',exact=True).click()
            expect(tab.get_by_role('searchbox',name='Пошук користувачів',exact=True)).to_have_value(email)
            mobile.close()
        for label in ('Доступи','Пристрої','Журнал'):
            nav.get_by_role('button',name=label,exact=True).click()
            expect(page.get_by_role('heading',name='Адмінпанель',exact=True)).to_be_visible()
        expect(page.locator('.admin-table')).to_contain_text('Ізольоване розблокування')
        top=learner.new_page();top.goto(origin+'/#parameters/leaderboard')
        expect(top.get_by_role('columnheader',name='Балів',exact=True)).to_be_visible()
        row=top.get_by_role('row').filter(has_text=alias)
        expect(row).to_contain_text('119')
        public_text=top.locator('.user-leaderboard').inner_text()
        assert email not in public_text and identity not in public_text
        capture(top,'public-top-1440')
        assert not errors,errors
        report.update(example={'unique_questions':100,'perfect_topics':2,'passed_exams':3,'points':119},
            all_account_types=True,search_filters_and_page_sizes=True,card_preserves_filters=True,
            existing_access_and_devices_reused=True,moderation_identity_and_journal=True,
            blocking_preserves_pro_progress_id=True,public_top_private=True,page_errors=errors)
        browser.close()
    (OUT/'chrome-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=True))


def main():
    mailbox={}
    def deliver(_,channel,address,code):
        assert channel=='email' and address.endswith('@test.invalid')
        mailbox[address]=code
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));origin='http://127.0.0.1:'+str(listener.getsockname()[1])
        server=prepare(origin,origin)
        with patch('backend.app.account_providers.deliver',side_effect=deliver):
            thread=Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True);thread.start()
            try:
                for _ in range(100):
                    if server.started:break
                    time.sleep(.05)
                assert server.started
                server.config.app.state.learning.analytics_origin='learner'
                run(origin,mailbox)
            finally:server.should_exit=True;thread.join(10)


if __name__=='__main__':main()
