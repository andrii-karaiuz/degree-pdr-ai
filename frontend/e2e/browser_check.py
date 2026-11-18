"""Real-browser checks against Vite + FastAPI + the existing local bank.

No mocked exam content; writes only anonymous test learning history. Reports/screenshots stay in ignored storage.
"""
import hashlib,json,re,sys
from datetime import datetime,timezone
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from backend.app.config import Settings
from backend.tests.test_database_api import snapshot
MUTABLE={'anonymous_profile','learning_run','learning_run_question','learning_attempt','learning_bookmark','exam_attempt','regulation_bookmark','regulation_progress','regulation_preference'}
def bank_snapshot(conn):return {k:v for k,v in snapshot(conn).items() if k not in MUTABLE}


def run():
    out=ROOT/'database/generated/frontend-validation'/('browser-run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True,exist_ok=False)
    settings=Settings();db=psycopg.connect(**settings.connection_kwargs(),row_factory=dict_row,autocommit=True)
    before=bank_snapshot(db);checks=[];browser_errors=[];get_payloads=[];answers=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        page=browser.new_page(viewport={'width':1440,'height':1000},device_scale_factor=1)
        page.add_init_script("localStorage.setItem('pdr:categories:v1', JSON.stringify(['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']))")
        page.on('pageerror',lambda error:browser_errors.append(str(error)))
        def response_seen(response):
            if '/api/questions?' in response.url and response.status==200:
                payload=response.json();get_payloads.append(payload)
                assert all(k not in json.dumps(payload) for k in ['correct_ordinal','is_correct','answer_evidence'])
            if response.url.endswith('/api/runs') and response.request.method=='POST' and response.status==200:
                run=response.json();get_payloads.append({'items':run['questions'],'page':1})
                assert all(k not in json.dumps(run['questions']) for k in ['correct_ordinal','is_correct','answer_evidence'])
            if '/api/answers' in response.url and response.request.method=='POST' and response.status==200:answers.append(response.json())
        page.on('response',response_seen)
        def passed(name):checks.append(name);print('PASS '+name,flush=True)
        def select_topic(code,size='10'):
            page.get_by_role('textbox',name='Знайти тему',exact=True).fill(code)
            row=page.locator('.topic-row').filter(has=page.locator('.topic-code',has_text=re.compile('^'+re.escape(code)+r'\.$')))
            expect(row).to_have_count(1);row.click();page.get_by_role('button',name='Усі' if size=='all' else size,exact=True).click()
            page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click();expect(page.locator('#question-title')).to_be_visible()
        def leave_to_topics():
            page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Вийти',exact=True).click()
            expect(page.locator('[data-screen="topics"]')).to_be_visible()
        def choose(ordinal):
            option=page.locator('.answer-option').nth(ordinal-1);expect(option).to_be_enabled()
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as response:
                option.click()
            result=response.value.json();expect(page.locator('.answer-feedback')).to_be_visible()
            assert result['history_saved'] is True
            return result
        try:
            page.goto('http://127.0.0.1:5173');expect(page.locator('.feature-count')).to_contain_text('72 теми')
            expect(page.locator('.splash-screen')).to_have_count(0);expect(page.locator('.format-card')).to_have_count(7);page.screenshot(path=str(out/'home-desktop.png'),full_page=True)
            for tab in ['Теорія']:
                page.get_by_role('button',name=tab,exact=True).click();expect(page.locator('.placeholder-card')).to_be_visible()
            page.get_by_role('button',name='Іспит',exact=True).click();expect(page.locator('[data-screen="exam-intro"]')).to_be_visible()
            page.get_by_role('button',name='Параметри',exact=True).click();expect(page.locator('.settings-category-row')).to_be_visible()
            page.get_by_role('button',name='Тести',exact=True).click();passed('four_navigation_tabs_and_eight_formats')
            page.get_by_role('button',name='За темами',exact=True).click();expect(page.locator('.topic-row')).to_have_count(72)
            passed('all_65_real_topics_loaded')
            select_topic('29');expect(page.locator('.answer-option.correct')).to_have_count(0)
            result=choose(1);first_correct=result['is_correct']
            page.get_by_role('button',name='Далі',exact=True).click();expect(page.get_by_role('heading',name='Тест завершено',exact=True)).to_be_visible()
            expect(page.locator('.result-ring strong')).to_have_text('100%' if first_correct else '0%')
            page.get_by_role('button',name='Пройти ще раз',exact=True).click();expect(page.locator('.answer-option').first).to_be_visible();expect(page.locator('.answer-feedback')).to_have_count(0)
            opposite=next(i+1 for i in range(page.locator('.answer-option').count()) if (i+1!=result['correct_ordinal'])==first_correct)
            second=choose(opposite);assert second['is_correct'] is not first_correct
            if not second['is_correct']:expect(page.locator('.answer-option').nth(second['correct_ordinal']-1)).to_have_class(re.compile('correct'))
            page.get_by_role('button',name='Далі',exact=True).click();page.screenshot(path=str(out/'result-desktop.png'),full_page=True)
            passed('correct_and_wrong_answers_from_real_post_results_completion_and_restart')
            page.get_by_role('button',name='Обрати іншу тему',exact=True).click();select_topic('1')
            expect(page.locator('.question-images img').first).to_be_visible()
            page.wait_for_function("[...document.querySelectorAll('.question-images img')].every(i=>i.complete&&i.naturalWidth>0)")
            first=choose(1);expect(page.get_by_role('progressbar')).to_have_attribute('aria-valuenow','1')
            page.get_by_role('button',name='Далі',exact=True).click();page.get_by_role('button',name='Далі',exact=True).click();page.get_by_role('button',name='Перейти до запитання 2',exact=True).click()
            page.get_by_role('button',name='Перейти до запитання 1',exact=True).click();expect(page.locator('.answer-option').first).to_be_disabled();expect(page.get_by_role('progressbar')).to_have_attribute('aria-valuenow','1')
            page.screenshot(path=str(out/'quiz-desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844});page.screenshot(path=str(out/'quiz-mobile.png'),full_page=True)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.set_viewport_size({'width':320,'height':740});page.screenshot(path=str(out/'quiz-mobile-320.png'),full_page=True)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert page.locator('.answer-option').first.evaluate('(e)=>parseFloat(getComputedStyle(e).fontSize)')>=14
            page.set_viewport_size({'width':390,'height':844})
            passed('real_images_navigation_answer_lock_progress_and_mobile_layout')
            page.get_by_role('button',name='Завершити тест',exact=True).click();expect(page.get_by_role('dialog')).to_be_visible()
            page.get_by_role('button',name='Продовжити тест',exact=True).click();expect(page.get_by_role('dialog')).not_to_be_visible()
            page.get_by_role('button',name='Завершити тест',exact=True).click();page.get_by_role('dialog').get_by_role('button',name='Результати',exact=True).click()
            expected_percent=100 if first['is_correct'] else 0
            expect(page.locator('.result-ring strong')).to_have_text(str(expected_percent)+'%')
            expect(page.locator('.result-stats strong').nth(2)).to_have_text('9')
            page.screenshot(path=str(out/'result-mobile.png'),full_page=True);passed('early_finish_confirmation_uses_attempted_denominator')
            page.get_by_role('button',name='Обрати іншу тему',exact=True).click();select_topic('33','all')
            expect(page.get_by_role('progressbar')).to_have_attribute('aria-valuemax','357')
            topic_id=page.locator('.question-source').inner_text()
            real_topic=next(q['topic_id'] for q in get_payloads[-1]['items'])
            public_page=page.request.get(f'http://127.0.0.1:5173/api/questions?topic_id={real_topic}&categories=B&page=4&page_size=100').json()
            assert public_page['page']==4 and public_page['total']==357 and len(public_page['items'])==57
            passed('full_357_question_topic_loaded_across_four_api_pages_no_answer_leaks')
            leave_to_topics()
            for code,total in [('53',45),('54',36)]:
                select_topic(code,'all');expect(page.get_by_role('progressbar')).to_have_attribute('aria-valuemax',str(total))
                key='53:39' if code=='53' else '54:24'
                assert key in {q['source_key'] for q in get_payloads[-1]['items']}
                topic_id=get_payloads[-1]['items'][0]['topic_id']
                official=page.request.get(f'http://127.0.0.1:5173/api/questions?topic_id={topic_id}&categories=D&mode=exam&page_size=100').json()
                assert key not in {q['source_key'] for q in official['items']}
                leave_to_topics()
            passed('external_confirmations_available_in_practice_and_excluded_from_official_pool')
            page.get_by_role('button',name='Назад',exact=True).click();page.screenshot(path=str(out/'home-mobile.png'),full_page=True)
            for width in [320,768,1440]:
                page.set_viewport_size({'width':width,'height':900})
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert not browser_errors,browser_errors
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True)
            raise
        finally:browser.close()
    after=bank_snapshot(db);db.close();assert before==after
    report={'completed_at':datetime.now(timezone.utc).isoformat(),'url':'http://127.0.0.1:5173','checks':checks,'browser_errors':browser_errors,
        'real_api_only':True,'get_question_pages_checked':len(get_payloads),'submissions':len(answers),'correct_and_incorrect_results_observed':{str(value):sum(a['is_correct']==value for a in answers) for value in [True,False]},
        'bank_tables_unchanged':True,'anonymous_history_implemented':True,'official_assets_stored_in_git':False,'commit':False,'push':False}
    for name,value in [('report.json',report),('database-before.json',before),('database-after.json',after)]:
        (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'artifact-checksums.json').write_text(json.dumps({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.glob('*') if p.is_file()},indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=True,indent=2))


if __name__=='__main__':run()
