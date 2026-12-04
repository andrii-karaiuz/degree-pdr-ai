"""Chrome checks against the production build and the named isolated PostgreSQL only."""
import json
import re
import socket
import time
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from check_accounts_browser import CHROME, ROOT, PASSWORD, prepare
from check_cabinet_browser import api
from check_users_rating_browser import signup, open_admin
from author_notes_isolated import connect, DATABASE
from manage_account_admin import update_role

OUT = ROOT / 'database/generated/admin-table-checks'


def identities():
    with connect() as db:
        assert db.info.dbname == DATABASE
        return {str(row['id']): row['user_number'] for row in db.execute('SELECT id,user_number FROM learner_account')}


def run(origin, mailbox):
    OUT.mkdir(parents=True, exist_ok=True)
    errors = []
    prefix = 'table-' + uuid4().hex[:10]
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True)
        operator = browser.new_context(viewport={'width': 1440, 'height': 1000},
            permissions=['clipboard-read', 'clipboard-write'], timezone_id='Europe/Kyiv')
        operator.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        admin_email = prefix + '-admin@test.invalid'
        admin_id = signup(operator, origin, mailbox, admin_email, 'Назар', 'Коваль')
        with connect(write=True) as db:
            update_role(db, admin_id, 'admin')
            db.execute('UPDATE learner_account SET is_test=true WHERE id=%s', (admin_id,))
        api(operator, origin, '/api/account/login', {'login': admin_email, 'password': PASSWORD})
        issued = api(operator, origin, '/api/account/admin/codes', {})['items'][0]
        learner = None
        synthetic = []
        for index in range(14):
            context = browser.new_context(extra_http_headers={'X-Forwarded-For': f'198.18.1.{index+1}'})
            email = f'{prefix}-{index:02d}@test.invalid'
            uid = signup(context, origin, mailbox, email, 'Олена', 'Коваль')
            synthetic.append(uid)
            if index == 0:
                api(context, origin, '/api/account/activate', {'code': issued['code']})
                learner = {'id': uid, 'email': email}
            context.close()
        with connect(write=True) as db:
            db.execute('UPDATE learner_account SET is_test=true WHERE id=ANY(%s::uuid[])', (synthetic,))
            db.execute("UPDATE learner_account SET first_name='',last_name='',middle_name='' WHERE id=%s", (synthetic[1],))
            db.execute("UPDATE learner_account SET blocked_until=now()+interval '1 day' WHERE id=%s", (synthetic[2],))
        before = identities()
        third = next(uid for uid, number in before.items() if number == 3)
        for query in ('3', '00003'):
            data = api(operator, origin, '/api/account/admin/users?q=' + query, method='get')
            # Raw digits can also match a UUID or contact, so inspect the matching number separately.
            rows = api(operator, origin, '/api/account/admin/users?q=' + query + '&sort=created&direction=asc&page_size=100', method='get')['items']
            assert any(row['id'] == third and row['user_number'] == 3 for row in rows), (query, data['total'])

        page = operator.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        nav = open_admin(page, origin)
        nav.get_by_role('button', name='Користувачі', exact=True).click()
        search = page.get_by_role('searchbox', name='Пошук користувачів', exact=True)

        def user_row(number):
            return page.get_by_role('row', name=re.compile(r'^Користувач № ' + f'{number:05d}' + r'(?: ·|$)'))

        def back():
            page.get_by_role('button', name='← До списку користувачів', exact=True).click()

        def card(uid):
            region = page.get_by_role('region', name='Картка користувача', exact=True)
            expect(region).to_be_visible()
            expect(region.get_by_text(uid, exact=True)).to_be_visible()

        for number in (1, 2, 3):
            search.fill(f'{number:05d}')
            expect(user_row(number).locator('td').first).to_have_text(f'{number:05d}')
        for query in ('3', '00003'):
            page.get_by_label('Сортування', exact=True).select_option('created')
            page.get_by_label('Порядок', exact=True).select_option('asc')
            search.fill(query)
            expect(user_row(3)).to_be_visible()
        for column in (0, 1, 3, 6, 7):
            user_row(3).locator('td').nth(column).click()
            card(third)
            back()
            expect(search).to_have_value('00003')
        user_row(3).locator('td').nth(1).click(position={'x': 3, 'y': 3})
        card(third)
        back()
        for key in ('Enter', 'Space'):
            row = user_row(3)
            row.focus()
            row.press(key)
            card(third)
            back()
        user_row(3).hover()
        assert user_row(3).evaluate("r=>getComputedStyle(r).cursor") == 'pointer'
        assert user_row(3).evaluate("r=>getComputedStyle(r).backgroundColor") != 'rgba(0, 0, 0, 0)'
        assert user_row(3).locator('td').evaluate_all("cells=>[0,1,3,4,6,7,9].every(i=>getComputedStyle(cells[i]).color===getComputedStyle(cells[0].closest('table')).color)")

        search.fill(prefix)
        page.get_by_label('Доступ', exact=True).select_option('basic')
        page.get_by_label('Участь у рейтингу', exact=True).select_option('excluded')
        page.get_by_label('Статус акаунта', exact=True).select_option('active')
        page.get_by_label('Зареєстровані від', exact=True).fill('2000-01-01')
        page.get_by_label('Сортування', exact=True).select_option('name')
        page.get_by_role('button', name='Далі', exact=True).click()
        expect(page.get_by_text('Сторінка 2 із 2', exact=True)).to_be_visible()
        page.locator('.admin-users-table tbody tr').first.click()
        expect(page.get_by_role('region', name='Картка користувача', exact=True)).to_be_visible()
        back()
        for label, value in [('Доступ', 'basic'), ('Участь у рейтингу', 'excluded'), ('Статус акаунта', 'active'),
                             ('Зареєстровані від', '2000-01-01'), ('Сортування', 'name'), ('Порядок', 'asc')]:
            expect(page.get_by_label(label, exact=True)).to_have_value(value)
        expect(search).to_have_value(prefix)
        expect(page.get_by_text('Сторінка 2 із 2', exact=True)).to_be_visible()

        for label in ('Доступ', 'Участь у рейтингу', 'Статус акаунта'):
            page.get_by_label(label, exact=True).select_option('all')
        search.fill(learner['email'])
        action = page.get_by_role('button', name='Відкрити запис для коду ' + issued['code'], exact=True)
        action.click()
        expect(page.get_by_role('region', name='Картка доступу', exact=True)).to_be_visible()
        expect(page.get_by_role('region', name='Картка користувача', exact=True)).to_be_hidden()
        page.get_by_role('button', name='← До списку', exact=True).click()
        expect(action).to_be_visible()

        search.fill(prefix)
        page.get_by_label('Записів на сторінці').select_option('25')
        expect(page.locator('.admin-users-table tbody tr')).to_have_count(15)
        expect(page.locator('.admin-users-table').get_by_text('Без імені', exact=True)).to_have_count(0)
        expect(page.locator('.admin-users-table').get_by_text('Активний', exact=True)).to_have_count(0)
        expect(page.locator('.admin-users-table').get_by_text('Заблокований', exact=True)).to_be_visible()
        assert page.locator('.admin-users-table td[data-label="Повне ім’я"]').filter(has_text='—').count() > 0

        for width in (1440, 768, 390, 320):
            mobile = browser.new_context(**({**p.devices['Pixel 7'], 'viewport': {'width': width, 'height': 900}}
                if width <= 390 else {'viewport': {'width': width, 'height': 1000}}), storage_state=operator.storage_state())
            mobile.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
            tab = mobile.new_page()
            tab.on('pageerror', lambda error: errors.append(str(error)))
            tabs = open_admin(tab, origin)
            tabs.get_by_role('button', name='Користувачі', exact=True).click()
            tab.get_by_label('Порядок', exact=True).select_option('asc')
            table = tab.locator('.admin-users-table')
            expect(table.locator('tbody tr').first.locator('td').first).to_have_text('00001')
            assert table.locator('th').evaluate_all("hs=>hs.every(h=>getComputedStyle(h).whiteSpace==='nowrap'&&h.scrollWidth<=h.clientWidth+1)")
            assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth+1'), width
            assert table.evaluate("t=>parseFloat(getComputedStyle(t).fontSize)>=14")
            assert table.locator('td').first.evaluate("t=>getComputedStyle(t).textDecorationLine==='none'")
            if width <= 390:
                email_cell = table.locator('tbody tr').first.locator('td').nth(3)
                email_cell.scroll_into_view_if_needed()
                email_cell.tap()
                expect(tab.get_by_role('region', name='Картка користувача', exact=True)).to_be_visible()
                tab.get_by_role('button', name='← До списку користувачів', exact=True).tap()
                tab.locator('.admin-users-table-wrap').evaluate('e=>e.scrollLeft=0')
            tab.screenshot(path=str(OUT / f'users-{width}.png'), full_page=True, animations='disabled')
            tabs.get_by_role('button', name='Доступи', exact=True).click()
            tab.get_by_role('searchbox', name='Пошук', exact=True).fill(f"{issued['number']:04d}")
            access_row = tab.get_by_role('row').filter(has=tab.get_by_text(f"{issued['number']:04d}", exact=True))
            expect(access_row).to_be_visible()
            expect(access_row.get_by_text('Активований', exact=True)).to_be_visible()
            if width <= 390:
                copy_button = access_row.get_by_role('button', name='Копіювати код ' + f"{issued['number']:04d}", exact=True)
                assert copy_button.bounding_box()['height'] >= 44
            number = access_row.locator('.admin-record-number')
            assert number.evaluate("e=>getComputedStyle(e).textDecorationLine==='none'")
            tab.screenshot(path=str(OUT / f'accesses-{width}.png'), full_page=True, animations='disabled')
            mobile.close()

        nav.get_by_role('button', name='Доступи', exact=True).click()
        page.get_by_role('searchbox', name='Пошук', exact=True).fill(f"{issued['number']:04d}")
        row = page.get_by_role('row').filter(has=page.get_by_text(f"{issued['number']:04d}", exact=True))
        row.get_by_role('button', name='Копіювати код ' + f"{issued['number']:04d}", exact=True).click()
        expect(page.get_by_role('region', name='Картка доступу', exact=True)).to_have_count(0)
        assert page.evaluate('navigator.clipboard.readText()') == issued['code']
        row.get_by_role('checkbox').check()
        expect(page.get_by_role('region', name='Картка доступу', exact=True)).to_have_count(0)
        buyer = row.get_by_role('button', name='Додати покупця до запису ' + str(issued['number']), exact=True)
        assert buyer.evaluate("e=>getComputedStyle(e).textDecorationLine==='underline'")
        assert buyer.evaluate("e=>getComputedStyle(e).fontSize===getComputedStyle(e.closest('td')).fontSize")
        buyer.click()
        entry = row.get_by_role('textbox')
        entry.fill('Покупець перевірки таблиць')
        entry.press('Enter')
        expect(row.get_by_role('textbox')).to_have_count(0)
        expect(page.get_by_role('region', name='Картка доступу', exact=True)).to_have_count(0)
        row.locator('.admin-record-number').click()
        expect(page.get_by_role('region', name='Картка доступу', exact=True)).to_be_visible()
        back_link = page.get_by_role('button', name='← До списку', exact=True)
        assert back_link.evaluate("e=>getComputedStyle(e).textDecorationLine==='underline'")
        back_link.click()
        row.focus()
        row.press('Space')
        expect(page.get_by_role('region', name='Картка доступу', exact=True)).to_be_visible()
        assert identities() == before, 'Account UUIDs or assigned user numbers changed'
        assert not errors, errors
        report = {'passed': True, 'database': DATABASE, 'chrome': browser.version, 'widths': [1440, 768, 390, 320],
            'user_numbers': ['00001', '00002', '00003'], 'identities_unchanged': True,
            'numeric_and_padded_search': True, 'row_cells_and_keyboard': True, 'nested_actions_independent': True,
            'filters_sort_and_second_page_preserved': True, 'neutral_data_and_missing_name': True,
            'underlined_text_actions': True, 'responsive_table_and_mobile_taps': True, 'page_errors': errors}
        (OUT / 'chrome-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, ensure_ascii=True))
        browser.close()


def main():
    mailbox = {}
    def deliver(_, channel, address, code):
        assert channel == 'email' and address.endswith('@test.invalid')
        mailbox[address] = code
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        origin = 'http://127.0.0.1:' + str(listener.getsockname()[1])
        server = prepare(origin, origin)
        with patch('backend.app.account_providers.deliver', side_effect=deliver):
            thread = Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started: break
                    time.sleep(.05)
                assert server.started
                run(origin, mailbox)
            finally:
                server.should_exit = True
                thread.join(10)


if __name__ == '__main__':
    main()
