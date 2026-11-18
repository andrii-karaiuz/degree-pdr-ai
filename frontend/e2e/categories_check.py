"""Real browser/API checks of persisted category selections; DB stays read-only."""
import json,re,sys
from datetime import datetime,timezone
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from backend.app.config import Settings
from backend.app.categories import VehicleCategory
from backend.tests.test_database_api import snapshot
MUTABLE={'anonymous_profile','learning_run','learning_run_question','learning_attempt','learning_bookmark','exam_attempt','regulation_bookmark','regulation_progress','regulation_preference'}
def bank_snapshot(conn):return {k:v for k,v in snapshot(conn).items() if k not in MUTABLE}


def run():
    out=ROOT/'database/generated/frontend-validation'/('categories-run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True,exist_ok=False)
    settings=Settings();db=psycopg.connect(**settings.connection_kwargs(),autocommit=True,row_factory=dict_row);before=bank_snapshot(db)
    codes=[c.value for c in VehicleCategory];checks=[];errors=[];topic_responses=[];question_responses=[];answer_responses=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':390,'height':844});page=context.new_page()
        page.on('pageerror',lambda e:errors.append(str(e)))
        def response_seen(response):
            if response.status!=200:return
            if '/api/topics' in response.url or '/api/me/topics' in response.url:topic_responses.append((response.url,response.json()))
            if '/api/questions?' in response.url:question_responses.append((response.url,response.json()))
            if response.url.endswith('/api/runs') and response.request.method=='POST':question_responses.append((response.request.post_data_json,{'items':response.json()['questions']}))
            if '/api/answers' in response.url:answer_responses.append((response.url,response.json()))
        page.on('response',response_seen)
        def settings_screen():
            page.get_by_role('navigation').get_by_role('button',name='Параметри',exact=True).click()
            page.get_by_role('button',name=re.compile('Вибір категорії')).click()
            expect(page.get_by_role('heading',name='Вибір категорії',exact=True)).to_be_visible()
        def choose(selected):
            settings_screen()
            for code in codes:page.get_by_role('checkbox',name='Категорія '+code,exact=True).set_checked(code in selected)
            page.get_by_role('button',name='Зберегти вибір',exact=True).click()
            expect(page.locator('.settings-category-row')).to_be_visible()
            expected=[c for c in codes if c in selected]
            page.wait_for_function('(codes)=>JSON.stringify(JSON.parse(localStorage.getItem("pdr:categories:v1")))===JSON.stringify(codes)',arg=expected)
            page.get_by_role('navigation').get_by_role('button',name='Тести',exact=True).click()
            expect(page.locator('.topic-row')).to_have_count(48 if not selected else 48+4*len({('A' if c in ['A','A1'] else 'B' if c in ['B','B1'] else 'C' if c in ['C','C1'] else 'D' if c in ['D','D1'] else 'T' if c=='T' else 'E') for c in selected}))
            assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        try:
            page.goto('http://127.0.0.1:5173/');expect(page.locator('.splash-screen')).to_have_count(0)
            expect(page.locator('.feature-count')).to_contain_text('1\u00a0697')
            page.get_by_role('button',name='За темами',exact=True).click();expect(page.locator('[data-screen="category-required"]')).to_be_visible()
            expect(page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True)).to_have_count(0)
            assert sum(t['question_count'] for t in topic_responses[-1][1])==1697
            checks.append('first_visit_common_only_no_assumed_default_category')
            summary=page.request.get('http://127.0.0.1:5173/api/categories').json()
            for code in codes:
                choose([code]);expected=next(s for s in summary if s['code']==code)
                assert len(topic_responses[-1][1])==expected['topic_count']
                assert sum(t['question_count'] for t in topic_responses[-1][1])==expected['question_count']
            checks.append('all_14_single_selections_real_filtered_topic_counts')
            choose(['A','B']);assert sum(t['question_count'] for t in topic_responses[-1][1])==1860
            choose(['A','A1']);assert sum(t['question_count'] for t in topic_responses[-1][1])==1795
            choose(codes);assert sum(t['question_count'] for t in topic_responses[-1][1])==2332
            checks.append('multiple_selections_union_and_overlapping_categories_deduplicated')
            choose(['B']);page.reload();expect(page.locator('.feature-count')).to_contain_text('1\u00a0762')
            assert 'categories=B' in topic_responses[-1][0]
            state=context.storage_state();reopened=browser.new_context(storage_state=state,viewport={'width':1440,'height':1000});newpage=reopened.new_page();newpage.goto('http://127.0.0.1:5173/')
            expect(newpage.locator('.feature-count')).to_contain_text('1\u00a0762');reopened.close()
            checks.append('selection_restores_after_reload_and_new_browser_context')
            settings_screen();expect(page.get_by_role('checkbox',name='Категорія B',exact=True)).to_be_checked()
            expect(page.locator('.category-detail small').first).to_contain_text('1\u00a0795')
            page.screenshot(path=str(out/'category-settings-mobile.png'),full_page=True)
            page.set_viewport_size({'width':1440,'height':1000});page.screenshot(path=str(out/'category-settings-desktop.png'),full_page=True)
            page.get_by_role('button',name='Скасувати',exact=True).click();page.get_by_role('navigation').get_by_role('button',name='Тести',exact=True).click()
            page.get_by_role('button',name='За темами',exact=True).click()
            page.get_by_role('textbox',name='Знайти тему',exact=True).fill('44')
            row=page.locator('.topic-row').filter(has=page.locator('.topic-code',has_text=re.compile(r'^44\.$')));row.click()
            page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click();expect(page.locator('#question-title')).to_be_visible()
            page.wait_for_function("[...document.querySelectorAll('.question-images img')].every(i=>i.complete&&i.naturalWidth>0)")
            expect(page.locator('.answer-option').first).to_be_enabled()
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as submitted:
                page.locator('.answer-option').first.click()
            submitted.value.finished();expect(page.locator('.answer-feedback')).to_be_visible()
            page.wait_for_timeout(50)
            assert question_responses[-1][0]['categories']==['B'] and 'categories=B' in answer_responses[-1][0]
            assert all(q['source_key'].startswith('44:') for q in question_responses[-1][1]['items'])
            settings_screen();page.get_by_role('checkbox',name='Категорія B',exact=True).uncheck();page.get_by_role('checkbox',name='Категорія A',exact=True).check()
            page.get_by_role('button',name='Зберегти вибір',exact=True).click();dialog=page.get_by_role('dialog');expect(dialog).to_be_visible()
            dialog.get_by_role('button',name='Продовжити тест',exact=True).click();assert page.evaluate('localStorage.getItem("pdr:categories:v1")')=='["B"]'
            page.get_by_role('button',name='Зберегти вибір',exact=True).click();page.get_by_role('dialog').get_by_role('button',name='Змінити категорії',exact=True).click()
            page.get_by_role('navigation').get_by_role('button',name='Тести',exact=True).click();expect(page.locator('.topic-row')).to_have_count(52)
            expect(page.locator('#question-title')).to_have_count(0)
            checks.append('filtered_specialty_quiz_post_and_confirmed_session_reset')
            assert not errors,errors
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True);raise
        finally:browser.close()
    after=bank_snapshot(db);db.close();assert before==after
    report={'checks':checks,'browser_errors':errors,'bank_tables_unchanged':True,'statistics':summary,
            'topic_api_responses':len(topic_responses),'question_pages_checked':len(question_responses),'answers_submitted':len(answer_responses)}
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'report':str(out/'report.json'),'checks':checks},indent=2))


if __name__=='__main__':run()
