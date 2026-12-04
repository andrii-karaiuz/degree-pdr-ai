"""Exercise only the offline file in isolated real Chrome contexts; never call the API."""
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / 'database/review-ui/author-notes'
OUT = ROOT / 'database/generated/author-note-review/20261121/browser'
CHROME = Path('C:/Program Files/Google/Chrome/Application/chrome.exe')
KEY = 'degree:pdr:author-note-review:20261121:v1'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    data = json.loads((UI / 'data.json').read_text(encoding='utf8'))
    errors, external_requests, checked, widths = [], [], [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(CHROME), headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1000}, accept_downloads=True)
        context.route('http://**/*', lambda r: (external_requests.append(r.request.url), r.abort()))
        context.route('https://**/*', lambda r: (external_requests.append(r.request.url), r.abort()))
        page = context.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto((UI / 'index.html').as_uri())
        page.wait_for_selector('#question option')
        assert page.locator('#question option').count() == 54
        for q in data['records']:
            page.select_option('#question', str(q['id']))
            assert page.locator('#body').inner_text() == q['body']
            assert page.locator('#note').input_value() == q['proposed_note']
            assert page.locator('#rule').inner_text() == q['current_rule']
            assert page.locator('#options li').all_text_contents() == [o['body'] for o in q['options']]
            assert page.locator('#answer').inner_text() == f"№{q['official_answer']['ordinal']} — {q['official_answer']['body']}"
            assert page.locator('#sources li').count() == len(q['source_ids'])
            for img in page.locator('#images img').all():
                img.scroll_into_view_if_needed()
                img.evaluate('(img)=>img.decode()')
                assert img.evaluate('(img)=>img.naturalWidth>0 && img.naturalHeight>0')
            checked.append(q['source_key'])

        # Beginning, middle and end really contain the corresponding notes.
        for index, label in [(0, 'first'), (27, 'middle'), (53, 'last')]:
            page.select_option('#question', str(data['records'][index]['id']))
            page.locator('#note').scroll_into_view_if_needed()
            page.screenshot(path=str(OUT / f'content-{label}.png'))

        for width in [320, 390, 768, 1440]:
            page.set_viewport_size({'width': width, 'height': 1000})
            page.select_option('#question', str(next(q['id'] for q in data['records'] if q['source_key'] == '33:149')))
            page.evaluate('window.scrollTo(0,0)')
            overflow = page.evaluate('document.documentElement.scrollWidth > innerWidth')
            assert not overflow, f'Horizontal overflow at {width}px'
            assert page.locator('#note').evaluate('(el)=>el.scrollHeight<=el.clientHeight+2'), 'Note text is clipped'
            page.screenshot(path=str(OUT / f'width-{width}.png'), full_page=True)
            widths.append({'width': width, 'overflow': overflow})

        page.set_viewport_size({'width': 1440, 'height': 1000})
        a, b, c = data['records'][:3]
        page.select_option('#question', str(a['id']))
        page.click('#approve')
        page.select_option('#question', str(b['id']))
        page.click('#reject')
        page.select_option('#question', str(c['id']))
        manual = 'Мій текст із «лапками» та п’ятьма роками.\nОкремий абзац.\n'
        page.fill('#note', manual)
        page.fill('#comment', 'Перевірити після погодження')
        page.click('#approve')
        page.reload()
        assert page.locator('#note').input_value() == manual
        assert page.locator('#decision').inner_text() == 'Погоджено'
        stored = page.evaluate('(key)=>JSON.parse(localStorage.getItem(key))', KEY)
        decisions = {row['question_id']: row for row in stored['payload']['decisions']}
        assert decisions[a['id']]['status'] == 'approved'
        assert decisions[b['id']]['status'] == 'rejected'
        assert decisions[c['id']]['note_text'] == manual

        # Editing under an approved-only filter must never edit a different card.
        page.select_option('#filter', 'approved')
        page.select_option('#question', str(c['id']))
        manual += 'Уточнення після погодження.'
        page.fill('#note', manual)
        assert page.locator('#filter').input_value() == 'all'
        assert page.locator('#question').input_value() == str(c['id'])
        assert page.locator('#number').inner_text().endswith(c['source_key'])
        assert page.locator('#decision').inner_text() == 'Очікує рішення'
        page.click('#approve')

        with page.expect_download() as download:
            page.click('#export')
        exported = OUT / 'test-decisions.json'
        download.value.save_as(exported)
        envelope = json.loads(exported.read_text(encoding='utf8'))
        assert envelope['payload']['published'] is False
        assert envelope['payload']['purpose'] == 'editorial_review_only'
        context2 = browser.new_context(viewport={'width': 390, 'height': 844})
        other = context2.new_page()
        other.goto((UI / 'index.html').as_uri())
        other.set_input_files('#file', str(exported))
        other.wait_for_function("document.getElementById('message').textContent === 'Рішення імпортовано.'")
        assert other.locator('#note').input_value() == manual
        restored = other.evaluate('(key)=>JSON.parse(localStorage.getItem(key))', KEY)
        assert restored['payload']['decisions'] == envelope['payload']['decisions']

        # Corrupt export: no partial replacement of editor decisions.
        tampered = json.loads(exported.read_text(encoding='utf8'))
        tampered['payload']['decisions'][0]['note_text'] = 'Підмінений текст'
        bad = OUT / 'test-tampered.json'
        bad.write_text(json.dumps(tampered, ensure_ascii=False), encoding='utf8')
        before = other.evaluate('(key)=>localStorage.getItem(key)', KEY)
        other.set_input_files('#file', str(bad))
        other.wait_for_function("document.getElementById('message').textContent.startsWith('Імпорт відхилено')")
        assert other.evaluate('(key)=>localStorage.getItem(key)', KEY) == before
        assert not errors, errors
        assert not external_requests, external_requests
        context2.close()
        context.close()
        browser.close()

    report = {'browser': str(CHROME), 'protocol': 'file://', 'isolated_contexts': 2,
              'checked_cards': len(checked), 'source_keys': checked, 'widths': widths,
              'all_images_loaded': True, 'decision_reload': True, 'manual_edits_preserved': True,
              'json_round_trip': True, 'tampered_import_rejected_atomically': True,
              'edit_approved_under_filter': True, 'external_requests': external_requests,
              'page_errors': errors, 'database_access': False, 'published': False}
    (OUT / 'results.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
