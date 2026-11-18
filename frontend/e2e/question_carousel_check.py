"""Real Chrome geometry checks using actual Quiz/ExamPage and synthetic sessions.

All API traffic is fulfilled in the browser; nothing reaches PostgreSQL.
Run Vite from frontend on port 5199 with API_PROXY_TARGET=http://127.0.0.1:9.
"""
import json
import sys
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'database/generated/question-carousel-20261118'
BASE = 'http://127.0.0.1:5199'
MODES = ['topic', 'random', 'search', 'difficult', 'author', 'saved', 'mistakes', 'exam']


def exam_fixture():
    return {
        'id': 'carousel-exam-preview', 'mode': 'exam', 'run_type': 'standard',
        'category_codes': ['B'], 'selection_filter': 'all',
        'started_at': '2026-11-18T12:00:00Z', 'finished_at': None,
        'questions': [{'id': i, 'topic_id': 0, 'source_key': f'fixture:{i}',
                       'body': f'Навігаційна перевірка {i}', 'images': [],
                       'options': [{'ordinal': 1, 'body': 'Тестовий варіант'},
                                   {'ordinal': 2, 'body': 'Інший варіант'}]}
                      for i in range(1, 21)], 'answers': [],
        'exam': {'run_id': 'carousel-exam-preview', 'category_code': 'B',
                 'deadline_at': '2026-11-18T12:20:00Z',
                 'server_now': '2026-11-18T12:00:00Z', 'remaining_seconds': 1200,
                 'status': 'active', 'finish_reason': None, 'ended_at': None,
                 'correct_count': 0, 'incorrect_count': 0, 'unanswered_count': 20,
                 'elapsed_seconds': 0, 'mapping_version': 'synthetic-ui-fixture',
                 'official_classifier_verified': False},
    }


GEOMETRY = """() => {
  const r = document.querySelector('.question-carousel');
  const b = r.querySelector('[aria-current="step"]');
  const ideal = Math.max(0, Math.min(r.scrollWidth-r.clientWidth, b.offsetLeft+b.offsetWidth/2-r.clientWidth/2));
  return {number:Number(b.firstChild.textContent), scroll:r.scrollLeft, ideal,
    width:r.clientWidth, maximum:r.scrollWidth-r.clientWidth,
    height:r.getBoundingClientRect().height, pageHeight:document.documentElement.scrollHeight};
}"""


