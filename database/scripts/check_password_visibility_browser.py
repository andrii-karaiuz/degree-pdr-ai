"""Check password actions and recovery navigation in real Chrome with isolated test accounts."""
import json
import re
import socket
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from author_notes_isolated import DATABASE, connect
from check_accounts_browser import CHROME, PASSWORD, prepare, state

OUT = Path(__file__).resolve().parents[1] / 'generated/password-visibility-checks'


def field(page, label):
    return page.get_by_label(re.compile('^' + re.escape(label) + r'(?: \*)?$'))


def api(context, origin, path, data=None):
    csrf = state(context, origin)['csrf_token']
    response = context.request.post(origin + '/api/account' + path, data=data,
                                    headers={'X-CSRF-Token': csrf})
    assert response.ok, (path, response.status)
    return response.json()


def check_password(page, label, *, form, mobile, requests, checks, secret='пароль', value=PASSWORD, capture=None):
    password = field(page, label)
    password.fill(value)
    toggle = password.locator('..').get_by_role('button')
    others = page.locator('.account-password input').evaluate_all(
        '(inputs, id) => inputs.filter(input => input.id !== id).map(input => [input.id, input.type, input.value])',
        password.get_attribute('id'))
    writes = len(requests)
    url = page.url
    page.evaluate("window.passwordCheckSubmits = 0; document.addEventListener('submit', () => window.passwordCheckSubmits++, {capture:true})")

    def check(hidden):
        expect(password).to_have_attribute('type', 'password' if hidden else 'text')
        expect(password).to_have_value(value)
        expect(toggle).to_have_accessible_name(('Показати ' if hidden else 'Приховати ') + secret)
        expect(toggle.locator('svg')).to_have_class(re.compile(r'\blucide-eye-off\b' if hidden else r'\blucide-eye\b'))
        if not hidden:
            expect(toggle.locator('.lucide-eye-off')).to_have_count(0)
        # Chrome's computed masking must agree with type, action label and the rendered icon.
        assert password.evaluate('input => getComputedStyle(input).webkitTextSecurity') == ('disc' if hidden else 'none')
        assert page.locator('.account-password input').evaluate_all(
            '(inputs, id) => inputs.filter(input => input.id !== id).map(input => [input.id, input.type, input.value])',
            password.get_attribute('id')) == others
        assert page.url == url
        assert len(requests) == writes, 'Visibility toggle made a write request'
        assert page.evaluate('window.passwordCheckSubmits') == 0, 'Visibility toggle submitted a form'

    check(True)
    if capture:
        page.screenshot(path=str(OUT / f'{capture}-hidden.png'), full_page=True)
    for hidden in (False, True, False, True):
        if mobile:
            toggle.tap()
        else:
            toggle.click()
        check(hidden)
        expect(password).to_be_focused()
        if capture and not hidden:
            page.screenshot(path=str(OUT / f'{capture}-visible.png'), full_page=True)
            capture = None
    password.press('Tab')
    expect(toggle).to_be_focused()
    toggle.press('Enter')
    check(False)
    expect(toggle).to_be_focused()
    toggle.press('Space')
    check(True)
    expect(toggle).to_be_focused()
    checks.append({'form': form, 'field': label, 'pointer_cycles': 2, 'keyboard': True,
                   'masking_matches_icon': True, 'focus_preserved': True,
                   'value_preserved': True, 'no_submit_or_write': True})


def check_recovery(page, origin, name):
    page.goto(origin + '/?auth=recover')
    send = page.get_by_role('button', name='Надіслати код', exact=True)
    expect(send).to_be_visible()
    expect(page.get_by_role('button', name='На початковий екран')).to_have_count(0)
    form = send.locator('..')
    assert form.get_by_role('button').all_text_contents() == [
        'Надіслати код', 'Маю резервний ключ', ' Повернутися до входу']
    styles = page.locator('.account-recovery-links button').evaluate_all('''buttons => buttons.map(button => {
        const style = getComputedStyle(button);
        const rect = button.getBoundingClientRect();
        return {font: style.fontSize, color: style.color, padding: style.padding,
                background: style.backgroundColor, border: style.borderWidth,
                width: rect.width, height: rect.height, y: rect.y};
    })''')
    assert len(styles) == 2
    first, last = styles
    for key in ('font', 'color', 'padding', 'background', 'border'):
        assert first[key] == last[key], (key, styles)
    assert first['font'] == '14px' and first['color'] == 'rgb(187, 36, 65)', styles
    assert first['background'] == 'rgba(0, 0, 0, 0)' and first['border'] == '0px', styles
    assert all(item['height'] >= 44 and item['width'] >= 44 for item in styles), styles
    assert first['y'] >= send.bounding_box()['y'] + send.bounding_box()['height']
    assert last['y'] - first['y'] - first['height'] == 4, styles
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Horizontal overflow'
    page.screenshot(path=str(OUT / f'recovery-{name}.png'), full_page=True)
    return styles


