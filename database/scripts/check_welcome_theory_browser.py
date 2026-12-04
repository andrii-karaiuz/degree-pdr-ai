"""Chrome UI checks using read-only theory snapshots; no database writes or real accounts."""
import json
import sys
import time
from base64 import b64decode
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from author_notes_isolated import connect
from backend.app.theory import TheoryStore
from backend.app.theory_illustrations import TheoryImageStore

OUT = ROOT / 'database/generated/welcome-theory-fixes'
CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe'


class ReadOnlyPool:
    @contextmanager
    def connection(self):
        with connect() as connection:
            assert connection.execute('SHOW default_transaction_read_only').fetchone()['default_transaction_read_only'] == 'on'
            yield connection


class StaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def run(origin):
    store = TheoryStore(ReadOnlyPool())
    catalogue = store.catalogue()
    sections = {number: store.section(number, with_video_links=False, with_lectures=False) for number in (1,12,33,34)}
    with connect() as connection:
        assets = {str(row['id']): row for row in connection.execute("SELECT * FROM regulation_illustration WHERE status='approved'")}
    image_store, image_cache = TheoryImageStore(), {}
    report = {'passed': False, 'database_writes': 0, 'road': [], 'theory': [], 'errors': [], 'unexpected_api': []}
    authenticated = [False]
    preferences = {'categories': ['B'], 'question_count': '20', 'auto_advance': False, 'sound_enabled': False,
                   'color_scheme': 'light', 'text_size': 'standard', 'revision': 1, 'initialized': True}

    def api(route):
        path = urlsplit(route.request.url).path
        if route.request.method != 'GET':
            # Reading observation stays in the browser fixture, never reaching a database.
            if path == '/api/account/study-activity':
                route.fulfill(json={'active': True, 'credited_ms': 0})
                return
            assert path == '/api/theory/progress', (route.request.method, path)
            route.fulfill(json={'saved': True})
            return
        if path.startswith('/api/theory/illustrations/'):
            identity = path.rsplit('/', 1)[1]
            if identity not in image_cache:
                image_cache[identity] = image_store.read(assets[identity])
            body, kind = image_cache[identity]
            route.fulfill(body=body, content_type=kind)
            return
        if path.startswith('/api/theory/sections/'):
            time.sleep(.15)  # The navigation must wait for section content to mount.
            data = sections[int(path.rsplit('/', 1)[1])]
        else:
            data = {
                '/api/session': {'csrf_token': 'ui-fixture', 'account': {'authenticated': authenticated[0], 'id': 'ui-only',
                    'login': 'ui@example.test', 'admin': False, 'school_access': False, 'device_limit': 3}},
                '/api/account/notifications': {'items': [], 'unread_count': 0, 'updated_at': None, 'next': None},
                '/api/me/preferences': preferences,
                '/api/me/topics': [], '/api/categories': [],
                '/api/me/statistics': {'overall': {}, 'selected': None, 'selected_categories': ['B']},
                '/api/theory': catalogue, '/api/theory/state': {'bookmarks': [], 'progress': None, 'font_size': 18},
                '/api/theory/videos': [],
                '/api/search/questions': {'items': [], 'total': 0, 'page': 1, 'page_size': 20, 'total_pages': 0},
            }.get(path)
        if data is None:
            report['unexpected_api'].append(path)
            route.fulfill(status=404, json={'detail': 'Unexpected fixture request'})
        else:
            route.fulfill(content_type='application/json', body=json.dumps(data, default=str, ensure_ascii=False))

    with sync_playwright() as playwright, TemporaryDirectory(prefix='pdr-road-chrome-') as profile:
        with playwright.chromium.launch_persistent_context(profile, executable_path=CHROME, headless=True,
                viewport={'width':1440, 'height':1000}, service_workers='block') as context:
            context.route('**/api/**', api)
            context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
            page = context.pages[0]
            page.on('pageerror', lambda error: report['errors'].append(str(error)))
            settings = context.new_page()
            settings.goto('chrome://settings/appearance')
            page.goto(origin)
            expect(page.locator('.auth-welcome-car')).to_be_visible()
            cdp = context.new_cdp_session(page)
            for width in (320,390,768,1440):
                page.set_viewport_size({'width':width, 'height':1000})
                for percent in (100,125,150):
                    settings.evaluate('zoom => chrome.settingsPrivate.setDefaultZoom(zoom)', percent / 100)
                    page.wait_for_function('zoom => Math.abs(devicePixelRatio - zoom) < .001', arg=percent / 100)
                    page.wait_for_timeout(100)
                    geometry = page.locator('.auth-welcome-road').evaluate('''svg => {
                        const surface = svg.querySelector('.auth-welcome-road-surface');
                        const markings = [...svg.querySelectorAll('.auth-welcome-road-marking')];
                        const curve = svg.querySelector('defs path');
                        return {sameCurve: markings.every(marking => surface.getAttribute('href') === marking.getAttribute('href')),
                            curve: curve.getAttribute('d'),
                            markings: markings.map(marking => ({width: Number(marking.getAttribute('stroke-width')),
                                dashes: marking.getAttribute('stroke-dasharray').split(' ').map(Number),
                                offset: Number(marking.getAttribute('stroke-dashoffset')),
                                scalingStroke: getComputedStyle(marking).vectorEffect})),
                            overflow: document.documentElement.scrollWidth > innerWidth, cssWidth: innerWidth};
                    }''')
                    assert geometry['sameCurve'] and not geometry['overflow'], geometry
                    near, far = geometry['markings']
                    assert near['scalingStroke'] == far['scalingStroke'] == 'none', geometry
                    assert (near['width'], near['dashes'], near['offset']) == (12, [102, 30], -70), geometry
                    assert (far['width'], far['dashes'], far['offset']) == (7, [42, 32], 0), geometry
                    for selector in ('.auth-welcome-car', '.auth-welcome-cones'):
                        assert page.locator(selector).evaluate('image => image.complete && image.naturalWidth > 0')
                    assert page.locator('.auth-welcome-art').evaluate('''art =>
                        [...art.querySelectorAll('img')].every(image => {
                            const rect = image.getBoundingClientRect();
                            return rect.left >= 0 && rect.right <= innerWidth + 1;
                        })''')
                    # Native Chrome zoom needs a CDP capture to avoid Playwright resizing the page.
                    bounds = cdp.send('Page.getLayoutMetrics')['contentSize']
                    capture = cdp.send('Page.captureScreenshot', {'format':'png', 'captureBeyondViewport':True,
                        'clip':{**bounds, 'scale':1}})
                    (OUT / f'road-{width}-{percent}.png').write_bytes(b64decode(capture['data']))
                    report['road'].append({'width':width, 'zoom':percent, **geometry})
            settings.evaluate('chrome.settingsPrivate.setDefaultZoom(1)')
            page.wait_for_function('devicePixelRatio === 1')
            settings.close()
            cdp.detach()
            authenticated[0] = True
            desktop = page
            mobile = context.browser.new_context(**playwright.devices['Pixel 7'], service_workers='block')
            mobile.route('**/api/**', api)
            mobile.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
            for width in (390,1440):
                page = mobile.new_page() if width == 390 else desktop
                if width == 390:
                    page.on('pageerror', lambda error: report['errors'].append(str(error)))
                page.set_viewport_size({'width':width, 'height':1000})
                for number in (33,1,12,34):
                    section = sections[number]['section']
                    anchor = 'n1972' if number == 33 else section['blocks'][min(4,len(section['blocks'])-1)]['locator']
                    page.goto(origin + f'/?ui=theory#theory/section/{number}/{anchor}')
                    heading = page.locator('.theory-reader > h1')
                    expect(heading).to_contain_text(str(number) + '.')
                    page.wait_for_timeout(150)
                    top = page.get_by_role('link', name='На початок розділу', exact=True)
                    initial_history = page.evaluate('history.length')
                    for repeat in range(3):
                        page.evaluate('scrollTo(0, document.documentElement.scrollHeight - innerHeight - 160)')
                        page.wait_for_function('scrollY > 500')
                        if width == 390:
                            top.tap()
                        else:
                            top.click()  # Real pointer click on the sticky toolbar, including repeated routes.
                        page.wait_for_function('''() => {
                            const heading = document.querySelector('.theory-reader > h1');
                            const rect = heading.getBoundingClientRect();
                            return rect.top >= 0 && rect.top <= 20 && document.activeElement === heading;
                        }''')
                        assert page.evaluate('location.hash') == f'#theory/section/{number}'
                        if repeat:
                            assert page.evaluate('history.length') == initial_history + 1
                    geometry = page.evaluate('''() => ({
                        headingTop: document.querySelector('.theory-reader > h1').getBoundingClientRect().top,
                        headerPosition: getComputedStyle(document.querySelector('.app-header')).position,
                        toolbarTop: document.querySelector('.theory-reader-tools').getBoundingClientRect().top,
                        scrollContainer: document.scrollingElement.tagName,
                        mainOverflow: getComputedStyle(document.querySelector('#main-content')).overflowY
                    })''')
                    report['theory'].append({'width':width, 'section':number, 'repeated_clicks':3, **geometry})
                    if number == 33:
                        page.screenshot(path=str(OUT / f'theory-top-{width}.png'))
                page.goto(origin)
                page.get_by_role('button', name='Пошук запитань', exact=True).click()
                subtitle = page.get_by_text('Знайдіть потрібне запитання за ключовими словами або номером.', exact=True)
                expect(subtitle).to_be_visible()
                assert subtitle.evaluate('p => p.previousElementSibling.tagName') == 'H1'
                page.screenshot(path=str(OUT / f'search-{width}.png'))
            mobile.close()
            report['chrome'] = context.browser.version
            assert not report['errors'] and not report['unexpected_api'], report
            report['passed'] = True
    (OUT / 'browser.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed':True, 'road_cases':len(report['road']), 'theory_cases':len(report['theory']), 'database_writes':0}))


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(('127.0.0.1',0), partial(StaticHandler, directory=str(ROOT / 'frontend/dist')))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run('http://127.0.0.1:' + str(server.server_port))
    finally:
        server.shutdown()
        server.server_close()
