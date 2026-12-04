"""Real browser exams. Time manipulation is restricted to freshly created test run IDs."""
import json,sys,time
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from backend.app.config import Settings
from backend.app.exam_groups import group_for_topic,QUOTAS
from backend.tests.test_database_api import bank_snapshot


def run():
    out=ROOT/'database/generated/frontend-validation'/('exam-run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True,exist_ok=False)
    db=psycopg.connect(**Settings().connection_kwargs(write=True),autocommit=True,row_factory=dict_row);before=bank_snapshot(db)
    errors=[];checks=[];created=set();posts=[];last_answers=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);page=context.new_page()
        context.add_init_script("if(!localStorage.getItem('pdr:categories:v1'))localStorage.setItem('pdr:categories:v1','[\"B\"]');sessionStorage.setItem('pdr:splash:seen','1')")
        def observe(current):
            current.on('pageerror',lambda e:errors.append(str(e)))
            current.on('request',lambda r:posts.append(r.post_data_json) if r.method=='POST' and r.url.endswith('/api/exams') else None)
            def seen(response):
                if response.status==200 and response.request.method=='POST' and response.url.endswith('/api/exams'):created.add(response.json()['id'])
                if response.status==200 and response.request.method=='POST' and '/api/answers?' in response.url:last_answers.append((response.json(),response.request.post_data_json))
            current.on('response',seen)
        observe(page)
        def api(path):return page.request.get('http://127.0.0.1:5173'+path).json()
        def current():
            data=api('/api/exams/current');assert data is not None;return data
        def start(category=None):
            if page.locator('[data-screen="exam-results"]').count():page.get_by_role('button',name='Новий іспит',exact=True).click()
            expect(page.locator('[data-screen="exam-intro"]')).to_be_visible()
            if category:page.get_by_role('combobox',name='Одна категорія для іспиту',exact=True).select_option(category)
            page.get_by_role('button',name='ПОЧАТИ ІСПИТ',exact=True).click();expect(page.locator('[data-screen="exam-active"]')).to_be_visible();return current()
        def choose(exam,index,correct):
            page.get_by_role('button',name=f'Перейти до запитання {index+1}',exact=True).click()
            page.wait_for_function("[...document.querySelectorAll('.question-images img')].every(i=>i.complete&&i.naturalWidth>0)")
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), 'Question layout overflow'
            qid=exam['questions'][index]['id'];ordinal=db.execute('SELECT ordinal FROM answer_option WHERE question_id=%s AND is_correct=%s ORDER BY ordinal LIMIT 1',(qid,correct)).fetchone()['ordinal']
            with page.expect_response(lambda r:'/api/answers?' in r.url and r.request.method=='POST') as r:page.locator('.answer-option').nth(ordinal-1).click()
            assert r.value.status==200 and r.value.json()['is_correct']==correct
            page.wait_for_function("document.querySelector('[data-screen=\"exam-results\"]') || Boolean(document.querySelector('.answer-feedback'))")
        try:
            page.goto('http://127.0.0.1:5173/');page.get_by_role('button',name='Іспит',exact=True).click();expect(page.locator('[data-screen="exam-intro"]')).to_be_visible()
            expect(page.get_by_text('Це навчальний режим, а не офіційний іспит МВС.',exact=True)).to_have_count(0)
            assert page.get_by_role('combobox').get_attribute('multiple') is None
            page.get_by_role('combobox').select_option('D')
            for width in [320,390,1440]:
                page.set_viewport_size({'width':width,'height':900});page.evaluate('scrollTo(0,0)');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(out/f'intro-{width}.png'))
            page.set_viewport_size({'width':390,'height':844})
            def lose_start(route):
                response=route.fetch();assert response.status==200;created.add(response.json()['id']);route.abort('failed')
            page.route('**/api/exams',lose_start,times=1)
            first=start();assert first['exam']['category_code']=='D';assert first['id'] in created;assert len(first['questions'])==len({q['id'] for q in first['questions']})==20
            assert not {'53:39','54:24'}&{q['source_key'] for q in first['questions']};assert 'correct_ordinal' not in json.dumps(first['questions'])
            rows=db.execute('SELECT t.code,t.title FROM active_question q JOIN topic t ON t.id=q.topic_id WHERE q.id=ANY(%s)',([q['id'] for q in first['questions']],)).fetchall();assert Counter(group_for_topic(r['code'],r['title']) for r in rows)==Counter(QUOTAS)
            choose(first,0,False);choose(first,1,False);page.get_by_role('button',name='Далі',exact=True).click();expect(page.locator('.quiz-counter')).to_have_text('3 / 20')
            csrf=api('/api/session')['csrf_token'];body=last_answers[0][1]
            retry=page.request.post('http://127.0.0.1:5173/api/answers?mode=exam&categories=D',headers={'X-CSRF-Token':csrf},data=body);assert retry.status==200 and retry.json()==last_answers[0][0]
            page.reload();expect(page.locator('[data-screen="exam-active"]')).to_be_visible();restored=current();assert restored['id']==first['id'] and restored['exam']['deadline_at']==first['exam']['deadline_at'];assert len(restored['answers'])==2;expect(page.locator('.quiz-counter')).to_have_text('3 / 20');assert len(created)==1
            new_page=context.new_page();observe(new_page);new_page.goto('http://127.0.0.1:5173/');expect(new_page.locator('[data-screen="exam-active"]')).to_be_visible();page.close();page=new_page
            assert current()['id']==first['id'] and len(posts)==1
            page.get_by_role('button',name='Перейти до запитання 1',exact=True).click();expect(page.locator('.answer-option').first).to_be_disabled()
            page.screenshot(path=str(out/'active-mobile.png'))
            for index in range(2,20):choose(first,index,True)
            expect(page.get_by_role('heading',name='Іспит складено',exact=True)).to_be_visible();expect(page.locator('.result-stats strong').nth(0)).to_have_text('18');expect(page.locator('.result-stats strong').nth(1)).to_have_text('2');expect(page.locator('.result-stats strong').nth(2)).to_have_text('0')
            expect(page.locator('.exam-review')).to_have_count(2);page.locator('.exam-review summary').first.click();expect(page.locator('.exam-review').first.locator('.answer-option.correct')).to_have_count(1)
            page.screenshot(path=str(out/'passed-mobile.png'),full_page=True)
            assert api('/api/me/history?categories=D')['total']==20
            checks.append('single_category_exact_quotas_no_external_keys_lost_start_reload_new_tab_fixed_deadline_and_pass_with_two_errors')
            second=start()
            for index in range(3):choose(second,index,False)
            expect(page.get_by_role('heading',name='Іспит не складено',exact=True)).to_be_visible();expect(page.locator('.result-stats strong').nth(1)).to_have_text('3');expect(page.locator('.result-stats strong').nth(2)).to_have_text('17')
            assert api('/api/exams/'+second['id'])['exam']['finish_reason']=='third_error'
            checks.append('third_error_ends_exam_and_does_not_count_unanswered_as_errors')
            third=start('B');assert third['id'] in created
            db.execute("UPDATE learning_run SET started_at=clock_timestamp()-interval '20 minutes 1 second' WHERE id=%s",(third['id'],))
            db.execute("UPDATE exam_attempt SET deadline_at=(SELECT started_at+interval '20 minutes' FROM learning_run WHERE id=%s) WHERE run_id=%s",(third['id'],third['id']))
            page.reload();expect(page.get_by_role('heading',name='Іспит не складено',exact=True)).to_be_visible();expect(page.get_by_text('20:00',exact=True)).to_be_visible();expect(page.locator('.result-stats strong').nth(1)).to_have_text('0');expect(page.locator('.result-stats strong').nth(2)).to_have_text('20')
            assert api('/api/exams/'+third['id'])['exam']['finish_reason']=='timeout'
            checks.append('expired_server_deadline_restores_failed_result_after_reload_without_reset_or_late_answers')
            fourth=start();choose(fourth,0,True)
            page.get_by_role('button',name='На головний екран «Тести»',exact=True).click();expect(page.get_by_role('dialog')).to_be_visible();page.get_by_role('button',name='Продовжити тест',exact=True).click();expect(page.locator('[data-screen="exam-active"]')).to_be_visible()
            page.get_by_role('button',name='Теорія',exact=True).click();expect(page.get_by_role('dialog')).to_be_visible();page.get_by_role('button',name='Результати',exact=True).click();expect(page.get_by_role('heading',name='Іспит не складено',exact=True)).to_be_visible();expect(page.locator('.result-stats strong').nth(0)).to_have_text('1');expect(page.locator('.result-stats strong').nth(2)).to_have_text('19')
            fifth=start();page.wait_for_function('Boolean(history.state?.__degreeQuizGuard)');page.go_back();expect(page.get_by_role('dialog')).to_be_visible();page.get_by_role('button',name='Продовжити тест',exact=True).click()
            page.get_by_role('button',name='На головний екран «Тести»',exact=True).click();page.get_by_role('button',name='Вийти',exact=True).click();expect(page.locator('.format-list')).to_be_visible();assert api('/api/exams/'+fifth['id'])['exam']['finish_reason']=='voluntary'
            assert page.evaluate("localStorage.getItem('pdr:categories:v1')")=='["B"]'
            page.get_by_role('button',name='Іспит',exact=True).click();expect(page.locator('[data-screen="exam-intro"]')).to_be_visible();expect(page.locator('.exam-history .topic-row')).to_have_count(5)
            history=api('/api/exams/history');assert len(history)==5 and len(created)==5
            assert api('/api/me/history?categories=B&categories=D')['total']==24
            assert not errors,errors
            checks.append('voluntary_results_header_and_bottom_tab_guards_browser_back_history_personal_statistics_and_immediate_retakes')
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True);raise
        finally:
            # Close only exams created by this test if an assertion interrupted it.
            for identity in created:
                with db.transaction():
                    r=db.execute('SELECT * FROM learning_run WHERE id=%s FOR UPDATE',(identity,)).fetchone()
                    if r:
                        from backend.app.exam_state import settle_exam
                        settle_exam(db,r,voluntary=True)
            browser.close()
    assert before==bank_snapshot(db);db.close()
    report={'checks':checks,'browser_errors':errors,'created_test_exams':len(created),'saved_test_answers':24,'bank_tables_unchanged':True,'real_deadline_minutes':20,'test_timeout_method':'Shifted timestamps only for a freshly created test exam','viewports':[320,390,1440]}
    (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps({'report':str(out/'report.json'),**report},indent=2))


if __name__=='__main__':run()
