"""Real chapter-1 originals, exact bindings, desktop/mobile viewer and reading state."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'database/generated/theory-illustrations/section-1/browser-validation'


def run(base):
    OUT.mkdir(exist_ok=True)
    (OUT / 'report.json').write_text(json.dumps({'passed':False,'status':'running','base_url':base}),encoding='utf8')
    registry = json.loads((ROOT / 'docs/illustrations/section-1/registry.json').read_text(encoding='utf8'))
    originals = {row['source_url']: row for row in registry['items'] if row['status'] == 'approved'}
    checks, errors, external_images, checked_images = [], [], [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe', headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1000}, has_touch=True)
        context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        page = context.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('request', lambda r: external_images.append(r.url) if r.resource_type == 'image' and ('green-way.com.ua' in r.url or 'wikimedia.org' in r.url) else None)

        def api(path):
            response = page.request.get(base + path)
            assert response.status == 200, (path, response.status)
            return response.json()

        try:
            page.goto(base + '/#theory/section/1/n1288')
            expect(page.locator('[data-screen="theory-section"]')).to_be_visible()
            document = api('/api/theory/sections/1')
            blocks = document['section']['blocks']
            images = [image for block in blocks for image in block['illustrations']]
            assert len(images) == 173 and all(image['status'] == 'approved' and image['url'] for image in images)
            assert len({image['source_url'] for image in images}) == 173
            assert len([b for b in blocks if b['illustrations']]) == 93
            assert 'local_path' not in json.dumps(images)
            expect(page.locator('.rule-illustration-open img')).to_have_count(173)
            expect(page.locator('.rule-illustration-sources')).to_have_count(0)
            for block in blocks:
                article = page.locator('#rule-' + block['locator'])
                if block['kind'] not in ('editorial', 'group', 'table'):
                    expect(article.locator(':scope > p')).to_have_text(block['body'])
                expected = [image['id'] for image in block['illustrations']]
                actual = article.locator('.rule-illustration').evaluate_all('(nodes)=>nodes.map(n=>Number(n.dataset.illustrationId))')
                assert actual == expected, block['locator']
                for image in block['illustrations']:
                    row = originals[image['source_url']]
                    assert row['locator'] == block['locator']
                    assert row['body_sha256'] == hashlib.sha256(block['body'].encode()).hexdigest()
            checks.append('173_unique_inline_images_bound_to_93_exact_unchanged_rule_blocks')

            for index, image in enumerate(images, 1):
                row = originals[image['source_url']]
                response = page.request.get(base + image['url'])
                assert response.status == 200 and hashlib.sha256(response.body()).hexdigest() == row['sha256']
                cached = page.request.get(base + image['url'], headers={'If-None-Match': response.headers['etag']})
                assert cached.status == 304 and not cached.body()
                assert 'must-revalidate' in cached.headers['cache-control']
                figure = page.locator(f'[data-illustration-id="{image["id"]}"]')
                button = figure.locator('button')
                button.scroll_into_view_if_needed()
                img = button.locator('img')
                expect(img).to_have_js_property('complete', True)
                assert img.evaluate('(i)=>[i.naturalWidth,i.naturalHeight]') == [image['width'], image['height']]
                rect = img.bounding_box()
                assert abs(rect['width'] / rect['height'] - image['width'] / image['height']) < .02
                button.click()
                dialog = page.get_by_role('dialog', name=image['title'], exact=True)
                expect(dialog).to_be_visible()
                expect(dialog.locator('img')).to_have_js_property('complete', True)
                assert dialog.locator('img').evaluate('(i)=>i.naturalWidth') == image['width']
                page.get_by_role('button', name='Збільшити ілюстрацію', exact=True).click()
                expect(page.get_by_role('button', name='Скинути масштаб')).to_have_text('150%')
                page.keyboard.press('Escape')
                expect(dialog).not_to_be_visible()
                expect(button).to_be_focused()
                checked_images.append({'id': image['id'], 'locator': row['locator'], 'size': [image['width'], image['height']], 'sha256_matches': True})
                if index % 20 == 0:
                    print(f'Browser decoded and opened {index}/173 originals', flush=True)
            checks.append('all_173_originals_decode_match_sha_dimensions_aspect_and_open_in_fullscreen')
            checks.append('all_173_endpoints_support_revalidation_without_redownloading')

            road = page.locator('#rule-n1288 .rule-illustration-open').first
            for width, height in [(320,780), (390,844), (768,1024), (1440,1000), (844,390)]:
                page.set_viewport_size({'width': width, 'height': height})
                road.scroll_into_view_if_needed()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), width
                page.screenshot(path=str(OUT / f'reader-integrated-{width}.png'))
                before = page.evaluate('scrollY')
                road.click()
                dialog = page.get_by_role('dialog')
                expect(dialog).to_be_visible()
                box = dialog.bounding_box()
                assert abs(box['width'] - width) < 2 and abs(box['height'] - height) < 2
                expect(page.locator('body')).to_have_css('overflow', 'hidden')
                page.keyboard.press('+')
                expect(page.get_by_role('button', name='Скинути масштаб')).to_have_text('150%')
                for _ in range(5):
                    page.get_by_role('button', name='Збільшити ілюстрацію', exact=True).click()
                expect(page.get_by_role('button', name='Скинути масштаб')).to_have_text('400%')
                expect(page.get_by_role('button', name='Збільшити ілюстрацію', exact=True)).to_be_disabled()
                frame = page.locator('.illustration-viewport')
                assert frame.evaluate('(e)=>e.scrollWidth>e.clientWidth')
                frame_box = frame.bounding_box()
                page.mouse.move(frame_box['x'] + 200, frame_box['y'] + 80)
                page.mouse.down()
                page.mouse.move(frame_box['x'] + 80, frame_box['y'] + 30, steps=4)
                page.mouse.up()
                assert frame.evaluate('(e)=>e.scrollLeft') > 0
                page.keyboard.press('0')
                expect(page.get_by_role('button', name='Скинути масштаб')).to_have_text('100%')
                frame.hover()
                page.mouse.wheel(0, -100)
                expect(page.get_by_role('button', name='Скинути масштаб')).to_have_text('125%')
                page.screenshot(path=str(OUT / f'fullscreen-integrated-{width}.png'))
                page.get_by_role('button', name='Закрити ілюстрацію', exact=True).click()
                assert abs(page.evaluate('scrollY') - before) < 2
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            checks.append('fullscreen_keyboard_wheel_zoom_limits_drag_focus_and_reader_position_at_320_390_768_1440_landscape')

            # Real Chromium touch events through CDP, not a synthetic JS event.
            page.set_viewport_size({'width': 390, 'height': 844})
            road.scroll_into_view_if_needed()
            road.click()
            frame = page.locator('.illustration-viewport')
            box = frame.bounding_box()
            cdp = context.new_cdp_session(page)
            y = box['y'] + min(250, box['height']/2)
            def touches(kind, coordinates):
                cdp.send('Input.dispatchTouchEvent', {'type': kind, 'touchPoints': [
                    {'x': x, 'y': y, 'id': index + 1} for index, x in enumerate(coordinates)]})
            touches('touchStart', [140, 240])
            touches('touchMove', [90, 290])
            touches('touchEnd', [])
            expect(page.get_by_role('button', name='Скинути масштаб')).to_have_text('200%')
            image_box=page.get_by_role('dialog').locator('img').bounding_box()
            # Wide artwork remains centered in the visible viewport after pinch,
            # rather than centered in an oversized blank scrolling canvas.
            assert image_box['y'] < box['y'] + box['height']/2 < image_box['y'] + image_box['height']
            touches('touchStart', [260])
            touches('touchMove', [120])
            touches('touchEnd', [])
            assert frame.evaluate('(e)=>e.scrollLeft') > 0
            page.screenshot(path=str(OUT / 'touch-pinch-pan-390.png'))
            page.keyboard.press('Escape')
            checks.append('real_chromium_touch_pinch_and_one_finger_pan')

            # Use this test browser's new anonymous profile only.
            bookmark = page.get_by_role('button', name='Зберегти пункт n1288', exact=True)
            bookmark.click()
            expect(page.get_by_role('button', name='Прибрати закладку n1288', exact=True)).to_have_attribute('aria-pressed', 'true')
            page.get_by_role('combobox', name='Розмір шрифту').select_option('24')
            expect(page.locator('.theory-blocks')).to_have_css('font-size', '24px')
            target = page.locator('#rule-n1352')
            target.scroll_into_view_if_needed()
            page.wait_for_timeout(1600)
            saved = api('/api/theory/state')
            assert any(b['locator'] == 'n1288' for b in saved['bookmarks']) and saved['font_size'] == 24
            assert saved['progress']['section_number'] == 1
            target.locator('.rule-illustration-open').first.click()
            page.get_by_role('button', name='Збільшити ілюстрацію', exact=True).click()
            page.wait_for_timeout(800)
            assert api('/api/theory/state') == saved
            page.keyboard.press('Escape')
            locator = saved['progress']['locator']
            page.goto(base + '/#theory/read')
            page.get_by_role('button', name='Продовжити читання · розділ 1', exact=True).click()
            expect(page.locator('[data-screen="theory-section"]')).to_be_visible()
            assert locator in page.url
            page.reload()
            expect(page.locator('.rule-illustration-open img')).to_have_count(173)
            expect(page.get_by_role('combobox', name='Розмір шрифту')).to_have_value('24')
            expect(page.get_by_role('button', name='Прибрати закладку n1288', exact=True)).to_have_attribute('aria-pressed', 'true')
            checks.append('bookmarks_font_reading_progress_resume_and_reload_survive_image_viewer')
            page.goto(base + '/#theory/section/34')
            expect(page.locator('[data-screen="theory-section"]')).to_be_visible()
            markings=json.loads((ROOT/'database/generated/theory-illustrations/section-34/summary.json').read_text(encoding='utf8'))
            expect(page.locator('.rule-illustration-open img')).to_have_count(markings['integrated'])
            checks.append('chapter_34_completed_with_exact_catalog_count')
            assert not external_images, external_images
            assert not errors, errors
        finally:
            browser.close()
    report = {'passed': True, 'base_url': base, 'checks': checks, 'images_checked': len(checked_images),
              'images': checked_images, 'page_errors': errors, 'remote_artwork_requests': external_images,
              'checked_at': datetime.now(timezone.utc).isoformat()}
    (OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print(json.dumps({key: value for key, value in report.items() if key != 'images'}, ensure_ascii=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--base-url', default='http://127.0.0.1:5173')
    try:
        run(parser.parse_args().base_url.rstrip('/'))
    except Exception as error:
        detail=str(error).split('Aria snapshot:')[0]
        (OUT / 'report.json').write_text(json.dumps({'passed':False,'error':detail,'checked_at':datetime.now(timezone.utc).isoformat()},ensure_ascii=False,indent=2),encoding='utf8')
        print(detail[:2500])
        raise SystemExit(1)
