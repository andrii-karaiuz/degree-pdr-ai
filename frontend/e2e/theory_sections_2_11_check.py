"""Original artwork, exact paragraph placement and existing reader/viewer, chapters 2–11."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import traceback
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'database/generated/theory-illustrations/sections-2-11/browser-validation'


def run(base,first=2,last=11):
    OUT.mkdir(parents=True, exist_ok=True)
    checks, sections, errors, remote = [], [], [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe', headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1000}, has_touch=True)
        context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        page = context.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('request', lambda r: remote.append(r.url) if r.resource_type == 'image' and 'green-way.com.ua' in r.url else None)

        def api(path):
            response = page.request.get(base + path)
            assert response.status == 200, (path, response.status)
            return response.json()

        try:
            for section in range(first, last+1):
                folder = ROOT / f'database/generated/theory-illustrations/section-{section}'
                catalog = json.loads((folder / 'catalog.json').read_text(encoding='utf8'))
                summary = json.loads((folder / 'summary.json').read_text(encoding='utf8'))
                originals = {(r['locator'], r['source_url']): r for r in catalog['items'] if r['status'] == 'approved'}
                page.goto(base + f'/#theory/section/{section}')
                expect(page.locator('[data-screen="theory-section"]')).to_be_visible()
                document = api(f'/api/theory/sections/{section}')
                blocks = document['section']['blocks']
                images = [(block, image) for block in blocks for image in block['illustrations']]
                assert len(images) == summary['integrated']
                expect(page.locator('.rule-illustration-open img')).to_have_count(len(images))
                expect(page.locator('.rule-illustration-sources')).to_have_count(0)
                vectors = []
                for block in blocks:
                    article = page.locator('#rule-' + block['locator'])
                    if block['kind'] not in ('editorial', 'group', 'table'):
                        expect(article.locator(':scope > p')).to_have_text(block['body'])
                    expected = [image['id'] for image in block['illustrations']]
                    actual = article.locator('.rule-illustration').evaluate_all('(nodes)=>nodes.map(n=>Number(n.dataset.illustrationId))')
                    assert actual == expected, (section, block['locator'])
                for block, image in images:
                    row = originals[(block['locator'], image['source_url'])]
                    assert row['body_sha256'] == hashlib.sha256(block['body'].encode()).hexdigest()
                    assert row['point_code'] == image['point_code']
                    response = page.request.get(base + image['url'])
                    assert response.status == 200 and hashlib.sha256(response.body()).hexdigest() == row['sha256']
                    cached = page.request.get(base + image['url'], headers={'If-None-Match': response.headers['etag']})
                    assert cached.status == 304 and not cached.body()
                    figure = page.locator(f'[data-illustration-id="{image["id"]}"]')
                    figure.scroll_into_view_if_needed()
                    img = figure.locator('img')
                    expect(img).to_have_js_property('complete', True)
                    natural = img.evaluate('(i)=>[i.naturalWidth,i.naturalHeight]')
                    assert min(natural) > 0
                    if not row['local_path'].endswith('.svg'):
                        assert natural == [image['width'], image['height']]
                    rect = img.bounding_box()
                    assert abs(rect['width'] / rect['height'] - image['width'] / image['height']) < .02
                    if row['local_path'].endswith('.svg'):
                        vectors.append(image['id'])
                        figure.screenshot(path=str(OUT / f'vector-{image["id"]}.png'))
                # Every section, each requested viewport: full-screen fit, zoom, drag and return to reading.
                example = max((image for _, image in images),key=lambda image:image['width'])
                opener = page.locator(f'[data-illustration-id="{example["id"]}"] button')
                for width, height in [(320, 780), (390, 844), (768, 1024), (1440, 1000)]:
                    page.set_viewport_size({'width': width, 'height': height})
                    opener.scroll_into_view_if_needed()
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), (section, width)
                    page.screenshot(path=str(OUT / f'section-{section}-reader-{width}.png'))
                    # Capture the real activation position: Playwright may scroll
                    # a button into view before dispatching the pointer event.
                    opener.evaluate('(el)=>el.addEventListener("pointerdown",()=>{window.__readerBeforeOpen=scrollY},{once:true})')
                    opener.click()
                    before = page.evaluate('window.__readerBeforeOpen')
                    dialog = page.get_by_role('dialog')
                    expect(dialog).to_be_visible()
                    opened_scroll=page.evaluate('scrollY')
                    box = dialog.bounding_box()
                    assert abs(box['width'] - width) < 2 and abs(box['height'] - height) < 2
                    for _ in range(6):
                        page.get_by_role('button', name='Збільшити ілюстрацію', exact=True).click()
                    expect(page.get_by_role('button', name='Скинути масштаб')).to_have_text('400%')
                    expect(page.get_by_role('button', name='Збільшити ілюстрацію', exact=True)).to_be_disabled()
                    frame = page.locator('.illustration-viewport')
                    if frame.evaluate('(e)=>e.scrollWidth>e.clientWidth'):
                        box = frame.bounding_box()
                        page.mouse.move(box['x'] + 220, box['y'] + 100)
                        page.mouse.down()
                        page.mouse.move(box['x'] + 60, box['y'] + 30, steps=4)
                        page.mouse.up()
                        assert frame.evaluate('(e)=>e.scrollLeft') > 0
                    else:
                        assert example['width']*4<=width
                    page.keyboard.press('0')
                    expect(page.get_by_role('button', name='Скинути масштаб')).to_have_text('100%')
                    frame.hover()
                    page.mouse.wheel(0, -100)
                    expect(page.get_by_role('button', name='Скинути масштаб')).to_have_text('125%')
                    page.screenshot(path=str(OUT / f'section-{section}-fullscreen-{width}.png'))
                    page.keyboard.press('Escape')
                    expect(dialog).not_to_be_visible()
                    expect(opener).to_be_focused()
                    assert abs(page.evaluate('scrollY') - before) < 2, (section,width,before,opened_scroll,page.evaluate('scrollY'))
                sections.append({'section': section, 'passed': True, 'images_decoded': len(images), 'blocks': summary['text_blocks'], 'vector_images': vectors, 'widths': [320,390,768,1440]})
                print(f'Browser section {section}: {len(images)} originals, exact paragraphs, 4 widths, fullscreen/zoom/pan passed', flush=True)

            # Actual Chromium touch input, same existing viewer on mobile.
            page.set_viewport_size({'width': 390, 'height': 844})
            opener.scroll_into_view_if_needed()
            opener.click()
            frame = page.locator('.illustration-viewport')
            box = frame.bounding_box()
            cdp = context.new_cdp_session(page)
            y = box['y'] + min(250, box['height'] / 2)
            def touch(kind, xs):
                cdp.send('Input.dispatchTouchEvent', {'type': kind, 'touchPoints': [{'x': x,'y': y,'id': i+1} for i,x in enumerate(xs)]})
            touch('touchStart', [140,240]);touch('touchMove', [90,290]);touch('touchEnd', [])
            expect(page.get_by_role('button', name='Скинути масштаб')).to_have_text('200%')
            touch('touchStart', [260]);touch('touchMove', [120]);touch('touchEnd', [])
            assert frame.evaluate('(e)=>e.scrollLeft') > 0
            page.screenshot(path=str(OUT / 'touch-pinch-pan-390.png'))
            page.keyboard.press('Escape')
            checks.append('real_chromium_touch_pinch_and_one_finger_pan')

            # Only this browser's fresh anonymous profile is modified.
            locator = images[0][0]['locator']
            page.get_by_role('button', name=f'Зберегти пункт {locator}', exact=True).click()
            expect(page.get_by_role('button', name=f'Прибрати закладку {locator}', exact=True)).to_have_attribute('aria-pressed', 'true')
            page.get_by_role('combobox', name='Розмір шрифту').select_option('24')
            opener.scroll_into_view_if_needed()
            page.wait_for_timeout(1700)
            saved = api('/api/theory/state')
            assert any(b['locator'] == locator for b in saved['bookmarks']) and saved['font_size'] == 24
            assert saved['progress']['section_number'] == last
            opener.click()
            page.get_by_role('button', name='Збільшити ілюстрацію', exact=True).click()
            page.wait_for_timeout(900)
            assert api('/api/theory/state') == saved
            page.keyboard.press('Escape')
            page.goto(base + '/#theory/read')
            page.get_by_role('button', name=f'Продовжити читання · розділ {last}', exact=True).click()
            expect(page.locator('[data-screen="theory-section"]')).to_be_visible()
            assert saved['progress']['locator'] in page.url
            page.reload()
            expect(page.locator('.rule-illustration-open img')).to_have_count(len(images))
            expect(page.get_by_role('combobox', name='Розмір шрифту')).to_have_value('24')
            expect(page.get_by_role('button', name=f'Прибрати закладку {locator}', exact=True)).to_have_attribute('aria-pressed', 'true')
            checks.append('bookmarks_font_progress_resume_reload_and_viewer_state_preserved')
            page.goto(base + '/#theory/section/34')
            expect(page.locator('[data-screen="theory-section"]')).to_be_visible()
            markings=json.loads((ROOT/'database/generated/theory-illustrations/section-34/summary.json').read_text(encoding='utf8'))
            expect(page.locator('.rule-illustration-open img')).to_have_count(markings['integrated'])
            checks.append('section_34_completed_with_exact_catalog_count')
            assert not remote, remote
            assert not errors, errors
        finally:
            browser.close()
    report = {'passed':True,'sections':sections,'images_checked':sum(s['images_decoded'] for s in sections),'checks':checks,'page_errors':errors,'remote_artwork_requests':remote,'checked_at':datetime.now(timezone.utc).isoformat()}
    (OUT / 'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps(report,ensure_ascii=True),flush=True)


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--base-url',default='http://127.0.0.1:5173')
    parser.add_argument('--first-section',type=int,default=2)
    parser.add_argument('--last-section',type=int,default=11)
    args=parser.parse_args()
    if not 2<=args.first_section<=args.last_section<=34:parser.error('Expected sections 2–34')
    slug='sections-34' if args.first_section==args.last_section==34 else f'sections-{args.first_section}-{args.last_section}'
    OUT=ROOT/f'database/generated/theory-illustrations/{slug}/browser-validation'
    try:run(args.base_url.rstrip('/'),args.first_section,args.last_section)
    except Exception as error:
        detail=traceback.format_exc().split('Aria snapshot:')[0]
        OUT.mkdir(parents=True,exist_ok=True)
        (OUT/'report.json').write_text(json.dumps({'passed':False,'error':detail},ensure_ascii=False,indent=2),encoding='utf8')
        print(detail[:2500],flush=True)
        raise SystemExit(1)
