"""Header-only layout and home navigation checks using the running app."""
import hashlib,json,re,sys
from datetime import datetime,timezone
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from backend.app.config import Settings
from backend.tests.test_database_api import bank_snapshot


def run():
    out=ROOT/'database/generated/frontend-validation'/('header-run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True,exist_ok=False)
    db=psycopg.connect(**Settings().connection_kwargs(),row_factory=dict_row,autocommit=True);before=bank_snapshot(db)
    logo_sha=hashlib.sha256((ROOT/'frontend/public/brand/logo.png').read_bytes()).hexdigest()
    checks=[];errors=[];runs=[];finish_requests=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);page=context.new_page()
        page.add_init_script("localStorage.setItem('pdr:categories:v1','[\"B\"]');sessionStorage.setItem('pdr:splash:seen','1')")
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('request',lambda r:finish_requests.append(r.url) if r.method=='POST' and r.url.endswith('/finish') else None)
        def response_seen(response):
            if response.status==200 and response.url.endswith('/api/runs') and response.request.method=='POST':
                r=response.json();assert not r['answers'];assert 'correct_ordinal' not in json.dumps(r['questions']);runs.append(r)
        page.on('response',response_seen)
        def api(path):return page.request.get('http://127.0.0.1:5173'+path).json()
        def home():page.get_by_role('button',name='На головний екран «Тести»',exact=True).tap()
        def is_home():expect(page.locator('.format-list')).to_be_visible();expect(page.locator('[data-screen]')).to_have_count(0)
        def settings():
            page.get_by_role('button',name='За темами',exact=True).click();expect(page.locator('[data-screen="topics"]')).to_be_visible()
            page.get_by_role('textbox',name='Знайти тему',exact=True).fill('1')
            page.locator('.topic-row').filter(has=page.locator('.topic-code',has_text=re.compile(r'^1\.$'))).click();expect(page.get_by_role('slider')).to_be_visible()
        def start():
            page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click();expect(page.locator('#question-title')).to_be_visible();page.wait_for_function('Boolean(history.state?.__degreeQuizGuard)')
        try:
            page.goto('http://127.0.0.1:5173/');expect(page.locator('.feature-count')).to_contain_text('52 теми')
            page.wait_for_function("document.querySelector('.header-logo').complete && document.querySelector('.header-logo').naturalWidth>0")
            page.evaluate('window.headerInitialFormats=document.querySelector(".format-list")');home();assert page.evaluate('window.headerInitialFormats===document.querySelector(".format-list")')
            for width in [320,390,768,1440]:
                page.set_viewport_size({'width':width,'height':900});page.evaluate('scrollTo(0,0)')
                style=page.locator('.app-header').evaluate('''e=>{const s=getComputedStyle(e);return {background:s.backgroundColor,border:s.borderBottomColor,borderWidth:parseFloat(s.borderBottomWidth),height:e.getBoundingClientRect().height}}''')
                assert style['background']=='rgb(255, 255, 255)' and style['border']=='rgb(214, 40, 57)' and 2<=style['borderWidth']<=3
                font=page.locator('.header-brand-title').evaluate('e=>parseFloat(getComputedStyle(e).fontWeight)');assert 600<=font<=700
                image=page.locator('.header-logo').evaluate('e=>({w:e.naturalWidth,h:e.naturalHeight,cw:e.clientWidth,ch:e.clientHeight,fit:getComputedStyle(e).objectFit})')
                assert abs(image['w']/image['h']-image['cw']/image['ch'])<.001 and image['fit']=='contain'
                if width<=640:
                    expect(page.locator('.header-brand-subtitle')).not_to_be_visible();expect(page.locator('.header-credit')).not_to_be_visible();assert style['height']<=75
                else:expect(page.locator('.header-brand-subtitle')).to_be_visible();expect(page.locator('.header-credit')).to_be_visible()
                expect(page.get_by_text('Тести ПДР України',exact=True)).to_be_visible();assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                page.screenshot(path=str(out/f'home-{width}.png'))
            checks.append('white_header_red_rule_proportions_typography_and_no_overflow_at_320_390_768_1440')
            page.set_viewport_size({'width':390,'height':844})
            for tab in ['Теорія','Іспит','Параметри']:
                page.get_by_role('button',name=tab,exact=True).click();home();is_home()
            page.get_by_role('button',name='За темами',exact=True).click();home();is_home()
            settings();page.get_by_role('slider').fill('3');home();is_home();settings();expect(page.get_by_role('slider')).to_have_value('3');home()
            page.get_by_role('button',name='Випадкові питання',exact=True).click();expect(page.get_by_role('slider')).to_be_visible();page.get_by_role('slider').fill('3');home();is_home()
            assert page.evaluate("localStorage.getItem('pdr:categories:v1')")=='["B"]'
            checks.append('home_from_all_tabs_topics_and_both_settings_preserves_categories_and_question_counts')
            settings();start();original=runs[-1];qid=original['questions'][0]['id']
            wrong=db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND NOT is_correct ORDER BY ordinal LIMIT 1',(qid,)).fetchone()['ordinal']
            page.wait_for_function("[...document.querySelectorAll('.question-images img')].every(i=>i.complete&&i.naturalWidth>0)")
            page.locator('.answer-option').nth(wrong-1).click();expect(page.locator('.answer-feedback')).to_be_visible()
            page.get_by_role('button',name='Зберегти запитання',exact=True).click();expect(page.get_by_role('button',name='Прибрати зі збережених',exact=True)).to_be_visible()
            page.get_by_role('button',name='Далі',exact=True).click();page.locator('.header-brand-title').tap();expect(page.get_by_role('heading',name='Вийти з тесту?',exact=True)).to_be_visible()
            expect(page.get_by_role('dialog')).to_have_count(1);page.get_by_role('button',name='Продовжити тест',exact=True).click();expect(page.locator('.quiz-counter')).to_have_text('2 / 3');assert not finish_requests
            page.get_by_role('button',name='Теорія',exact=True).click();page.locator('.header-logo').tap();expect(page.get_by_role('dialog')).to_be_visible()
            page.get_by_role('button',name='Продовжити тест',exact=True).click();expect(page.locator('.quiz-counter')).to_have_text('2 / 3')
            page.get_by_role('button',name='Перейти до запитання 1',exact=True).click();expect(page.locator('.answer-option').first).to_be_disabled();expect(page.get_by_role('button',name='Прибрати зі збережених',exact=True)).to_be_visible()
            page.screenshot(path=str(out/'quiz-mobile.png'));home();expect(page.get_by_role('dialog')).to_be_visible();page.screenshot(path=str(out/'exit-mobile.png'))
            # The server finishes, but its HTTP reply is lost. Retry must keep
            # the header's home destination without adding another answer.
            def lose_finish(route):assert route.fetch().status==200;route.abort('failed')
            page.route('**/api/runs/*/finish',lose_finish,times=1)
            page.get_by_role('button',name='Вийти',exact=True).click();expect(page.get_by_role('dialog').get_by_role('alert')).to_be_visible()
            closed_at=api('/api/runs/'+original['id'])['finished_at'];assert closed_at is not None
            page.get_by_role('button',name='Вийти',exact=True).click();is_home();assert api('/api/runs/'+original['id'])['finished_at']==closed_at
            assert api('/api/me/history?categories=B')['total']==1;assert api('/api/me/questions?categories=B&selection_filter=saved')['total']==1
            topics=api('/api/me/topics?categories=B');assert sum(t['answered_unique'] for t in topics)==1 and sum(t['incorrect_answers'] for t in topics)==1
            assert not page.evaluate('Boolean(history.state?.__degreeQuizGuard)')
            checks.append('header_continue_hidden_quiz_and_retry_exit_preserve_answer_bookmark_statistics_and_home_destination')
            settings();start();home();expect(page.get_by_role('dialog')).to_be_visible();page.get_by_role('button',name='Продовжити тест',exact=True).click()
            page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Вийти',exact=True).click();expect(page.locator('[data-screen="topics"]')).to_be_visible()
            home();is_home();page.get_by_role('button',name='Випадкові питання',exact=True).click();expect(page.get_by_role('slider')).to_have_value('3');start();assert runs[-1]['run_type']=='random'
            home();expect(page.get_by_role('dialog')).to_be_visible();page.get_by_role('button',name='Результати',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
            expect(page.locator('.result-ring strong')).to_have_text('—');before_home=len(finish_requests);home();is_home();assert len(finish_requests)==before_home
            assert api('/api/me/history?categories=B')['total']==1
            assert page.evaluate("localStorage.getItem('pdr:categories:v1')")=='["B"]';assert not errors,errors
            checks.append('cancelled_header_exit_keeps_regular_back_destination_and_random_results_use_existing_flow')
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True);raise
        finally:browser.close()
    assert before==bank_snapshot(db);db.close();assert logo_sha==hashlib.sha256((ROOT/'frontend/public/brand/logo.png').read_bytes()).hexdigest()
    report={'checks':checks,'browser_errors':errors,'bank_tables_unchanged':True,'logo_sha256':logo_sha,'logo_unchanged':True,'anonymous_test_attempts':1}
    (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps({'report':str(out/'report.json'),'checks':checks},indent=2))


if __name__=='__main__':run()
