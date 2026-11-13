"""Real API checks of the carousel, browser Back and all three exit actions."""
import json,re,sys
from datetime import datetime,timezone
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from backend.app.config import Settings
from backend.tests.test_database_api import bank_snapshot


def run():
    out=ROOT/'database/generated/frontend-validation'/('carousel-run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True,exist_ok=False)
    db=psycopg.connect(**Settings().connection_kwargs(),row_factory=dict_row,autocommit=True);before=bank_snapshot(db)
    checks=[];errors=[];runs=[];answers=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.add_init_script("localStorage.setItem('pdr:categories:v1','[\"B\"]');sessionStorage.setItem('pdr:splash:seen','1')")
        def response_seen(response):
            if response.status==200 and response.url.endswith('/api/runs') and response.request.method=='POST':
                value=response.json();assert 'correct_ordinal' not in json.dumps(value['questions']);runs.append(value)
            if response.status==200 and '/api/answers' in response.url and response.request.method=='POST':answers.append((response.json(),response.request.post_data_json))
        page.on('response',response_seen)
        def current(n):
            expect(page.locator('.quiz-counter')).to_have_text(f'{n} / {len(runs[-1]["questions"])}')
            expect(page.get_by_role('button',name=f'Перейти до запитання {n}',exact=True)).to_have_attribute('aria-current','step')
        def open_topic(code):
            if page.locator('.format-list').count():page.get_by_role('button',name='За темами',exact=True).click()
            expect(page.locator('[data-screen="topics"]')).to_be_visible();page.get_by_role('textbox',name='Знайти тему',exact=True).fill(code)
            page.locator('.topic-row').filter(has=page.locator('.topic-code',has_text=re.compile('^'+re.escape(code)+r'\.$'))).click()
            expect(page.locator('[data-screen="settings"]')).to_be_visible()
        def start():
            page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click();expect(page.locator('#question-title')).to_be_visible()
            page.wait_for_function('Boolean(history.state?.__degreeQuizGuard)');current(1)
        def choose(correct):
            qid=runs[-1]['questions'][int(page.locator('.quiz-counter').inner_text().split('/')[0])-1]['id']
            option=db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct=%s ORDER BY ordinal LIMIT 1',(qid,correct)).fetchone()['ordinal']
            page.wait_for_function("[...document.querySelectorAll('.question-images img')].every(i=>i.complete&&i.naturalWidth>0)")
            expect(page.locator('.answer-option').nth(option-1)).to_be_enabled()
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as response:page.locator('.answer-option').nth(option-1).click()
            expect(page.locator('.answer-feedback')).to_be_visible();assert response.value.json()['is_correct']==correct
            return response.value.json(),response.value.request.post_data_json
        def finish_info():return page.request.get('http://127.0.0.1:5173/api/runs/'+runs[-1]['id']).json()
        def history_count():return page.request.get('http://127.0.0.1:5173/api/me/history?categories=B').json()['total']
        def active_visible():
            return page.evaluate('''() => { const r=document.querySelector('.question-carousel').getBoundingClientRect(),b=document.querySelector('.carousel-number.current').getBoundingClientRect(); return b.left>=r.left-1 && b.right<=r.right+1; }''')
        try:
            page.goto('http://127.0.0.1:5173/');expect(page.locator('.feature-count')).to_contain_text('1\u00a0762');open_topic('1')
            expect(page.get_by_role('slider')).to_have_value('20');expect(page.get_by_role('button',name='20',exact=True)).to_have_attribute('aria-pressed','true')
            start();expect(page.locator('.carousel-number')).to_have_count(20);initial_history_length=page.evaluate('history.length')
            assert page.locator('.carousel-number.current').evaluate('(e)=>getComputedStyle(e).backgroundColor')=='rgb(214, 40, 57)'
            page.locator('.carousel-number.current').focus();page.keyboard.press('End');current(20);page.wait_for_function('''() => { const r=document.querySelector('.question-carousel').getBoundingClientRect(),b=document.querySelector('.carousel-number.current').getBoundingClientRect(); return b.left>=r.left-1 && b.right<=r.right+1; }''')
            page.keyboard.press('Home');current(1);page.wait_for_function("document.querySelector('.question-carousel').scrollLeft<2")
            rail=page.locator('.question-carousel').bounding_box();cdp=context.new_cdp_session(page)
            x=rail['x']+rail['width']*.8;y=rail['y']+25
            cdp.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':x,'y':y}]})
            for step in range(1,11):
                cdp.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':x-step*18,'y':y}]});page.wait_for_timeout(15)
            cdp.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]})
            page.wait_for_function("document.querySelector('.question-carousel').scrollLeft>40")
            # Clicking offscreen numbers is also possible; keyboard Home reveals it automatically.
            page.locator('.carousel-number.current').focus();page.keyboard.press('End');current(20);page.keyboard.press('Home');current(1)
            result,body=choose(False);page.get_by_role('button',name='Далі',exact=True).click();current(2);choose(True)
            page.get_by_role('button',name='Зберегти запитання',exact=True).click();expect(page.get_by_role('button',name='Прибрати зі збережених',exact=True)).to_have_attribute('aria-pressed','true')
            page.get_by_role('button',name='Далі',exact=True).click();current(3)
            expect(page.locator('.carousel-number').nth(0)).to_have_class(re.compile('wrong'));expect(page.locator('.carousel-number').nth(0).locator('.carousel-status')).to_be_visible()
            expect(page.locator('.carousel-number').nth(1)).to_have_class(re.compile('correct'));expect(page.locator('.carousel-number').nth(3)).to_have_class(re.compile('unanswered'))
            page.get_by_role('button',name='Перейти до запитання 1',exact=True).click();expect(page.locator('.answer-option').first).to_be_disabled();expect(page.locator('.answer-option.incorrect')).to_have_count(1)
            page.get_by_role('button',name='Перейти до запитання 2',exact=True).click();expect(page.locator('.answer-option.correct')).to_have_count(1);expect(page.get_by_role('button',name='Прибрати зі збережених',exact=True)).to_have_attribute('aria-pressed','true')
            page.get_by_role('button',name='Пояснення',exact=True).click();expect(page.get_by_text('Пояснення до цього запитання ще не підготовлено.',exact=True)).to_be_visible()
            csrf=page.request.get('http://127.0.0.1:5173/api/session').json()['csrf_token']
            replay=page.request.post('http://127.0.0.1:5173/api/answers?categories=B',headers={'X-CSRF-Token':csrf},data=body);assert replay.status==200 and replay.json()==result;assert history_count()==2
            page.screenshot(path=str(out/'quiz-mobile.png'),full_page=True)
            checks.append('default_20_status_colours_native_touch_swipe_auto_reveal_answers_and_header_bookmark')

            page.get_by_role('button',name='Назад',exact=True).click();expect(page.get_by_role('heading',name='Вийти з тесту?',exact=True)).to_be_visible()
            for name in ['Вийти','Результати','Продовжити тест']:expect(page.get_by_role('dialog').get_by_role('button',name=name,exact=True)).to_be_visible()
            page.get_by_role('button',name='Продовжити тест',exact=True).click();current(2);assert finish_info()['finished_at'] is None
            page.go_back();expect(page.get_by_role('dialog')).to_be_visible();page.evaluate('history.back()');expect(page.get_by_role('dialog')).to_have_count(1)
            assert page.evaluate('history.length')==initial_history_length
            page.get_by_role('button',name='Продовжити тест',exact=True).click();current(2)
            page.get_by_role('button',name='Назад',exact=True).click()
            # Commit finishing on the real server, then lose its first HTTP response.
            lost=[]
            def lose_finish(route):
                response=route.fetch();assert response.status==200;lost.append(True);route.abort('failed')
            page.route('**/api/runs/*/finish',lose_finish,times=1)
            page.get_by_role('button',name='Результати',exact=True).click();expect(page.get_by_role('dialog').get_by_role('alert')).to_be_visible()
            assert finish_info()['finished_at'] is not None;closed_at=finish_info()['finished_at'];assert history_count()==2
            page.get_by_role('button',name='Результати',exact=True).click();expect(page.get_by_role('heading',name='Тест завершено',exact=True)).to_be_visible()
            expect(page.locator('.result-ring strong')).to_have_text('50%');expect(page.locator('.result-stats strong').nth(0)).to_have_text('1');expect(page.locator('.result-stats strong').nth(1)).to_have_text('1');expect(page.locator('.result-stats strong').nth(2)).to_have_text('18')
            assert finish_info()['finished_at']==closed_at and history_count()==2 and lost
            topic_stats=next(t for t in page.request.get('http://127.0.0.1:5173/api/me/topics?categories=B').json() if t['code']=='1')
            assert topic_stats['answered_unique']==2 and topic_stats['correct_answers']==1 and topic_stats['incorrect_answers']==1
            assert topic_stats['filter_counts']['mistakes']==1 and topic_stats['filter_counts']['saved']==1 and topic_stats['filter_counts']['correct']==1
            saved=page.request.get('http://127.0.0.1:5173/api/me/questions?categories=B&selection_filter=saved').json()
            assert saved['total']==1 and saved['items'][0]['id']==runs[-1]['questions'][1]['id']
            assert not page.evaluate('Boolean(history.state?.__degreeQuizGuard)')
            checks.append('browser_back_continue_and_results_use_only_server_confirmed_answers_after_lost_finish_response')

            page.get_by_role('button',name='Назад',exact=True).click();expect(page.get_by_role('slider')).to_have_value('20')
            # Exit always closes the run and opens topics, with no added attempts.
            for _ in range(3):
                start();assert page.evaluate('history.length')==initial_history_length
                page.go_back();expect(page.get_by_role('dialog')).to_be_visible();page.get_by_role('button',name='Вийти',exact=True).click()
                expect(page.locator('[data-screen="topics"]')).to_be_visible();assert finish_info()['finished_at'] is not None and history_count()==2
                assert not page.evaluate('Boolean(history.state?.__degreeQuizGuard)');open_topic('1')
            checks.append('exit_closes_run_returns_directly_to_topics_and_repeated_runs_do_not_accumulate_history_guards')
            page.get_by_role('button',name='Назад',exact=True).click();open_topic('29');expect(page.get_by_role('slider')).to_have_value('1');expect(page.get_by_role('button',name='Усі',exact=True)).to_have_attribute('aria-pressed','true')
            start();page.get_by_role('button',name='Далі',exact=True).click();expect(page.get_by_role('heading',name='Тест завершено',exact=True)).to_be_visible()
            expect(page.locator('.result-ring strong')).to_have_text('—');expect(page.locator('.result-stats strong').nth(1)).to_have_text('0');expect(page.locator('.result-stats strong').nth(2)).to_have_text('1');assert history_count()==2
            checks.append('short_topic_selects_all_and_unattempted_questions_never_become_errors')
            page.get_by_role('button',name='Обрати іншу тему',exact=True).click();open_topic('1');start()
            for width in [320,390,768,1440]:
                page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                page.locator('.carousel-number.current').focus();page.keyboard.press('End');current(20)
                page.wait_for_function('''() => { const r=document.querySelector('.question-carousel').getBoundingClientRect(),b=document.querySelector('.carousel-number.current').getBoundingClientRect(); return b.left>=r.left-1 && b.right<=r.right+1; }''')
                assert active_visible();page.screenshot(path=str(out/f'quiz-{width}.png'),full_page=True)
            page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Вийти',exact=True).click();expect(page.locator('[data-screen="topics"]')).to_be_visible()
            assert not errors,errors
            checks.append('320_390_768_1440_layout_and_auto_reveal')
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True);raise
        finally:browser.close()
    after=bank_snapshot(db);db.close();assert before==after
    report={'checks':checks,'browser_errors':errors,'bank_tables_unchanged':True,'anonymous_test_attempts':2,'repeat_http_request_no_duplicates':True,'all_exit_actions_verified':True}
    (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps({'report':str(out/'report.json'),'checks':checks},indent=2))


if __name__=='__main__':run()
