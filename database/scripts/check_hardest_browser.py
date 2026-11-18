"""System Chrome: synthetic profiles against the disposable hardest API only."""
import json,sys
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from hardest_video_inventory import OUT
BASE='http://127.0.0.1:5189'
CATEGORIES=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']

def main():
    folder=OUT/'chrome';folder.mkdir(exist_ok=True)
    report={'passed':False,'errors':[],'widths':[],'production_writes':0}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        ctx=browser.new_context(viewport={'width':1440,'height':1000})
        ctx.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        token=ctx.request.get(BASE+'/api/session').json()['csrf_token'];headers={'X-CSRF-Token':token}
        assert ctx.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':CATEGORIES,'auto_advance':False,'color_scheme':'light'}).status==200
        listing=ctx.request.get(BASE+'/api/difficult-questions?'+('&'.join('categories='+c for c in CATEGORIES))).json()
        assert listing['seed_count']==80 and listing['total']==80
        assert len({r['id'] for r in listing['items']})==80
        for item in listing['items']:
            assert item['ranking']['error_percent'] is None and item['ranking']['learner_profiles']==0
            assert 'video_sources' not in item
        page=ctx.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
        expect.set_options(timeout=15000)
        page.goto(BASE);page.get_by_role('button',name='100 найскладніших запитань',exact=True).click()
        expect(page.get_by_role('heading',name='100 найскладніших запитань',exact=True)).to_be_visible()
        expect(page.locator('.collection-list article')).to_have_count(80)
        expect(page.get_by_text('Реальних спроб ще немає — діє початковий бал.').first).to_be_visible()
        assert page.locator('[data-screen="difficult"] a').count()==0
        for width in (320,390,768,1440):
            page.set_viewport_size({'width':width,'height':900})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width
            page.screenshot(path=str(folder/f'ranking-{width}.png'),full_page=True)
            report['widths'].append(width)
        for sort in ('errors','attempts','initial','score'):
            with page.expect_response(lambda r:'/api/difficult-questions?' in r.url and 'sort='+sort in r.url):
                page.select_option('select[aria-label="Сортувати рейтинг"]',sort)
            expect(page.locator('.collection-list article')).to_have_count(80)
        page.select_option('select[aria-label="Рейтинг"]','historical')
        expect(page.get_by_label('Сортувати рейтинг')).to_be_disabled()
        expect(page.locator('.collection-list article')).to_have_count(80)
        page.select_option('select[aria-label="Рейтинг"]','current')
        expect(page.get_by_label('Сортувати рейтинг')).to_be_enabled()
        page.get_by_role('button',name='Пройти всі',exact=True).click()
        expect(page.locator('[data-screen="quiz"]')).to_be_visible()
        expect(page.locator('.question-source')).to_have_text('ЗАПИТАННЯ '+listing['items'][0]['source_key'])
        expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
        assert page.locator('[aria-label="Відеоджерела добірки"]').count()==0
        with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as answered:
            page.locator('.answer-option').first.click()
        assert answered.value.status==200
        page.get_by_role('button',name='Пояснення',exact=True).click()
        expect(page.locator('[aria-label="Відеоджерела добірки"]')).to_be_visible()
        link=page.locator('[aria-label="Відеоджерела добірки"] a').first
        assert '-CiGBr0obCI' in link.get_attribute('href') and 't=435s' in link.get_attribute('href')
        for width in (320,390,768,1440):
            page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        assert not report['errors']
        report.update(passed=True,chrome=browser.version,seed_count=80,duplicates=0,sorts=True,historical_view=True,
            ranking_order_in_training=True,video_only_after_answer=True,initial_scores_not_error_counts=True)
        ctx.close();browser.close()
    (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':main()
