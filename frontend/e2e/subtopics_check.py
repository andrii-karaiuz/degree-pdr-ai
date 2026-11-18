"""Real Chrome checks for additive road-sign subtopics and persisted progress."""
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
    out=ROOT/'database/generated/frontend-validation'/('subtopics-run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True)
    db=psycopg.connect(**Settings().connection_kwargs(),row_factory=dict_row,autocommit=True);before=bank_snapshot(db)
    expected={'33.1':83,'33.2':28,'33.3':92,'33.4':30,'33.5':86,'33.6':6,'33.7':26,'33.8':6}
    errors=[];runs=[];checks=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        page=browser.new_page(viewport={'width':390,'height':844})
        page.add_init_script("localStorage.setItem('pdr:categories:v1','[\"B\"]');sessionStorage.setItem('pdr:splash:seen','1')")
        page.on('pageerror',lambda e:errors.append(str(e)))
        def seen(r):
            if r.status==200 and r.url.endswith('/api/runs') and r.request.method=='POST':runs.append(r.json())
        page.on('response',seen)
        def api(path):return page.request.get('http://127.0.0.1:5173'+path).json()
        def row(code):return page.locator('.topic-row').filter(has=page.locator('.topic-code',has_text=re.compile('^'+re.escape(code)+r'\.$')))
        try:
            page.goto('http://127.0.0.1:5173');page.get_by_role('button',name='За темами',exact=True).click()
            expect(page.locator('.topic-row')).to_have_count(52)
            topics=api('/api/me/topics?categories=B')
            assert sum(t['question_count'] for t in topics)==1762
            for code,n in expected.items():
                t=next(t for t in topics if t['code']==code)
                assert t['question_count']==n
                expect(row(code).get_by_role('progressbar')).to_have_attribute('aria-valuemax',str(n))
            for code,n in {'8.1':84,'8.2':7,'16.1':34,'16.2':109}.items():
                assert next(t for t in topics if t['code']==code)['question_count']==n
            page.get_by_role('textbox',name='Знайти тему',exact=True).fill('33.')
            expect(page.locator('.topic-row')).to_have_count(8)
            for width in [390,1440]:
                page.set_viewport_size({'width':width,'height':900})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                page.screenshot(path=str(out/f'subtopics-{width}.png'),full_page=True)
            checks.append('all_subtopics_real_counts_progress_and_responsive_separate_rows')
            page.set_viewport_size({'width':390,'height':844})
            for code in expected:
                row(code).click();expect(page.locator('[data-screen="settings"]')).to_be_visible()
                page.get_by_role('slider').fill('1')
                with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as started:
                    page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click()
                assert started.value.status==200
                current_run=started.value.json();q=current_run['questions'][0]
                expect(page.locator('#question-title')).to_have_text(q['body'])
                assert 'correct_ordinal' not in q and 'is_correct' not in json.dumps(q)
                page.wait_for_function("[...document.querySelectorAll('.question-images img')].every(i=>i.complete&&i.naturalWidth>0)")
                if code=='33.1':page.get_by_role('button',name='Зберегти запитання',exact=True).click()
                ordinal=db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct=%s ORDER BY ordinal LIMIT 1',(q['id'],code!='33.1')).fetchone()['ordinal']
                with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as answer:
                    page.locator('.answer-option').nth(ordinal-1).click()
                result=answer.value.json()
                assert result['question_id']==q['id'] and result['is_correct']==(code!='33.1'),{'run':current_run['id'],'expected_question':q['id'],'result':result}
                assert result['history_saved'];expect(page.locator('.answer-feedback')).to_be_visible()
                page.get_by_role('button',name='Далі',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
                page.get_by_role('button',name='Обрати іншу тему',exact=True).click()
                expect(row(code).get_by_role('progressbar')).to_have_attribute('aria-valuenow','1')
            checks.append('quiz_in_all_eight_groups_images_grading_results_and_progress')
            page.reload();page.get_by_role('button',name='За темами',exact=True).click()
            fresh=api('/api/me/topics?categories=B')
            assert all(next(t for t in fresh if t['code']==code)['answered_unique']==1 for code in expected)
            assert api('/api/me/history?categories=B')['total']==8
            mistakes=api('/api/me/questions?categories=B&selection_filter=mistakes')
            assert mistakes['total']==1 and mistakes['items'][0]['id']==runs[0]['questions'][0]['id'],{'mistakes':mistakes,'first_run':runs[0]['id'],'first_question':runs[0]['questions'][0]['id']}
            saved=api('/api/me/questions?categories=B&selection_filter=saved')
            assert saved['total']==1 and saved['items'][0]['id']==runs[0]['questions'][0]['id']
            other=api('/api/me/topics?categories=A')
            assert all(next(t for t in other if t['code']==code)['answered_unique']==1 for code in expected)
            assert before==bank_snapshot(db)
            checks.append('reload_shared_category_history_mistakes_bookmarks_no_bank_changes')
            assert not errors,errors
            (out/'report.json').write_text(json.dumps({'checks':checks,'browser_errors':errors,'questions':2332,'road_sign_questions':357,'subtopics':expected,'test_runs':len(runs),'bank_unchanged':True},indent=2),encoding='utf8')
            print(str(out/'report.json'))
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True);raise
        finally:browser.close();db.close()

if __name__=='__main__':run()
