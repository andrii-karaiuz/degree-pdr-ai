"""Verify both admin grant paths using Chrome and the isolated account fixture."""
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from check_accounts_browser import CHROME, OUT, PASSWORD
from check_phone_browser import isolated_client_headers, site
from check_users_rating_browser import api, open_admin, signup
from author_notes_isolated import connect, DATABASE
from manage_account_admin import update_role


def check_user_card(page, email, name):
    page.get_by_label('Пошук користувачів').fill(email)
    page.locator('.admin-users-table tbody tr').filter(has_text=email).get_by_text(name,exact=True).click()
    card=page.get_by_role('region',name='Картка користувача')
    expect(card.get_by_text(email,exact=True)).to_be_visible()
    card.get_by_role('button',name='Надати PRO',exact=True).click()
    return card,card.get_by_role('region',name='Надання PRO')


def capture(page,name):
    page.evaluate('document.activeElement?.blur();window.scrollTo(0,0)')
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
    page.screenshot(path=str(OUT/f'{name}.png'),full_page=True,scale='css',animations='disabled',
                    style='.bottom-nav, .skip-link { visibility: hidden }')


def grant(card, form, email, code):
    expect(form.get_by_text(email,exact=True)).to_be_visible()
    expect(form.get_by_text(code,exact=True)).to_be_visible()
    identity=form.get_by_role('region',name='Підтвердження особи')
    if identity.is_visible():
        identity.get_by_label('Поточний пароль',exact=True).fill(PASSWORD)
        identity.get_by_role('button',name='Підтвердити особу',exact=True).click()
    form.get_by_role('checkbox',name='Перевірено користувача та код').check()
    form.get_by_role('button',name='Підтвердити надання PRO',exact=True).click()
    expect(card.get_by_text('PRO надано. Код прив’язано до акаунта.')).to_be_visible()
    expect(card.get_by_text('Адміністратором',exact=True)).to_be_visible()
    expect(card.get_by_text('PRO',exact=True)).to_be_visible()


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    with site(False) as (origin,mail,_), sync_playwright() as pw:
        with pw.chromium.launch(executable_path=CHROME,headless=False,args=['--hide-scrollbars']) as browser:
            operator=browser.new_context(viewport={'width':1440,'height':1000},extra_http_headers=isolated_client_headers())
            learner=browser.new_context(**pw.devices['Pixel 7'],extra_http_headers=isolated_client_headers())
            another=browser.new_context(extra_http_headers=isolated_client_headers())
            for context in (operator,learner,another):
                context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
            prefix=f'grant-{uuid4().hex[:12]}'
            admin_email=prefix+'-admin@test.invalid'
            email=prefix+'-basic@test.invalid'
            second_email=prefix+'-second@test.invalid'
            admin_id=signup(operator,origin,mail,admin_email,'Назар','Адміненко')
            with connect(write=True) as db:
                assert db.info.dbname==DATABASE
                update_role(db,admin_id,'admin')
            api(operator,origin,'/api/account/login',{'login':admin_email,'password':PASSWORD})
            identity=signup(learner,origin,mail,email,'Олена','Водійко')
            second=signup(another,origin,mail,second_email,'Марія','Світла')
            before=learner.request.get(origin+'/api/me/statistics?categories=B').json()
            buyer='Покупець окремого замовлення'
            issued=api(operator,origin,'/api/account/admin/codes',{'full_name':buyer})['items'][0]
            secret,number=issued['code'],issued['number']

            page=operator.new_page()
            nav=open_admin(page,origin)
            nav.get_by_role('button',name='Користувачі',exact=True).click()
            expect(page.get_by_label('Зареєстровані від')).to_be_visible()
            expect(page.get_by_label('Зареєстровані до')).to_have_count(0)
            card,form=check_user_card(page,email,'Водійко Олена Петрівна')
            form.get_by_label('Пошук вільного коду').fill(secret)
            choice=form.locator('option').filter(has_text=secret)
            expect(choice).to_have_count(1)
            form.get_by_label('Вільний код').select_option(choice.get_attribute('value'))
            expect(form.get_by_text('Водійко Олена Петрівна',exact=True)).to_be_visible()
            grant(card,form,email,secret)
            card.get_by_role('button',name='Відкрити запис для коду '+secret).click()
            access=page.get_by_role('region',name='Картка доступу')
            expect(access.get_by_label('Покупець',exact=True)).to_have_value(buyer)
            expect(access.get_by_text(email,exact=True)).to_be_visible()
            access.get_by_role('button',name='Водійко Олена Петрівна',exact=True).click()
            expect(card.get_by_text(email,exact=True)).to_be_visible()
            expect(card.get_by_text('Адміністратором',exact=True)).to_be_visible()
            nav.get_by_role('button',name='Доступи',exact=True).click()
            page.get_by_role('searchbox',name='Пошук',exact=True).fill(str(number))
            page.get_by_role('button',name='Знайти',exact=True).click()
            row=page.get_by_role('row').filter(has_text=secret)
            expect(row).to_contain_text(buyer)
            expect(row).to_contain_text(email)
            expect(row.locator('[data-label="Активовано"]')).not_to_have_text('—')
            expect(row).to_contain_text('Активований')
            row.get_by_role('button',name=f'Редагувати покупця запису {number}').click()
            updated_buyer='Оновлений покупець замовлення'
            row.get_by_role('textbox',name=f'Покупець запису {number}').fill(updated_buyer)
            row.get_by_role('button',name='Зберегти',exact=True).click()
            expect(row).to_contain_text(updated_buyer)
            expect(row).to_contain_text(email)
            expect(access).to_have_count(0)
            capture(page,'admin-accesses-numbered-desktop')
            row.get_by_role('button',name='Водійко Олена Петрівна').click()
            expect(card.get_by_text(identity,exact=True)).to_be_visible()
            user_number=f'{operator.request.get(origin+"/api/account/admin/users/"+identity).json()["user_number"]:05d}'
            expect(card.get_by_role('heading',name='Користувач № '+user_number)).to_be_visible()
            assert card.locator(':scope > .admin-user-section > h3').all_text_contents()==[
                'Особисті дані','Доступ PRO','Рейтинг і навчання','Безпека та модерація']
            expect(card.get_by_role('region',name='Модерація публічних імен')).to_have_count(0)
            capture(page,'admin-user-card-numbered-desktop')
            learner_page=learner.new_page()
            learner_page.goto(origin+'/#parameters')
            expect(learner_page.get_by_text('PRO активний',exact=True)).to_be_visible()
            assert learner.request.get(origin+'/api/me/statistics?categories=B').json()==before
            csrf=another.request.get(origin+'/api/session').json()['csrf_token']
            reused=another.request.post(origin+'/api/account/activate',
                data={'code':secret},headers={'X-CSRF-Token':csrf})
            assert reused.status==422

            page.get_by_role('button',name='← До списку користувачів').click()
            with page.expect_response(lambda response: '/admin/users?q='+user_number+'&' in response.url) as search:
                page.get_by_label('Пошук користувачів').fill(user_number)
            assert any(item['id']==identity for item in search.value.json()['items'])
            users=page.locator('.admin-users-table')
            matched=users.locator('tbody tr').filter(has_text=email)
            expect(matched).to_contain_text(user_number)
            assert users.get_by_role('columnheader').all_text_contents()==[
                '№','Повне ім’я','Псевдонім','Email','Телефон','Код','Рейтинг','Бали','Доступ','Дата реєстрації']
            matched.get_by_role('button',name='Відкрити запис для коду '+secret).click()
            expect(access.get_by_label('Покупець',exact=True)).to_have_value(updated_buyer)
            access.get_by_role('button',name='Водійко Олена Петрівна',exact=True).click()
            expect(card.get_by_role('heading',name='Користувач № '+user_number)).to_be_visible()
            page.get_by_role('button',name='← До списку користувачів').click()
            card,form=check_user_card(page,second_email,'Світла Марія Петрівна')
            form.get_by_role('button',name='Створити новий код').click()
            form.get_by_role('button',name='Створити коди').click()
            selection=form.get_by_label('Вільний код')
            expect(selection).not_to_have_value('')
            next_code=selection.locator('option:checked').inner_text().split()[0]
            grant(card,form,second_email,next_code)
            expect(card.get_by_text(second,exact=True)).to_be_visible()
            page.get_by_role('button',name='← До списку користувачів').click()
            page.get_by_label('Пошук користувачів').fill(prefix)
            expect(users.locator('tbody tr')).to_have_count(3)
            capture(page,'admin-users-numbered-desktop')
            with browser.new_context(**(pw.devices['Pixel 7']|{'viewport':{'width':390,'height':844}}),
                                     extra_http_headers=isolated_client_headers()) as mobile:
                mobile.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
                api(mobile,origin,'/api/account/login',{'login':admin_email,'password':PASSWORD})
                mobile_page=mobile.new_page()
                mobile_nav=open_admin(mobile_page,origin)
                mobile_nav.get_by_role('button',name='Користувачі',exact=True).click()
                mobile_page.get_by_label('Пошук користувачів').fill(prefix)
                expect(mobile_page.locator('.admin-users-table tbody tr')).to_have_count(3)
                capture(mobile_page,'admin-users-numbered-mobile')
                mobile_page.locator('.admin-users-table tbody tr').filter(has_text=email).click()
                expect(mobile_page.get_by_role('heading',name='Користувач № '+user_number)).to_be_visible()
                capture(mobile_page,'admin-user-card-numbered-mobile')
                mobile_nav.get_by_role('button',name='Доступи',exact=True).click()
                mobile_page.get_by_role('searchbox',name='Пошук',exact=True).fill(str(number))
                mobile_page.get_by_role('button',name='Знайти',exact=True).click()
                expect(mobile_page.get_by_role('row').filter(has_text=secret)).to_contain_text(updated_buyer)
                capture(mobile_page,'admin-accesses-numbered-mobile')
    print('Chrome passed number search, both record links, both grant paths, inline buyer editing, and desktop and mobile tables and user cards.')


if __name__=='__main__':
    run()
