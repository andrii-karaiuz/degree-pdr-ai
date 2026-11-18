"""Actual imported lists in an isolated API/Chrome profile, no production calls."""
import json,sys
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from owner_ranking_import_isolated import connect,DATABASE,OUT
BASE='http://127.0.0.1:5198'
ALL=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']


def main():
    folder=OUT/'browser';folder.mkdir(exist_ok=True)
    with connect() as c:
        ratings=c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
        video_school=c.execute("SELECT question_id FROM hardest_editorial_member WHERE collection='author' AND evidence::text LIKE '%PgW2PEgoUnA%' ORDER BY question_id").fetchall()
    assert video_school
    report={'passed':False,'database':DATABASE,'errors':[],'production_requests':[],'collections':{},'widths':[320,390,768,1440]}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        for categories in (ALL,['B'],['A']):
            for collection in ('main','author'):
                context=browser.new_context(viewport={'width':390,'height':900})
                context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
                csrf=context.request.get(BASE+'/api/session').json()['csrf_token'];headers={'X-CSRF-Token':csrf}
                assert context.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':categories,'auto_advance':False,'color_scheme':'light'}).ok
                suffix='?'+urlencode([('categories',c) for c in categories])
                path='/api/difficult-questions' if collection=='main' else '/api/editorial-questions'
                response=context.request.get(BASE+path+suffix);assert response.ok
                data=response.json();expected={q['id'] for q in data['items']}
                assert len(expected)==data['total'] and (len(expected)==100 if categories==ALL else len(expected)<=100)
                for hidden in ('is_correct','correct_ordinal','question_sha256','youtube_id','approval_export'):
                    assert hidden not in response.text(),hidden
                with connect() as c:
                    actual={r['question_id'] for r in c.execute('SELECT s.question_id FROM hardest_collection_state s WHERE collection=%s AND question_matches_categories(question_id,%s::text[])',(collection,categories)).fetchall()}
                assert expected==actual
                page=context.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
                page.on('request',lambda r:report['production_requests'].append(r.url) if ':8000/' in r.url or ':5173/' in r.url else None)
                page.goto(BASE);expect(page.get_by_role('button',name='Авторський вибір',exact=True)).to_have_count(0)
                page.get_by_role('button',name='100 найпоширеніших помилок',exact=True).click()
                if collection=='author':page.get_by_role('button',name='За версією автошколи',exact=True).click()
                expect(page.locator('.collection-list article')).to_have_count(len(expected))
                if categories==ALL:
                    for width in report['widths']:
                        page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                        page.screenshot(path=str(folder/f'{collection}-{width}.png'))
                with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as captured:
                    page.get_by_role('button',name='Пройти всі',exact=True).click()
                created=captured.value.json();assert set(captured.value.request.post_data_json['question_ids'])==expected
                assert {q['id'] for q in created['questions']}==expected
                expect(page.locator('[data-screen="quiz"]')).to_be_visible()
                expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
                first=created['questions'][0]
                if collection=='author' and categories==ALL:
                    target=next(r['question_id'] for r in video_school if r['question_id'] in expected)
                    index=next(i for i,q in enumerate(created['questions']) if q['id']==target)
                    page.get_by_role('button',name=f'Перейти до запитання {index+1}',exact=True).click();first=created['questions'][index]
                endpoint=f"/api/runs/{created['id']}/questions/{first['id']}/explanation"
                assert context.request.get(BASE+endpoint).status==403
                if categories==ALL:
                    page.locator('.answer-option').first.click()
                    expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_enabled()
                    page.get_by_role('button',name='Пояснення',exact=True).click();expect(page.locator('.question-explanation')).to_be_visible()
                    payload=context.request.get(BASE+endpoint);assert payload.ok
                    if collection=='author':
                        sources=payload.json()['video_sources'];assert any(s['youtube_id']=='PgW2PEgoUnA' for s in sources)
                        expect(page.get_by_role('complementary',name='Відеоджерела добірки').locator('a[href*="PgW2PEgoUnA"]')).to_have_count(1)
                    page.screenshot(path=str(folder/f'{collection}-after-answer.png'))
                page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Результати',exact=True).click()
                expect(page.locator('[data-screen="results"]')).to_be_visible();page.get_by_role('button',name='Назад',exact=True).click()
                expect(page.locator(f'[data-screen="{"author" if collection=="author" else "difficult"}"]')).to_be_visible()
                report['collections'][collection+('-all' if categories==ALL else '-'+','.join(categories))]={'count':len(expected),'training_started':True,'category_ids_exact':True,'answer_gate':True}
                if collection=='author' and categories==ALL:
                    exam=context.request.post(BASE+'/api/exams',headers=headers,data={'request_id':str(uuid4()),'category':'B'});assert exam.ok,exam.text()
                    eid=exam.json()['id']
                    try:
                        assert context.request.get(BASE+'/api/difficult-questions?categories=B').status==403
                        assert context.request.get(BASE+'/api/editorial-questions?categories=B').status==403
                        assert context.request.get(BASE+endpoint).status==403
                    finally:assert context.request.post(BASE+f'/api/exams/{eid}/finish',headers=headers).ok
                    report['active_exam_blocks_collections_and_explanations']=True
                context.close()
        browser.close()
    with connect() as c:assert ratings==c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
    assert not report['errors'] and not report['production_requests'],report
    report.update(passed=True,test_answers_did_not_affect_ratings=True,new_editorial_video_source_visible_after_answer=True)
    (OUT/'browser-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
