"""Real Chrome + PostgreSQL checks of the shared random-practice flow."""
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
    out=ROOT/'database/generated/frontend-validation'/('random-run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True,exist_ok=False)
    db=psycopg.connect(**Settings().connection_kwargs(),row_factory=dict_row,autocommit=True);before=bank_snapshot(db)
    checks=[];errors=[];runs=[];answers=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);page=context.new_page()
        page.add_init_script("localStorage.setItem('pdr:categories:v1','[\"A\",\"B\"]');sessionStorage.setItem('pdr:splash:seen','1')")
        page.on('pageerror',lambda e:errors.append(str(e)))
        def response_seen(response):
            if response.status==200 and response.url.endswith('/api/runs') and response.request.method=='POST':
                r=response.json();assert r['run_type']=='random' and r['mode']=='practice';assert not r['answers']
                for field in ['correct_ordinal','is_correct','answer_evidence']:assert field not in json.dumps(r['questions'])
                assert len(r['questions'])==len({q['id'] for q in r['questions']});runs.append(r)
            if response.status==200 and '/api/answers' in response.url and response.request.method=='POST':answers.append((response.json(),response.request.post_data_json))
        page.on('response',response_seen)
        def api(path):return page.request.get('http://127.0.0.1:5173'+path).json()
        def topics():return api('/api/me/topics?categories=A&categories=B')
        def filters():return {f:sum(t['filter_counts'][f] for t in topics()) for f in ['all','new','mistakes','correct','saved']}
        def open_random():
            page.get_by_role('button',name='Випадкові питання',exact=True).click();expect(page.locator('[data-screen="random-settings"]')).to_be_visible()
        def start():
            page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click();expect(page.locator('#question-title')).to_be_visible();page.wait_for_function('Boolean(history.state?.__degreeQuizGuard)')
        def choose(index,correct):
            q=runs[-1]['questions'][index]
            ordinal=db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct=%s ORDER BY ordinal LIMIT 1',(q['id'],correct)).fetchone()['ordinal']
            page.wait_for_function("[...document.querySelectorAll('.question-images img')].every(i=>i.complete&&i.naturalWidth>0)")
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as response:page.locator('.answer-option').nth(ordinal-1).click()
            expect(page.locator('.answer-feedback')).to_be_visible();assert response.value.json()['is_correct']==correct
        def exit():
            page.get_by_role('button',name='Назад',exact=True).click();expect(page.get_by_role('heading',name='Вийти з тесту?',exact=True)).to_be_visible()
            page.get_by_role('button',name='Вийти',exact=True).click();expect(page.locator('[data-screen="topics"]')).to_be_visible()
            assert api('/api/runs/'+runs[-1]['id'])['finished_at'] is not None
        try:
            page.goto('http://127.0.0.1:5173/');open_random()
            total=sum(t['question_count'] for t in topics());assert total==1860
            expect(page.get_by_text('Категорії: A, B',exact=True)).to_be_visible();expect(page.get_by_role('slider')).to_have_value('20');expect(page.get_by_role('slider')).to_have_attribute('max',str(total))
            for label,value in [('10',10),('Усі',total),('20',20)]:
                page.get_by_role('button',name=label,exact=True).click();expect(page.get_by_role('slider')).to_have_value(str(value))
            for label in ['Мої помилки','Правильно пройдені']:
                page.get_by_role('radio',name=label,exact=True).check();expect(page.get_by_role('slider')).to_have_value('0');expect(page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True)).to_be_disabled()
            page.get_by_role('radio',name='Нові (ще не пройдені)',exact=True).check();page.get_by_role('slider').fill('3')
            for width in [320,390,1440]:
                page.set_viewport_size({'width':width,'height':900});page.evaluate('window.scrollTo(0,0)');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(out/f'settings-{width}.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844});start();original=runs[-1];assert len(original['questions'])==3
            allowed={q['id'] for q in db.execute('SELECT id FROM practice_question WHERE question_matches_categories(id,ARRAY[\'A\',\'B\'])')}
            assert {q['id'] for q in original['questions']}<=allowed
            checks.append('separate_random_settings_categories_defaults_presets_slider_empty_filters_and_responsive_layout')
            choose(0,False);page.get_by_role('button',name='Зберегти запитання',exact=True).click();expect(page.get_by_role('button',name='Прибрати зі збережених',exact=True)).to_be_visible()
            page.get_by_role('button',name='Далі',exact=True).click();choose(1,True)
            page.get_by_role('button',name='Перейти до запитання 1',exact=True).click();expect(page.locator('.answer-option').first).to_be_disabled();expect(page.get_by_role('button',name='Прибрати зі збережених',exact=True)).to_be_visible()
            expect(page.locator('.carousel-number').nth(0)).to_have_class(re.compile('wrong'));expect(page.locator('.carousel-number').nth(1)).to_have_class(re.compile('correct'))
            csrf=api('/api/session')['csrf_token'];result,body=answers[0]
            replay=page.request.post('http://127.0.0.1:5173/api/answers?categories=A&categories=B',headers={'X-CSRF-Token':csrf},data=body);assert replay.status==200 and replay.json()==result
            assert api('/api/me/history?categories=A&categories=B')['total']==2
            assert [q['id'] for q in api('/api/runs/'+original['id'])['questions']]==[q['id'] for q in original['questions']]
            page.get_by_role('button',name='Пояснення',exact=True).click();expect(page.locator('.explanation-unavailable')).to_be_visible();page.screenshot(path=str(out/'quiz-mobile.png'),full_page=True)
            page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Продовжити тест',exact=True).click();expect(page.locator('.quiz-counter')).to_have_text('1 / 3')
            page.go_back();expect(page.get_by_role('dialog')).to_be_visible();page.get_by_role('button',name='Результати',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
            expect(page.locator('.result-ring strong')).to_have_text('50%');expect(page.locator('.result-stats strong').nth(2)).to_have_text('1')
            assert all(h['run_type']=='random' for h in api('/api/me/history?categories=A&categories=B')['items'])
            expected={}
            for q,correct in zip(original['questions'],[False,True]):
                row=expected.setdefault(q['topic_id'],{'answered_unique':0,'correct_answers':0,'incorrect_answers':0});row['answered_unique']+=1;row['correct_answers']+=int(correct);row['incorrect_answers']+=int(not correct)
            for t in topics():
                if t['id'] in expected:
                    for k,v in expected[t['id']].items():assert t[k]==v
            checks.append('shared_carousel_bookmarks_real_images_answers_browser_back_results_deduplication_and_per_topic_history')
            page.get_by_role('button',name='Пройти ще раз',exact=True).click();expect(page.locator('[data-screen="quiz"]')).to_be_visible()
            assert runs[-1]['id']!=original['id'] and runs[-1]['selection_filter']=='new'
            assert not ({q['id'] for q in original['questions'][:2]} & {q['id'] for q in runs[-1]['questions']})
            page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Результати',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
            expect(page.locator('.result-ring strong')).to_have_text('—');expect(page.locator('.result-stats strong').nth(1)).to_have_text('0')
            assert api('/api/me/history?categories=A&categories=B')['total']==2
            checks.append('restart_uses_a_new_server_sample_and_zero_attempt_results_create_no_errors')
            page.get_by_role('button',name='Назад',exact=True).click();expect(page.locator('[data-screen="random-settings"]')).to_be_visible()
            expect(page.get_by_role('slider')).to_have_attribute('max',str(total-2));assert filters()['mistakes']==1 and filters()['correct']==1 and filters()['saved']==1
            page.get_by_role('radio',name='Мої помилки',exact=True).check();expect(page.get_by_role('slider')).to_have_value('1');start();assert runs[-1]['questions'][0]['id']==original['questions'][0]['id']
            choose(0,True);page.get_by_role('button',name='Далі',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible();expect(page.locator('.result-ring strong')).to_have_text('100%')
            assert filters()['mistakes']==1 and filters()['correct']==2;assert api('/api/me/history?categories=A&categories=B')['total']==3
            page.get_by_role('button',name='Назад',exact=True).click();expect(page.locator('[data-screen="random-settings"]')).to_be_visible()
            page.get_by_role('radio',name='Правильно пройдені',exact=True).check();expect(page.get_by_role('slider')).to_have_value('2');start();assert {q['id'] for q in runs[-1]['questions']}=={q['id'] for q in original['questions'][:2]}
            exit();assert api('/api/me/history?categories=A&categories=B')['total']==3
            checks.append('mistakes_and_latest_correct_filters_refresh_without_erasing_previous_errors_or_adding_attempts_on_exit')
            page.get_by_role('button',name='Назад',exact=True).click();open_random()
            page.get_by_role('button',name='Змінити категорії',exact=True).click();page.get_by_role('checkbox',name='Категорія A',exact=True).uncheck();page.get_by_role('button',name='Зберегти вибір',exact=True).click()
            expect(page.locator('[data-screen="random-settings"]')).to_be_visible();expect(page.get_by_text('Категорії: B',exact=True)).to_be_visible()
            b_total=sum(t['question_count'] for t in api('/api/me/topics?categories=B'));assert b_total==1762;assert page.locator('.settings-topic-summary').count()==0
            page.get_by_role('button',name='Змінити категорії',exact=True).click();page.get_by_role('checkbox',name='Категорія A',exact=True).check();page.get_by_role('button',name='Зберегти вибір',exact=True).click();expect(page.locator('[data-screen="random-settings"]')).to_be_visible()
            assert api('/api/me/history?categories=A&categories=B')['total']==3
            page.reload();open_random();expect(page.get_by_role('slider')).to_have_value('20');assert filters()['mistakes']==1 and filters()['correct']==2 and filters()['saved']==1
            samples=[]
            for _ in range(2):
                start();samples.append([q['id'] for q in runs[-1]['questions']]);exit();page.get_by_role('button',name='Назад',exact=True).click();open_random()
            assert samples[0]!=samples[1];assert api('/api/me/history?categories=A&categories=B')['total']==3
            checks.append('category_changes_reload_and_independent_random_runs_preserve_history_and_saved_questions')
            assert not errors,errors
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True);raise
        finally:browser.close()
    assert before==bank_snapshot(db);db.close()
    report={'checks':checks,'browser_errors':errors,'bank_tables_unchanged':True,'anonymous_test_attempts':3,'viewports':[320,390,1440],'default_size':20,'multi_category_pool':1860,'single_category_pool':1762}
    (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps({'report':str(out/'report.json'),'checks':checks},indent=2))


if __name__=='__main__':run()
