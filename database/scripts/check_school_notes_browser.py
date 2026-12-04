"""Real Chrome against the dedicated test API only; no production learner data."""
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'database/scripts'))
from author_note_publication import load_bundle, OUT, write
from author_notes_isolated import DATABASE

BASE = 'http://127.0.0.1:5191'
CATEGORIES = ['A', 'A1', 'B', 'B1', 'BE', 'C', 'C1', 'CE', 'C1E', 'D', 'D1', 'DE', 'D1E', 'T']


def main():
    bundle = load_bundle();decisions = {row['source_key']: row for row in bundle['decisions']}
    folder = OUT / 'browser';folder.mkdir(parents=True, exist_ok=True)
    report = {'passed': False, 'database': DATABASE, 'isolated_profile': True,
              'decision_file_sha256': bundle['decision_file_sha256'], 'questions': [],
              'production_requests': [], 'page_errors': [], 'widths': [320, 390, 768, 1440]}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe', headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1000})
        context.add_init_script("if(window===window.top)sessionStorage.setItem('pdr:splash:seen','1')")
        # Reject any accidental API request to the user's running application.
        def protect_api(route):
            target = urlsplit(route.request.url)
            if target.hostname != '127.0.0.1' or target.port != 5191:
                report['production_requests'].append(route.request.url);route.abort()
            else:route.continue_()
        context.route('**/api/**', protect_api)
        session = context.request.get(BASE + '/api/session');assert session.ok, session.text()
        token = session.json()['csrf_token']
        result = context.request.patch(BASE + '/api/me/preferences', headers={'X-CSRF-Token': token}, data={
            'categories': CATEGORIES, 'auto_advance': False, 'color_scheme': 'light'})
        assert result.ok, result.text()
        page = context.new_page();expect.set_options(timeout=15000)
        page.on('pageerror', lambda error: report['page_errors'].append(str(error)))
        for key in ['4:14', '12:4', '33:149', '54:14', '55:4']:
            page.goto(BASE + '/#question/' + key)
            expect(page.locator('[data-screen="quiz"]')).to_be_visible()
            toggle = page.get_by_role('button', name='Пояснення', exact=True)
            expect(toggle).to_be_disabled()
            assert page.locator('.author-note').count() == 0
            for image in page.locator('.question-images img').all():image.evaluate('(img)=>img.decode()')
            with page.expect_response(lambda response: '/api/answers' in response.url and response.request.method == 'POST'):
                page.locator('.answer-option').first.click()
            expect(toggle).to_be_enabled()
            with page.expect_response(lambda response: response.url.endswith('/explanation')) as payload:
                toggle.click()
            assert payload.value.json()['author_note']['text'] == decisions[key]['note_text']
            note = page.get_by_role('complementary', name='Примітка автошколи')
            expect(note).to_be_visible()
            assert note.locator('p').count() >= 1
            assert '\n\n'.join(note.locator('p').all_text_contents()) == decisions[key]['note_text']
            assert note.locator('details,summary,strong,b,blockquote').count() == 0
            assert note.locator('a').count() == 1
            assert note.locator('a').get_attribute('href').startswith('https://')
            assert note.locator('p').first.evaluate('(el)=>getComputedStyle(el).fontWeight') == '400'
            # The card follows the main explanation within the same panel.
            assert note.evaluate('(el)=>!!el.previousElementSibling')
            for width in report['widths']:
                page.set_viewport_size({'width': width, 'height': 1000})
                note.scroll_into_view_if_needed()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1'), (key, width)
                rect = note.bounding_box();assert rect and rect['x'] >= 0 and rect['x'] + rect['width'] <= width+1
                page.screenshot(path=str(folder / (key.replace(':', '-') + '-' + str(width) + '.png')))
            report['questions'].append({'source_key': key, 'exact_note_text': True, 'after_answer_only': True,
                                        'plain_text': True, 'source_link': True, 'expanded': True})

        for key in ['16.2:101', '50:1']:
            page.goto(BASE + '/#question/' + key)
            expect(page.locator('[data-screen="quiz"]')).to_be_visible()
            with page.expect_response(lambda response: '/api/answers' in response.url and response.request.method == 'POST'):
                page.locator('.answer-option').first.click()
            toggle = page.get_by_role('button', name='Пояснення', exact=True);expect(toggle).to_be_enabled()
            with page.expect_response(lambda response: response.url.endswith('/explanation')) as payload:toggle.click()
            assert 'author_note' not in payload.value.json()
            assert page.locator('.author-note').count() == 0

        assert not report['production_requests'] and not report['page_errors'], report
        report.update(passed=True, chrome=browser.version, rejected_notes_absent=True)
        context.close();browser.close()
    write(folder / 'results.json', report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':main()