def check_context(browser, options, origin, mailbox, name):
    mobile = bool(options.get('is_mobile'))
    with browser.new_context(**options) as context:
        context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        page = context.new_page()
        page.set_default_timeout(15000)
        writes, errors, checks = [], [], []
        page.on('request', lambda request: writes.append(request.url) if request.method not in ('GET', 'HEAD', 'OPTIONS') else None)
        page.on('pageerror', lambda error: errors.append(str(error)))

        def check(label, form, **kwargs):
            check_password(page, label, form=form, mobile=mobile, requests=writes, checks=checks, **kwargs)

        page.goto(origin + '/?auth=password')
        check('Пароль', 'login', capture='login-' + name)
        page.goto(origin + '/?auth=register')
        field(page, 'Ім’я').fill('Тест')
        field(page, 'Прізвище').fill('Видимості')
        email = 'visibility-' + uuid4().hex + '@test.invalid'
        field(page, 'Email').fill(email)
        check('Пароль', 'registration')
        check('Повторіть пароль', 'registration-repeat', secret='повторний пароль')
        page.get_by_role('checkbox',name=re.compile('^Погоджуюся з умовами')).check()
        page.get_by_role('button', name='Надіслати код', exact=True).click()
        expect(field(page, 'Код підтвердження')).to_be_visible()
        field(page, 'Код підтвердження').fill(mailbox[email])
        page.get_by_role('button', name='Підтвердити код', exact=True).click()
        expect(page.locator('.bottom-nav')).to_be_visible()
        account_id = state(context, origin)['account']['id']

        page.goto(origin + '/#parameters/profile')
        page.get_by_role('button', name='Безпека та зміна пароля').click()
        check('Поточний пароль', 'account-identity-confirmation')
        page.get_by_role('button', name='Підтвердити особу', exact=True).click()
        expect(page.get_by_text('Особу підтверджено на 5 хвилин.')).to_be_visible()
        check('Новий пароль', 'change-password')
        check('Повторіть пароль', 'change-password-repeat')
        recovery_key = api(context, origin, '/recovery-keys')['keys'][0]

        page.goto(origin + '/#parameters')
        page.get_by_role('button', name='Видалити акаунт', exact=True).click()
        check('Поточний пароль', 'deletion-identity-confirmation')
        page.get_by_role('dialog').get_by_role('button', name='Скасувати', exact=True).click()

        # Only promote the synthetic profile in the explicitly isolated test database.
        with connect(write=True) as database:
            assert database.info.dbname == DATABASE
            result = database.execute("UPDATE learner_account SET role='admin' WHERE id=%s AND is_test=true", (account_id,))
            assert result.rowcount == 1
        number = api(context, origin, '/admin/codes', {'full_name': 'Перевірка видимості Chrome'})['items'][0]['number']
        page.reload()
        page.get_by_role('button', name='Адмінпанель', exact=True).click()
        page.get_by_role('button', name='Масові дії', exact=True).click()
        page.get_by_label('Номери записів або діапазони').fill(str(number).zfill(4))
        page.get_by_role('button', name='Архівувати', exact=True).click()
        check('Поточний пароль', 'admin-identity-confirmation')
        page.goto(origin + '/#parameters')
        page.get_by_role('button', name='Вийти', exact=True).click()
        expect(page.locator('.auth-welcome')).to_be_visible()

        styles = check_recovery(page, origin, name)
        page.get_by_role('button', name='Маю резервний ключ', exact=True).click()
        expect(page.get_by_role('heading', name='Відновлення за резервним ключем')).to_be_visible()
        check('Ключ відновлення', 'recovery-key', secret='ключ відновлення', value=recovery_key)
        page.get_by_role('button', name='Повернутися до входу', exact=True).click()
        expect(page.get_by_role('heading', name='Вхід до акаунта')).to_be_visible()
        page.get_by_role('button', name='Забули пароль?', exact=True).click()
        field(page, 'Email').fill(email)
        page.get_by_role('button', name='Надіслати код', exact=True).click()
        check('Новий пароль', 'recover-by-code')
        expect(page.get_by_role('button', name='На початковий екран')).to_have_count(0)
        assert page.locator('.auth-form form button').last.inner_text().strip() == 'Повернутися до входу'
        field(page, 'Код підтвердження').fill(mailbox[email])
        page.get_by_role('button', name='Підтвердити код', exact=True).click()
        expect(page.locator('.bottom-nav')).to_be_visible()
        assert state(context, origin)['account']['authenticated']
        assert not errors, errors
        return {'name': name, 'viewport': options['viewport'], 'mobile': mobile,
                'checks': checks, 'recovery_link_styles': styles, 'recovery_code_completed': True,
                'page_errors': errors}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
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
                for _ in range(150):
                    if server.started:
                        break
                    time.sleep(.05)
                assert server.started
                with sync_playwright() as playwright, TemporaryDirectory(prefix='pdr-password-chrome-') as profile:
                    with playwright.chromium.launch_persistent_context(profile, executable_path=CHROME, headless=True) as chrome:
                        browser = chrome.browser
                        results = [check_context(browser, {'viewport': {'width': 1440, 'height': 1000}}, origin, mailbox, 'desktop'),
                                   check_context(browser, playwright.devices['Pixel 7'], origin, mailbox, 'mobile')]
                        report = {'passed': True, 'chrome': browser.version, 'database': DATABASE,
                                  'email_delivery': 'isolated test adapter', 'contexts': results}
                        (OUT / 'browser.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                        print(json.dumps({'passed': True, 'chrome': browser.version,
                                          'fields_checked': sum(len(result['checks']) for result in results),
                                          'contexts': [result['name'] for result in results]}))
            finally:
                server.should_exit = True
                thread.join(timeout=10)


if __name__ == '__main__':
    main()
