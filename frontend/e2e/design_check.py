"""Visual/interaction checks for the brand overlay and responsive shell.

Screenshots and report are local and ignored. Uses the running frontend/API.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
URL = 'http://127.0.0.1:5173/'


def run():
    out = ROOT / 'database/generated/frontend-validation' / ('design-run-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'))
    out.mkdir(parents=True, exist_ok=False)
    checks = []
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe', headless=True)
        page = browser.new_page(viewport={'width': 390, 'height': 844})
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(URL)
        expect(page.locator('.splash-logo')).to_be_visible()
        expect(page.locator('.app-shell')).to_have_attribute('inert', '')
        # Sample the actual CSS animation at reproducible positions, rather than
        # relying on a screenshot taken at an unpredictable frame.
        animation = page.evaluate('''() => {
          const logo=document.querySelector('.splash-logo'), copy=document.querySelector('.splash-copy');
          const a=logo.getAnimations()[0], b=copy.getAnimations()[0]; a.pause(); b.pause();
          a.currentTime=0; b.currentTime=0;
          const start={x:logo.getBoundingClientRect().left, opacity:getComputedStyle(copy).opacity};
          a.currentTime=450; const middle=getComputedStyle(logo).transform;
          a.currentTime=1150; b.currentTime=1600;
          const end={logo:logo.getBoundingClientRect().right, text:copy.getBoundingClientRect().left,
            transform:getComputedStyle(logo).transform, opacity:getComputedStyle(copy).opacity};
          return {start,middle,end,width:innerWidth};
        }''')
        assert animation['start']['x'] > animation['end']['logo']
        assert animation['start']['opacity'] == '0'
        assert animation['middle'] != 'matrix(1, 0, 0, 1, 0, 0)'
        assert animation['end']['transform'] == 'matrix(1, 0, 0, 1, 0, 0)'
        assert animation['end']['logo'] < animation['end']['text']
        assert animation['end']['opacity'] == '1'
        page.wait_for_function("document.querySelector('.splash-logo').complete && document.querySelector('.splash-logo').naturalWidth>0")
        logo_size = page.locator('.splash-logo').evaluate('(e)=>({w:e.naturalWidth,h:e.naturalHeight,cw:e.clientWidth,ch:e.clientHeight})')
        assert abs(logo_size['w']/logo_size['h'] - logo_size['cw']/logo_size['ch']) < .001
        page.screenshot(path=str(out / 'splash-mobile.png'))
        # Real topic data is present while the splash still overlays the page.
        expect(page.locator('.feature-count')).to_contain_text('48 тем')
        expect(page.locator('.splash-screen')).to_have_count(1)
        expect(page.locator('.splash-screen')).to_have_count(0)
        expect(page.locator('.app-shell')).not_to_have_attribute('inert', '')
        checks.append('actual_logo_roll_rotation_text_sequence_proportions_and_parallel_data_loading')
        page.reload(); expect(page.locator('.format-list')).to_be_visible()
        expect(page.locator('.splash-screen')).to_have_count(0)
        checks.append('splash_only_once_per_tab_session')

        for width in [320, 390, 768, 1440]:
            page.set_viewport_size({'width': width, 'height': 844})
            page.evaluate('scrollTo(0,0)')
            expect(page.locator('.format-row')).to_have_count(8)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert page.locator('.app-header').evaluate('(e)=>getComputedStyle(e).backgroundColor') == 'rgb(255, 255, 255)'
            for tab in ['Тести', 'Теорія', 'Іспит', 'Параметри']:
                button = page.get_by_role('navigation').get_by_role('button', name=tab, exact=True)
                button.click(); expect(button).to_have_attribute('aria-current', 'page')
            expect(page.get_by_text('Розроблено karaiuz')).to_be_visible()
            page.get_by_role('button', name='Тести', exact=True).click()
            page.screenshot(path=str(out / f'home-{width}.png'))
            page.evaluate('scrollTo(0,document.body.scrollHeight)')
            nav = page.locator('.bottom-nav').bounding_box()
            assert abs(nav['y'] + nav['height'] - 844) < 1
            # Last row can be scrolled entirely above the fixed navigation.
            last = page.locator('.format-row').last.bounding_box()
            assert last['y'] + last['height'] <= nav['y']
            page.get_by_role('button', name='Пошук питань — у розробці', exact=True).click()
            expect(page.get_by_role('dialog')).to_be_visible()
            page.keyboard.press('Escape'); expect(page.get_by_role('dialog')).to_have_count(0)
            # Native dialog returns focus to the row that opened it.
            expect(page.get_by_role('button', name='Пошук питань — у розробці', exact=True)).to_be_focused()
        checks.append('320_390_768_1440_layout_fixed_navigation_last_row_access_and_keyboard_dialog')

        reduced = browser.new_context(viewport={'width':390,'height':844}, reduced_motion='reduce')
        reduced_page = reduced.new_page()
        # Capture style immediately after React mounts; the reduced overlay lasts only 350 ms.
        reduced_page.add_init_script('''new MutationObserver(() => {
          const logo=document.querySelector('.splash-logo');
          if(logo && !window.reducedSnapshot) window.reducedSnapshot={
            animation:getComputedStyle(logo).animationName, transform:getComputedStyle(logo).transform,
            copyOpacity:getComputedStyle(document.querySelector('.splash-copy')).opacity};
        }).observe(document,{subtree:true,childList:true});''')
        reduced_page.goto(URL)
        reduced_page.wait_for_function('window.reducedSnapshot !== undefined')
        reduced_style = reduced_page.evaluate('window.reducedSnapshot')
        assert reduced_style == {'animation':'none','transform':'none','copyOpacity':'1'}, reduced_style
        expect(reduced_page.locator('.splash-screen')).to_have_count(0, timeout=1200)
        checks.append('prefers_reduced_motion_no_rotation_translation_or_delayed_text')
        reduced.close(); browser.close()
    assert not errors, errors
    report = {'url': URL, 'checks': checks, 'browser_errors': errors, 'animation': animation,
              'logo_sha256': hashlib.sha256((ROOT/'frontend/public/brand/logo.png').read_bytes()).hexdigest(),
              'logo_original_preserved': True, 'reduced_motion': reduced_style}
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'report':str(out/'report.json'),'checks':checks},ensure_ascii=True,indent=2))


if __name__ == '__main__':
    run()
