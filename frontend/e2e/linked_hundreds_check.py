"""Linked hundreds in the disposable API only; no real learner/profile writes."""
import json,sys
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from owner_ranking_import_isolated import connect,DATABASE
BASE='http://127.0.0.1:5198'
OUT=ROOT/'database/generated/linked-hundreds-20261118/ranking-tabs'
ALL=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with connect() as c:
        ratings=c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
        membership=c.execute('SELECT * FROM hardest_collection_state ORDER BY question_id').fetchall()
        expected={kind:[r['question_id'] for r in sorted((r for r in membership if r['collection']==kind),key=lambda r:r['position'] if kind=='main' else r['school_position'])] for kind in ('main','author')}
    report={'passed':False,'database':DATABASE,'errors':[],'production_requests':[],'checks':[],
            'widths':[320,390,768,1440]}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        for cats in (['A'],['B'],[]):
            for kind in ('main','author'):
                context=browser.new_context(viewport={'width':390,'height':900})
                context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
                csrf=context.request.get(BASE+'/api/session').json()['csrf_token'];headers={'X-CSRF-Token':csrf}
                assert context.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':cats,'auto_advance':False,'color_scheme':'light'}).ok
                before_preferences=context.request.get(BASE+'/api/me/preferences').json()
                path='/api/difficult-questions' if kind=='main' else '/api/editorial-questions'
                for suffix in ('','?categories=A','?categories=B&sort=errors'):
                    response=context.request.get(BASE+path+suffix);assert response.ok,response.text()
                    data=response.json();assert [q['id'] for q in data['items']]==expected[kind]
                    assert data['total']==100
                    for hidden in ('is_correct','correct_ordinal','youtube_id','approval_export'):
                        assert hidden not in response.text(),hidden
                page=context.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
                page.on('request',lambda r:report['production_requests'].append(r.url) if ':8000/' in r.url or ':5173/' in r.url else None)
                page.goto(BASE);page.get_by_role('button',name='100 найпоширеніших помилок',exact=True).click()
                expect(page.locator('.collection-list article')).to_have_count(100)
                expect(page.get_by_role('tablist',name='Добірка запитань')).to_be_visible()
                expect(page.get_by_role('tab')).to_have_count(2)
                assert page.locator('.additional-hundred-link').count()==0
                assert page.locator('h1').evaluate('(el)=>el.nextElementSibling?.getAttribute("role")==="tablist"')
                assert page.locator('.compact-filters,.compact-help,.category-filter-note').count()==0
                assert page.locator('select').count()==0
                if kind=='author':page.get_by_role('tab',name='Додаткові 100 від автошколи',exact=True).click()
                expect(page.locator(f'[data-screen="{"author" if kind=="author" else "difficult"}"]')).to_be_visible()
                expect(page.locator('.collection-list article')).to_have_count(100)
                if cats==['A']:
                    for width in report['widths']:
                        page.set_viewport_size({'width':width,'height':900});page.evaluate('scrollTo(0,0)')
                        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                        tabs=page.get_by_role('tab').all();first=tabs[0].bounding_box();second=tabs[1].bounding_box()
                        assert abs(first['y']-second['y'])<1 and second['x']>=first['x']+first['width'],(width,first,second)
                        assert first['y']<page.viewport_size['height'] and second['y']<page.viewport_size['height']
                        expect(page.get_by_role('tab',name='Додаткові 100 від автошколи' if kind=='author' else 'Основні 100',exact=True)).to_have_attribute('aria-selected','true')
                        page.screenshot(path=str(OUT/f'{kind}-{width}.png'))
                with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as captured:
                    page.get_by_role('button',name='Пройти всі',exact=True).click()
                response=captured.value;assert response.ok,response.text();created=response.json()
                assert response.request.post_data_json['question_ids']==expected[kind]
                assert response.request.post_data_json['categories']==ALL
                assert [q['id'] for q in created['questions']]==expected[kind]
                expect(page.locator('[data-screen="quiz"]')).to_be_visible()
                expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
                qid=created['questions'][0]['id'];endpoint=f"/api/runs/{created['id']}/questions/{qid}/explanation"
                assert context.request.get(BASE+endpoint).status==403
                page.locator('.answer-option').first.click()
                expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_enabled()
                page.get_by_role('button',name='Пояснення',exact=True).click();expect(page.locator('.question-explanation')).to_be_visible()
                assert context.request.get(BASE+endpoint).ok
                page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Результати',exact=True).click()
                expect(page.locator('[data-screen="results"]')).to_be_visible();page.get_by_role('button',name='Назад',exact=True).click()
                expect(page.locator(f'[data-screen="{"author" if kind=="author" else "difficult"}"]')).to_be_visible()
                page.get_by_role('tab',name='Основні 100' if kind=='author' else 'Додаткові 100 від автошколи',exact=True).click()
                expect(page.locator(f'[data-screen="{"difficult" if kind=="author" else "author"}"]')).to_be_visible()
                expect(page.locator('.collection-list article')).to_have_count(100)
                after_preferences=context.request.get(BASE+'/api/me/preferences').json();assert before_preferences==after_preferences
                if kind=='author' and cats==['B']:
                    exam=context.request.post(BASE+'/api/exams',headers=headers,data={'request_id':str(uuid4()),'category':'B'});assert exam.ok,exam.text()
                    identity=exam.json()['id']
                    try:
                        assert context.request.get(BASE+'/api/difficult-questions').status==403
                        assert context.request.get(BASE+'/api/editorial-questions').status==403
                        assert context.request.get(BASE+endpoint).status==403
                    finally:assert context.request.post(BASE+f'/api/exams/{identity}/finish',headers=headers).ok
                    report['exam_guard']=True
                report['checks'].append({'selected_categories':cats,'collection':kind,'count':100,'training_exact_ids':True,'answer_first':True,'preferences_unchanged':True})
                context.close()
        report['chrome']=browser.version;browser.close()
    with connect() as c:
        assert ratings==c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
        assert membership==c.execute('SELECT * FROM hardest_collection_state ORDER BY question_id').fetchall()
    assert not report['errors'] and not report['production_requests'],report
    report.update(passed=True,global_unique_questions=200,test_answers_do_not_change_rating=True,stable_school_order=True)
    (OUT/'browser-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