def settled(page):
    page.wait_for_function("""() => {
      const r=document.querySelector('.question-carousel'), b=r?.querySelector('[aria-current="step"]');
      if(!b)return false;
      const target=Math.max(0,Math.min(r.scrollWidth-r.clientWidth,b.offsetLeft+b.offsetWidth/2-r.clientWidth/2));
      return Math.abs(r.scrollLeft-target)<2;
    }""", timeout=5000)
    # Catch a late scroll-snap or duplicate centring after the smooth scroll ends.
    page.wait_for_timeout(140)
    g = page.evaluate(GEOMETRY)
    assert abs(g['scroll'] - g['ideal']) < 2, g
    return g


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {'passed': False, 'checks': [], 'page_errors': [], 'unexpected_api': [],
              'production_requests': [], 'database_writes': 0}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe', headless=True)
        for width in [320, 390, 768, 1440]:
            for mode in MODES:
                ctx = browser.new_context(viewport={'width': width, 'height': 1000})
                record = exam_fixture()

                def api(route):
                    path = urlparse(route.request.url).path
                    values = {'/api/session': {'csrf_token': 'isolated-carousel-preview'},
                              '/api/exams/current': record,
                              '/api/exams/carousel-exam-preview': record,
                              '/api/exams/options': {'categories': [], 'notice': ''},
                              '/api/exams/history': []}
                    if path not in values or route.request.method != 'GET':
                        report['unexpected_api'].append([route.request.method, path])
                        route.fulfill(status=500, json={'detail': 'Unexpected API blocked'})
                    else:
                        route.fulfill(json=values[path])

                ctx.route('**/api/**', api)
                page = ctx.new_page()
                page.on('pageerror', lambda error: report['page_errors'].append(str(error)))
                page.on('request', lambda req: report['production_requests'].append(req.url)
                        if ':8000/' in req.url or ':5173/' in req.url else None)
                page.goto(f'{BASE}/e2e/question-carousel.html?mode={mode}&auto=1')
                rail = page.get_by_role('navigation', name='Номери запитань')
                expect(rail).to_be_visible()
                first = settled(page)
                assert first['scroll'] == 0, first
                page.evaluate("""() => {
                  const r=document.querySelector('.question-carousel');
                  window.carouselScrolls=[];
                  const scroll=r.scrollTo.bind(r);
                  r.scrollTo=(options)=>{window.carouselScrolls.push(options);scroll(options);};
                }""")
                positions = [1, 8, 13, 20, 13, 5]
                if mode != 'exam':
                    positions += [50, 99, 100]
                observations = []
                for number in positions:
                    before = page.evaluate('carouselScrolls.length')
                    page.get_by_role('button', name=f'Перейти до запитання {number}', exact=True).click()
                    g = settled(page)
                    assert g['number'] == number and g['height'] == first['height'], g
                    assert g['pageHeight'] == first['pageHeight'], g
                    assert page.evaluate('carouselScrolls.length') - before <= 1
                    observations.append(g)
                    if number == 13 and len(observations) == 3 and mode == 'difficult':
                        page.screenshot(path=str(OUT / f'primary-13-{width}.png'))

                # Sequential Next, keyboard previous and automatic advance all
                # update the same controlled index in the production components.
                page.get_by_role('button', name='Перейти до запитання 12', exact=True).click()
                settled(page)
                page.get_by_role('button', name='Далі', exact=True).click()
                assert settled(page)['number'] == 13
                page.get_by_role('button', name='Перейти до запитання 13', exact=True).press('ArrowLeft')
                assert settled(page)['number'] == 12
                if mode == 'exam':
                    page.get_by_role('button', name='Попереднє', exact=True).click()
                    assert settled(page)['number'] == 11
                    assert not page.locator('.answer-option.correct').count()
                else:
                    page.locator('.answer-option').first.click()
                    expect(page.locator('.carousel-number.current')).to_have_attribute('aria-label', 'Перейти до запитання 13')
                    assert settled(page)['number'] == 13

                # A real horizontal wheel scroll is not undone by the component.
                rail.hover()
                page.mouse.wheel(300, 0)
                page.wait_for_timeout(600)
                manual = page.evaluate("({left:document.querySelector('.question-carousel').scrollLeft,calls:carouselScrolls.length})")
                page.wait_for_timeout(400)
                assert page.evaluate('carouselScrolls.length') == manual['calls']
                assert abs(page.locator('.question-carousel').evaluate('(r)=>r.scrollLeft') - manual['left']) < 2
                visible_number = rail.evaluate("""r => {
                  const centre=r.scrollLeft+r.clientWidth/2;
                  return [...r.querySelectorAll('button')].reduce((best,b)=>Math.abs(b.offsetLeft+b.offsetWidth/2-centre)<Math.abs(best.offsetLeft+best.offsetWidth/2-centre)?b:best).firstChild.textContent;
                }""")
                page.get_by_role('button', name=f'Перейти до запитання {visible_number}', exact=True).click()
                assert settled(page)['number'] == int(visible_number)
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                report['checks'].append({'width': width, 'mode': mode, 'positions': observations,
                                         'next_previous': True, 'auto_advance': mode != 'exam',
                                         'manual_scroll': True, 'passed': True})
                print(width, mode, 'PASS', flush=True)
                ctx.close()
        browser.close()
    assert not report['page_errors'] and not report['unexpected_api'] and not report['production_requests'], report
    report['passed'] = True
    (OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print('All', len(report['checks']), 'Chrome scenarios passed; database writes: 0')


def touch_checks():
    """Additional mobile gestures and rapid navigation, without any backend."""
    OUT.mkdir(parents=True, exist_ok=True)
    report = {'passed': False, 'checks': [], 'unexpected_api': [], 'database_writes': 0}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe', headless=True)
        for width in [320, 390]:
            ctx = browser.new_context(viewport={'width': width, 'height': 1000}, is_mobile=True, has_touch=True)

            def block(route):
                report['unexpected_api'].append(route.request.url)
                route.fulfill(status=500, json={'detail': 'API blocked'})

            ctx.route('**/api/**', block)
            page = ctx.new_page()
            page.goto(f'{BASE}/e2e/question-carousel.html?mode=difficult')
            page.get_by_role('button', name='Перейти до запитання 1', exact=True).click()
            for _ in range(12):
                page.keyboard.press('ArrowRight')
            assert settled(page)['number'] == 13
            rail = page.get_by_role('navigation', name='Номери запитань')
            before = page.evaluate(GEOMETRY)
            page.evaluate("""() => {
              const r=document.querySelector('.question-carousel'), original=r.scrollTo.bind(r);
              window.autoCalls=0; r.scrollTo=options=>{window.autoCalls++;original(options);};
            }""")
            box = rail.bounding_box()
            cdp = ctx.new_cdp_session(page)
            start = box['x'] + box['width'] * .85
            end = box['x'] + box['width'] * .15
            y = box['y'] + 25
            cdp.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [{'x': start, 'y': y}]})
            for step in range(1, 11):
                cdp.send('Input.dispatchTouchEvent', {'type': 'touchMove', 'touchPoints': [{'x': start + (end-start)*step/10, 'y': y}]})
                page.wait_for_timeout(25)
            cdp.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
            page.wait_for_timeout(800)
            after = page.evaluate(GEOMETRY)
            assert after['scroll'] > before['scroll'] + 50, (before, after)
            assert page.evaluate('autoCalls') == 0
            page.wait_for_timeout(300)
            assert abs(page.evaluate(GEOMETRY)['scroll']-after['scroll']) < 2
            visible = rail.evaluate("""r => {
              const centre=r.scrollLeft+r.clientWidth/2;
              const b=[...r.querySelectorAll('button')].reduce((a,b)=>Math.abs(b.offsetLeft+b.offsetWidth/2-centre)<Math.abs(a.offsetLeft+a.offsetWidth/2-centre)?b:a);
              const box=b.getBoundingClientRect();return {number:Number(b.firstChild.textContent),x:box.x+box.width/2,y:box.y+box.height/2};
            }""")
            page.touchscreen.tap(visible['x'], visible['y'])
            assert settled(page)['number'] == visible['number']
            report['checks'].append({'width': width, 'rapid_navigation_to_13': True, 'touch_scroll': True, 'touch_select': True, 'passed': True})
            print(width, 'touch/rapid navigation PASS', flush=True)
            ctx.close()
        browser.close()
    assert not report['unexpected_api'], report
    report['passed'] = True
    (OUT / 'touch-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')


if __name__ == '__main__':
    touch_checks() if '--touch-only' in sys.argv else main()
