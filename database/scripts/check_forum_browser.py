"""Check the production UI in Chrome against an isolated PostgreSQL."""
import re
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from check_accounts_browser import CHROME, ROOT, PASSWORD
from check_phone_browser import isolated_client_headers, site
from check_users_rating_browser import api, open_admin, signup
from author_notes_isolated import connect, DATABASE
from manage_account_admin import update_role

OUT = ROOT/'database/generated/forum-checks'
FORUM = '#parameters/forum'
FAQ = (
    'Як записатися на іспит у сервісному центрі МВС?',
    'Що робити в день теоретичного іспиту?',
    'Що робити в день практичного іспиту?',
)
BOOKING = 'https://eqn.hsc.gov.ua/'
INSTRUCTIONS = 'https://hsc.gov.ua/e-zapis/'
VIDEO = 'https://youtu.be/QpQ1YlfSIZ4?si=GBShtLRy5dGF9hGR'


def capture(page, name=None):
    page.evaluate('document.activeElement?.blur();window.scrollTo(0,0)')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1'), page.viewport_size
    if name:
        page.screenshot(path=str(OUT/(name+'.png')), full_page=True, scale='css', animations='disabled',
                        style='.bottom-nav, .skip-link { visibility:hidden }')


def new_context(browser, **options):
    context = browser.new_context(extra_http_headers=isolated_client_headers(), service_workers='block', **options)
    context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
    return context


def visit_forum(page, origin):
    page.goto(origin+'/#parameters')
    menu=page.get_by_role('navigation',name='Розділи кабінету')
    expect(menu.get_by_role('button').nth(3)).to_have_text('Налаштування')
    expect(menu.get_by_role('button').nth(4)).to_have_text('Форум')
    menu.get_by_role('button',name='Форум',exact=True).click()
    expect(page.get_by_role('heading',name='Форум',exact=True)).to_be_visible()
    faq=page.get_by_role('region',name='Часті запитання')
    for title in FAQ:
        expect(faq.get_by_role('link',name=re.compile(re.escape(title)))).to_be_visible()
    assert faq.locator('.forum-row strong').all_text_contents()[:3] == list(FAQ)
    for label in ('Телефон','Viber','Telegram','WhatsApp'):
        expect(page.get_by_role('link',name=label,exact=True)).to_be_visible()
    return faq


def check_bulk(page, nav, buyer, screenshot):
    nav.get_by_role('button',name='Доступи',exact=True).click()
    with page.expect_response(lambda response: '/admin/accesses?' in response.url and buyer in response.url):
        page.get_by_role('searchbox',name='Пошук',exact=True).fill(buyer)
        page.get_by_role('button',name='Знайти',exact=True).click()
    expect(page.get_by_text('Показано 1–10 із 12')).to_be_visible()
    box=page.get_by_role('checkbox',name='Вибрати всі записи сторінки')
    bulk=page.get_by_role('button',name=re.compile('^Масові дії'))
    assert abs((box.bounding_box()['y']+box.bounding_box()['height']/2)-
               (bulk.bounding_box()['y']+bulk.bounding_box()['height']/2)) < 3
    expect(page.get_by_text('Усі на сторінці',exact=True)).to_have_count(0)
    box.check()
    expect(page.locator('.admin-table tbody input:checked')).to_have_count(10)
    expect(bulk).to_have_text('Масові дії · 10')
    page.get_by_role('button',name='Далі',exact=True).click()
    expect(page.get_by_text('Показано 11–12 із 12')).to_be_visible()
    box.check()
    expect(page.locator('.admin-table tbody input:checked')).to_have_count(2)
    expect(bulk).to_have_text('Масові дії · 2')
    box.uncheck()
    expect(page.locator('.admin-table tbody input:checked')).to_have_count(0)
    expect(bulk).to_have_text('Масові дії')
    bulk.click()
    expect(page.get_by_text('Номери записів або діапазони')).to_be_visible()
    bulk.click()
    assert page.get_by_role('button',name='Створити коди').evaluate("el=>getComputedStyle(el).backgroundImage").startswith('linear-gradient')
    capture(page,screenshot)


