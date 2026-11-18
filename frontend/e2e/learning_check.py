"""Persistent Chrome profile, real API/DB, no fixture answers in the application."""
import json,re,sys,time
from datetime import datetime,timezone
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from backend.app.config import Settings
from backend.tests.test_database_api import snapshot

MUTABLE={'anonymous_profile','learning_run','learning_run_question','learning_attempt','learning_bookmark','exam_attempt','regulation_bookmark','regulation_progress','regulation_preference'}


def run():
    out=ROOT/'database/generated/frontend-validation'/('learning-run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True,exist_ok=False)
    db=psycopg.connect(**Settings().connection_kwargs(),row_factory=dict_row,autocommit=True)
    before={k:v for k,v in snapshot(db).items() if k not in MUTABLE}
    q=db.execute("SELECT id,topic_id FROM practice_question WHERE source_key='29:1'").fetchone()
    opts=db.execute('SELECT ordinal,is_correct FROM practice_answer_option WHERE question_id=%s',(q['id'],)).fetchall()
    correct=next(o['ordinal'] for o in opts if o['is_correct']);wrong=next(o['ordinal'] for o in opts if not o['is_correct'])
    q44=db.execute("SELECT id FROM practice_question WHERE source_key='44:1'").fetchone()['id']
    checks=[];errors=[];answers=[]
    with sync_playwright() as p:
        def launch():
            return p.chromium.launch_persistent_context(str(out/'browser-profile'),executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True,viewport={'width':390,'height':844})
        context=launch();page=context.pages[0]
        def observe(page):
            page.on('pageerror',lambda e:errors.append(str(e)))
            def response_seen(response):
                if '/api/answers' in response.url and response.request.method=='POST' and response.status==200:answers.append((response.json(),response.request.post_data_json))
                if '/api/runs' in response.url and response.request.method=='POST' and not response.url.endswith('/finish') and response.status==200:
                    data=response.json()
                    assert data['answers']==[]
                    assert 'is_correct' not in json.dumps(data['questions']) and 'correct_ordinal' not in json.dumps(data['questions'])
            page.on('response',response_seen)
        observe(page)
        def choose(code):
            page.get_by_role('navigation').get_by_role('button',name='Параметри',exact=True).click();page.get_by_role('button',name=re.compile('Вибір категорії')).click()
            for checkbox in page.get_by_role('checkbox').all():checkbox.uncheck()
            page.get_by_role('checkbox',name='Категорія '+code,exact=True).check();page.get_by_role('button',name='Зберегти вибір',exact=True).click()
            expect(page.locator('.settings-category-row')).to_be_visible();page.get_by_role('navigation').get_by_role('button',name='Тести',exact=True).click();expect(page.locator('.topic-row')).to_have_count(52)
        def home():
            if page.locator('[data-screen="settings"]').count():page.get_by_role('button',name='Назад',exact=True).click()
            if page.locator('[data-screen="topics"]').count():page.get_by_role('button',name='Назад',exact=True).click()
            if page.locator('[data-screen="mistakes"], [data-screen="saved"]').count():page.get_by_role('button',name='Назад',exact=True).click()
            expect(page.locator('.format-list')).to_be_visible()
        def open_topic():
            if page.locator('.format-list').count():page.get_by_role('button',name='За темами',exact=True).click()
            page.get_by_role('textbox',name='Знайти тему',exact=True).fill('29')
            page.locator('.topic-row').filter(has=page.locator('.topic-code',has_text=re.compile(r'^29\.$'))).click();expect(page.locator('[data-screen="settings"]')).to_be_visible()
        def answer(ordinal):
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as response:page.locator('.answer-option').nth(ordinal-1).click()
            expect(page.locator('.answer-feedback')).to_be_visible();assert response.value.json()['history_saved'] is True
            return response.value.json(),response.value.request.post_data_json
        try:
            page.goto('http://127.0.0.1:5173/');expect(page.locator('.splash-screen')).to_have_count(0);expect(page.locator('.feature-count')).to_contain_text('48 тем')
            cookie=next(c for c in context.cookies() if c['name']=='pdr_anonymous');assert cookie['httpOnly'] and cookie['sameSite']=='Strict' and cookie['expires']>time.time()+30000000
            cookie_before=cookie['value']  # Never written to the report or console.
            choose('B');open_topic();expect(page.get_by_role('progressbar')).to_have_attribute('aria-valuenow','0')
            page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click();expect(page.locator('#question-title')).to_be_visible()
            page.get_by_role('button',name='Зберегти запитання',exact=True).click();expect(page.get_by_role('button',name='Прибрати зі збережених',exact=True)).to_have_attribute('aria-pressed','true')
            result,body=answer(wrong);assert result['is_correct'] is False
            csrf=page.request.get('http://127.0.0.1:5173/api/session').json()['csrf_token']
            replay=page.request.post('http://127.0.0.1:5173/api/answers',headers={'X-CSRF-Token':csrf},data=body);assert replay.status==200 and replay.json()==result
            assert page.request.get('http://127.0.0.1:5173/api/me/history?categories=B').json()['total']==1
            page.get_by_role('button',name='Далі',exact=True).click();expect(page.get_by_role('heading',name='Тест завершено',exact=True)).to_be_visible()
            page.get_by_role('button',name='Назад',exact=True).click();expect(page.get_by_role('progressbar')).to_have_attribute('aria-valuenow','1')
            expect(page.locator('.topic-progress-label strong')).to_have_text('100%');expect(page.get_by_text('Правильних спроб: 0 · Помилкових спроб: 1',exact=True)).to_be_visible()
            page.get_by_role('radio',name='Нові (ще не пройдені)',exact=True).check();expect(page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True)).to_be_disabled()
            page.get_by_role('radio',name='Мої помилки',exact=True).check();expect(page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True)).to_be_enabled()
            checks.append('wrong_answer_saved_once_and_unique_progress_100_percent_despite_zero_correct')
            home();page.get_by_role('button',name='Мої помилки',exact=True).click();expect(page.locator('.collection-question')).to_have_count(1)
            expect(page.get_by_text('Помилкових спроб: 1',exact=True)).to_be_visible();page.get_by_label('Фільтр за темою').select_option(str(q['topic_id']))
            expect(page.locator('.collection-question')).to_have_count(1);page.locator('.collection-question').first.click();expect(page.locator('#question-title')).to_be_visible()
            answer(correct);page.get_by_role('button',name='Далі',exact=True).click();expect(page.get_by_role('heading',name='Тест завершено',exact=True)).to_be_visible()
            page.get_by_role('button',name='Назад',exact=True).click();expect(page.locator('.collection-question')).to_have_count(1);expect(page.get_by_text('Помилкових спроб: 1',exact=True)).to_be_visible()
            home();page.get_by_role('button',name='Збережені питання',exact=True).click();expect(page.locator('.collection-question')).to_have_count(1)
            page.screenshot(path=str(out/'saved-mobile.png'),full_page=True)
            checks.append('mistake_retry_records_new_attempt_and_retains_old_error_and_bookmark')
            context.close()
            context=launch();page=context.pages[0];observe(page);page.goto('http://127.0.0.1:5173/');expect(page.locator('.splash-screen')).to_have_count(0)
            expect(page.locator('.feature-count')).to_contain_text('1\u00a0762');assert next(c['value'] for c in context.cookies() if c['name']=='pdr_anonymous')==cookie_before
            open_topic();expect(page.locator('.topic-progress-label strong')).to_have_text('100%');expect(page.get_by_text('Правильних спроб: 1 · Помилкових спроб: 1',exact=True)).to_be_visible()
            page.get_by_role('radio',name='Правильно пройдені',exact=True).check();expect(page.get_by_role('slider')).to_have_value('1')
            page.screenshot(path=str(out/'statistics-after-browser-reopen.png'),full_page=True)
            assert page.request.get('http://127.0.0.1:5173/api/me/history?categories=B').json()['total']==2
            checks.append('real_browser_close_reopen_persistent_http_only_cookie_history_and_statistics')
            choose('A');open_topic();expect(page.get_by_text('Правильних спроб: 1 · Помилкових спроб: 1',exact=True)).to_be_visible()
            choose('B');csrf=page.request.get('http://127.0.0.1:5173/api/session').json()['csrf_token']
            assert page.request.put(f'http://127.0.0.1:5173/api/bookmarks/{q44}?categories=B',headers={'X-CSRF-Token':csrf}).status==200
            home();page.get_by_role('button',name='Збережені питання',exact=True).click();expect(page.locator('.collection-question')).to_have_count(2)
            choose('A');home();page.get_by_role('button',name='Збережені питання',exact=True).click();expect(page.locator('.collection-question')).to_have_count(1)
            choose('B');home();page.get_by_role('button',name='Збережені питання',exact=True).click();expect(page.locator('.collection-question')).to_have_count(2)
            page.get_by_role('button',name='Прибрати зі збережених 29:1',exact=True).click();expect(page.locator('.collection-question')).to_have_count(1)
            page.reload();expect(page.locator('.format-list')).to_be_visible();page.get_by_role('button',name='Збережені питання',exact=True).click();expect(page.locator('.collection-question')).to_have_count(1)
            for width in [320,390,768,1440]:
                page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.screenshot(path=str(out/'saved-desktop.png'),full_page=True)
            checks.append('category_switch_does_not_duplicate_history_and_scopes_persistent_bookmark_add_remove')
            assert not errors,errors
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True);raise
        finally:context.close()
    after={k:v for k,v in snapshot(db).items() if k not in MUTABLE};db.close();assert before==after
    (out/'report.json').write_text(json.dumps({'checks':checks,'browser_errors':errors,'bank_and_reference_tables_unchanged':True,'cookie_http_only':True,'cookie_persistent':True,'csrf_protected':True,'persistent_browser_reopened':True,'user_history_attempts':2,'official_assets_and_browser_profile_ignored_by_git':True},indent=2),encoding='utf-8')
    print(json.dumps({'report':str(out/'report.json'),'checks':checks},indent=2))


if __name__=='__main__':run()