def moderation_tabs(page, nav):
    assert nav.get_by_role('button').all_text_contents()==['Користувачі','Доступи','Пристрої','Модерація','Журнал']
    nav.get_by_role('button',name='Модерація',exact=True).click()
    inner=page.get_by_role('navigation',name='Розділи модерації')
    expect(inner).to_be_visible()
    assert inner.get_by_role('button').all_text_contents()==['Імена та псевдоніми','Запитання форуму']
    return inner.get_by_role('button',name='Імена та псевдоніми'),inner.get_by_role('button',name='Запитання форуму')


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    with site(False) as (origin, mail, _), sync_playwright() as pw:
        with pw.chromium.launch(executable_path=CHROME, headless=True, args=['--disable-background-networking']) as browser:
            operator=new_context(browser, viewport={'width':1440,'height':1000})
            learner=new_context(browser, viewport={'width':1440,'height':1000},permissions=['clipboard-read','clipboard-write'])
            mobile=new_context(browser, **(pw.devices['Pixel 7']|{'viewport':{'width':390,'height':844}}))
            token=uuid4().hex[:9]
            admin_email=f'forum-{token}-admin@test.invalid'
            email=f'forum-{token}-learner@test.invalid'
            admin_id=signup(operator,origin,mail,admin_email,'Андрій','Мороз')
            with connect(write=True) as db:
                assert db.info.dbname==DATABASE
                update_role(db,admin_id,'admin')
            api(operator,origin,'/api/account/login',{'login':admin_email,'password':PASSWORD})
            learner_id=signup(learner,origin,mail,email,'Олена','Водійко','Дорога')
            signup(mobile,origin,mail,f'forum-{token}-reader@test.invalid','Ганна','Лісова')
            assert not learner.request.get(origin+'/api/session').json()['account']['school_access']
            assert learner.request.get(origin+'/api/account/admin/forum').status==403
            page=learner.new_page()
            faq=visit_forum(page,origin)
            capture(page,'forum-desktop')
            page.get_by_role('button',name='Скопіювати номер телефону').click()
            expect(page.get_by_text('Номер скопійовано',exact=True)).to_be_visible()
            assert (page.evaluate('navigator.clipboard.readText()') or '').startswith('+380')
            page.get_by_role('searchbox',name='Пошук запитань').fill('ПРАКТИЧНОГО')
            expect(faq.get_by_role('link',name=FAQ[2],exact=False)).to_be_visible()
            expect(faq.get_by_role('link',name=FAQ[1],exact=False)).to_have_count(0)
            page.get_by_role('searchbox',name='Пошук запитань').clear()
            faq.get_by_role('link',name=FAQ[0],exact=False).click()
            expect(page.get_by_role('heading',name=FAQ[0])).to_be_visible()
            expect(page.get_by_role('link',name='Перейти до Е-запису')).to_have_attribute('href', BOOKING)
            expect(page.get_by_role('link',name='Інструкція ГСЦ МВС з Е-запису')).to_have_attribute('href', INSTRUCTIONS)
            expect(page.get_by_role('link',name='Відеоінструкція')).to_have_attribute('href', VIDEO)
            expect(page.locator('article ol li')).to_have_count(7)
            page.reload()
            expect(page.get_by_role('heading',name=FAQ[0])).to_be_visible()
            capture(page,'forum-answer')
            for width in (320,390,768):
                page.set_viewport_size({'width':width,'height':844})
                capture(page)
            page.set_viewport_size({'width':1440,'height':1000})
            page.get_by_role('button',name='До форуму',exact=True).click()
            faq.get_by_role('link',name=FAQ[1],exact=False).click()
            expect(page.locator('article ol li')).to_have_count(8)
            expect(page.locator('article ol li').nth(1)).to_contain_text('Якщо не записувалися онлайн,')
            booking_link=page.get_by_role('link',name='онлайн',exact=True)
            expect(booking_link).to_be_visible()
            booking_link.click()
            expect(page.get_by_role('heading',name=FAQ[0])).to_be_visible()
            page.go_back()
            expect(page.get_by_role('heading',name=FAQ[1])).to_be_visible()
            page.go_back()
            faq.get_by_role('link',name=FAQ[2],exact=False).click()
            expect(page.get_by_text(re.compile('420 грн'))).to_be_visible()
            page.get_by_role('button',name='До форуму',exact=True).click()

            phone=mobile.new_page()
            visit_forum(phone,origin)
            capture(phone,'forum-mobile')
            for width in (320,768):
                phone.set_viewport_size({'width':width,'height':844})
                capture(phone)
            phone.set_viewport_size({'width':390,'height':844})
            phone.get_by_role('link',name='Поставити запитання').click()
            expect(phone.get_by_role('heading',name='Поставити запитання')).to_be_visible()
            capture(phone,'forum-ask')
            for width in (320,768,1440):
                phone.set_viewport_size({'width':width,'height':844})
                capture(phone)
            phone.set_viewport_size({'width':390,'height':844})

            page.get_by_role('link',name='Поставити запитання').click()
            title=f'Чи треба зберігати талон {token}?'
            page.get_by_label('Тема',exact=True).fill(title)
            page.get_by_label('Текст запитання').fill('Чи достатньо мати талон в телефоні перед іспитом?')
            expect(page.get_by_role('button',name='Надіслати запитання')).to_be_disabled()
            page.get_by_role('checkbox').check()
            page.get_by_role('button',name='Надіслати запитання').click()
            expect(page.get_by_role('heading',name=title)).to_be_visible()
            expect(page.get_by_text('Нове',exact=True)).to_be_visible()
            question_url=page.url
            phone.goto(question_url)
            expect(phone.get_by_text('Запитання не знайдено')).to_be_visible()

            admin_page=operator.new_page()
            nav=open_admin(admin_page,origin)
            names_tab,forum_tab=moderation_tabs(admin_page,nav)
            requests=[]
            admin_page.on('request',lambda request: requests.append(request.url)
                          if '/admin/forum?' in request.url or 'moderation=true' in request.url else None)
            admin_page.get_by_label('Лише очікують перевірки').uncheck()
            admin_page.get_by_role('combobox',name='Доступ',exact=True).select_option('basic')
            with admin_page.expect_response(lambda response: '/admin/users?' in response.url and 'q=forum-' in response.url):
                admin_page.get_by_role('searchbox',name='Пошук користувачів',exact=True).fill(email)
            names_list=admin_page.get_by_role('region',name='Імена та псевдоніми')
            expect(names_list.get_by_role('button',name='Водійко Олена Петрівна')).to_be_visible()
            capture(admin_page,'moderation-names-desktop')
            forum_tab.click()
            admin_page.get_by_label('Статус',exact=True).select_option('new')
            with admin_page.expect_response(lambda response: '/admin/forum?' in response.url and 'q='+token in response.url):
                admin_page.get_by_label('Пошук матеріалів').fill(token)
            expect(admin_page.get_by_role('button',name=title,exact=True)).to_be_visible()
            seen=len(requests)
            names_tab.click()
            expect(admin_page.get_by_role('searchbox',name='Пошук користувачів',exact=True)).to_have_value(email)
            expect(admin_page.get_by_role('combobox',name='Доступ',exact=True)).to_have_value('basic')
            expect(admin_page.get_by_label('Лише очікують перевірки')).not_to_be_checked()
            forum_tab.click()
            expect(admin_page.get_by_label('Пошук матеріалів')).to_have_value(token)
            expect(admin_page.get_by_label('Статус',exact=True)).to_have_value('new')
            assert len(requests)==seen
            admin_page.get_by_role('button',name=title,exact=True).click()
            answer='Збережіть номер талона й перевірте вимоги перед візитом.'
            admin_page.get_by_label('Відповідь автошколи').fill(answer)
            admin_page.get_by_label('Рішення').select_option('answered')
            admin_page.get_by_role('button',name='Зберегти рішення').click()
            expect(admin_page.get_by_text('Зміни збережено.')).to_be_visible()
            page.reload()
            expect(page.get_by_text(answer,exact=True)).to_be_visible()
            phone.reload()
            expect(phone.get_by_text('Запитання не знайдено')).to_be_visible()
            answer='Збережіть номер талона та перевірте документи перед візитом.'
            admin_page.get_by_label('Відповідь автошколи').fill(answer)
            admin_page.get_by_label('Рішення').select_option('published')
            admin_page.get_by_label('Перевірено, що запитання й відповідь не містять особистих даних.').check()
            admin_page.get_by_label('Закріпити').check()
            admin_page.get_by_role('button',name='Зберегти рішення').click()
            expect(admin_page.get_by_text(re.compile('^Опубліковано · Створено'))).to_be_visible()
            capture(admin_page,'admin-forum')
            admin_page.get_by_role('button',name='Відкрити акаунт автора').click()
            expect(admin_page.get_by_role('region',name='Картка користувача')).to_be_visible()
            admin_page.get_by_role('button',name='← До модерації').click()
            expect(forum_tab).to_have_attribute('aria-current','page')
            expect(admin_page.get_by_label('Відповідь автошколи')).to_have_value(answer)
            admin_page.get_by_role('button',name='← До списку матеріалів форуму').click()
            expect(admin_page.get_by_label('Пошук матеріалів')).to_have_value(token)
            expect(admin_page.get_by_label('Статус',exact=True)).to_have_value('new')
            admin_page.get_by_label('Статус',exact=True).select_option('published')
            expect(admin_page.get_by_role('button',name=title,exact=True)).to_be_visible()
            admin_page.get_by_label('Матеріали',exact=True).select_option('faq')
            admin_page.get_by_label('Статус',exact=True).select_option('published')
            admin_page.get_by_label('Пошук матеріалів').fill('теоретичного іспиту')
            expect(admin_page.get_by_role('button',name=FAQ[1],exact=True)).to_be_visible()
            names_tab.click()
            forum_tab.click()
            expect(admin_page.get_by_label('Матеріали',exact=True)).to_have_value('faq')
            expect(admin_page.get_by_label('Статус',exact=True)).to_have_value('published')
            expect(admin_page.get_by_label('Пошук матеріалів')).to_have_value('теоретичного іспиту')
            admin_page.get_by_role('button',name=FAQ[1],exact=True).click()
            expect(admin_page.get_by_label('Назва запитання')).to_have_value(FAQ[1])
            admin_page.get_by_role('button',name='← До списку матеріалів форуму').click()
            expect(admin_page.get_by_role('button',name=FAQ[1],exact=True)).to_be_visible()
            phone.reload()
            expect(phone.get_by_text(answer,exact=True)).to_be_visible()
            expect(phone.get_by_text(email,exact=True)).to_have_count(0)
            expect(phone.get_by_text(learner_id,exact=True)).to_have_count(0)

            buyer='Batch'+token
            batch=api(operator,origin,'/api/account/admin/codes',{'count':12,'full_name':buyer})['items']
            check_bulk(admin_page,nav,buyer,'admin-accesses')
            with new_context(browser,storage_state=operator.storage_state(),
                    **(pw.devices['Pixel 7']|{'viewport':{'width':390,'height':844}})) as mobile_admin:
                mobile_admin_page=mobile_admin.new_page()
                mobile_nav=open_admin(mobile_admin_page,origin)
                check_bulk(mobile_admin_page,mobile_nav,buyer,'admin-accesses-mobile')
                mobile_names,mobile_forum=moderation_tabs(mobile_admin_page,mobile_nav)
                expect(mobile_names).to_have_attribute('aria-current','page')
                mobile_admin_page.get_by_role('searchbox',name='Пошук користувачів',exact=True).fill(email)
                mobile_forum.click()
                mobile_admin_page.get_by_label('Пошук матеріалів').fill(token)
                mobile_admin_page.get_by_role('button',name=title,exact=True).click()
                expect(mobile_admin_page.get_by_label('Відповідь автошколи')).to_have_value(answer)
                capture(mobile_admin_page,'moderation-forum-mobile')
                mobile_admin_page.get_by_role('button',name='← До списку матеріалів форуму').click()
                expect(mobile_admin_page.get_by_label('Пошук матеріалів')).to_have_value(token)
                mobile_names.click()
                expect(mobile_admin_page.get_by_role('searchbox',name='Пошук користувачів',exact=True)).to_have_value(email)
            api(learner,origin,'/api/account/activate',{'code':batch[0]['code']})
            assert learner.request.get(origin+'/api/session').json()['account']['school_access']
            visit_forum(page,origin)
            visit_forum(operator.new_page(),origin)
            nav.get_by_role('button',name='Користувачі',exact=True).click()
            admin_page.get_by_role('searchbox',name='Пошук користувачів',exact=True).fill(email)
            user_row=admin_page.locator('.admin-users-table tbody tr').filter(has_text=email)
            user_row.click()
            card=admin_page.get_by_role('region',name='Картка користувача')
            with connect() as db:
                number=db.execute('SELECT user_number FROM learner_account WHERE id=%s',(learner_id,)).fetchone()['user_number']
            api_number=operator.request.get(origin+'/api/account/admin/users/'+learner_id).json()['user_number']
            assert api_number==number
            expect(card.get_by_role('heading',name=f'Користувач № {number:05d}')).to_be_visible()
            expect(card.get_by_role('region',name='Модерація публічних імен')).to_have_count(0)
            capture(admin_page,'admin-user-card')
            nav.get_by_role('button',name='Модерація',exact=True).click()
            names_tab.click()
            admin_page.get_by_role('combobox',name='Доступ',exact=True).select_option('pro')
            names_list.get_by_role('button',name='Водійко Олена Петрівна').click()
            review=admin_page.get_by_role('region',name='Модерація публічних імен')
            expect(review).to_be_visible()
            expect(card).to_have_count(0)
            review.get_by_role('button',name='Відкрити картку користувача').click()
            expect(card).to_be_visible()
            admin_page.get_by_role('button',name='← До модерації').click()
            expect(names_tab).to_have_attribute('aria-current','page')
            nickname=review.locator('.admin-public-name').filter(has_text='Дорога')
            for button,status in (('Відхилити','Відхилено'),('Схвалити','Схвалено')):
                nickname.get_by_role('button',name=button,exact=True).click()
                confirm=review.get_by_role('region',name='Підтвердження особи')
                if confirm.is_visible():
                    confirm.get_by_label('Поточний пароль',exact=True).fill(PASSWORD)
                    confirm.get_by_role('button',name='Підтвердити особу',exact=True).click()
                review.get_by_label('Причина рішення').fill('Перевірка модерації в ізольованій БД')
                review.get_by_role('button',name='Підтвердити рішення').click()
                expect(nickname.get_by_text(status,exact=True)).to_be_visible()
            admin_page.get_by_role('button',name='← До списку імен та псевдонімів').click()
            expect(admin_page.get_by_role('searchbox',name='Пошук користувачів',exact=True)).to_have_value(email)
            with connect() as db:
                audit=db.execute("""SELECT action FROM account_audit WHERE actor_id=%s AND target_id=%s
                    AND action IN ('name_approve','name_reject','forum_question_answered','forum_question_published')""",
                    (admin_id,learner_id)).fetchall()
                assert {row['action'] for row in audit}=={'name_approve','name_reject','forum_question_answered','forum_question_published'}
            print(f'Chrome {browser.version}: 320/390/768/1440, real API, isolated database, forum publication and admin checks.')


if __name__=='__main__':
    run()
