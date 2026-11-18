"""Browser QA for the two collections. Uses only an isolated, synthetic import."""
import json,sys
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from editorial_ranking_isolated import connect,DATABASE
BASE='http://127.0.0.1:5190';OUT=ROOT/'database/generated/editorial-ranking/browser'
CATEGORIES=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with connect() as c:
        scores=c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
        assert c.info.dbname==DATABASE
    report={'passed':False,'database':DATABASE,'widths':[320,390,768,1440],'errors':[],'production_requests':[]}
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=b.new_context(viewport={'width':390,'height':900});context.add_init_script("if(window===window.top)sessionStorage.setItem('pdr:splash:seen','1')")
        token=context.request.get(BASE+'/api/session').json()['csrf_token'];headers={'X-CSRF-Token':token}
        assert context.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':CATEGORIES,'auto_advance':False,'color_scheme':'light'}).ok
        main=context.request.get(BASE+'/api/difficult-questions?'+('&'.join('categories='+c for c in CATEGORIES))).json()
        author=context.request.get(BASE+'/api/editorial-questions?'+('&'.join('categories='+c for c in CATEGORIES))).json()
        assert main['total']==100 and author['total']==1
        assert not {q['id'] for q in main['items']}&{q['id'] for q in author['items']}
        subset=context.request.get(BASE+'/api/difficult-questions?categories=B').json()
        assert {q['id'] for q in subset['items']}<={q['id'] for q in main['items']}
        page=context.new_page();expect.set_options(timeout=15000)
        page.on('pageerror',lambda e:report['errors'].append(str(e)))
        page.on('request',lambda r:report['production_requests'].append(r.url) if ':8000/' in r.url or ':5173/' in r.url else None)
        def widths(name):
            for width in report['widths']:
                page.set_viewport_size({'width':width,'height':900})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(name,width)
                page.screenshot(path=str(OUT/f'{name}-{width}.png'),full_page=False)
        page.goto(BASE);expect(page.locator('.format-row')).to_have_count(7);expect(page.get_by_role('button',name='Авторський вибір',exact=True)).to_have_count(0);widths('formats')
        page.get_by_role('button',name='100 найпоширеніших помилок',exact=True).click()
        expect(page.locator('.collection-list article')).to_have_count(100);widths('main')
        assert page.get_by_role('link',name='Переглянути джерело').count()==0
        expect(page.get_by_role('button',name='За версією застосунку',exact=True)).to_have_attribute('aria-pressed','true')
        page.get_by_role('button',name='За версією автошколи',exact=True).click()
        expect(page.locator('[data-screen="author"]')).to_be_visible()
        expect(page.locator('.collection-list article')).to_have_count(1);widths('author')
        expect(page.get_by_role('heading',name='100 найпоширеніших помилок',exact=True)).to_be_visible()
        expect(page.get_by_role('button',name='За версією автошколи',exact=True)).to_have_attribute('aria-pressed','true')
        assert page.get_by_text('Про рейтинг',exact=True).count()==0
        page.get_by_role('button',name='Пройти всі',exact=True).click()
        expect(page.locator('[data-screen="quiz"]')).to_be_visible()
        expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
        assert page.locator('.question-explanation').count()==0
        for im in page.locator('.question-images img').all():im.evaluate('(im)=>im.decode()')
        with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST'):page.locator('.answer-option').first.click()
        page.get_by_role('button',name='Пояснення',exact=True).click()
        expect(page.locator('.question-explanation')).to_be_visible();widths('author-after-answer')
        page.get_by_role('button',name='Далі',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
        page.get_by_role('button',name='Назад',exact=True).click();expect(page.locator('[data-screen="author"]')).to_be_visible()
        expect(page.get_by_role('button',name='За версією автошколи',exact=True)).to_have_attribute('aria-pressed','true')
        page.get_by_role('button',name='За версією застосунку',exact=True).click();expect(page.locator('.collection-list article')).to_have_count(100)
        with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as run:
            page.locator('.collection-question').first.click()
        expect(page.locator('[data-screen="quiz"]')).to_be_visible();assert run.value.request.post_data_json['question_ids']==[main['items'][0]['id']]
        expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
        page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Результати',exact=True).click()
        expect(page.locator('[data-screen="results"]')).to_be_visible();page.get_by_role('button',name='Назад',exact=True).click();expect(page.locator('[data-screen="difficult"]')).to_be_visible()
        report.update(passed=True,main_count=main['total'],author_count=author['total'],no_duplicates=True,
            categories_subset_only=True,answer_first=True,author_return=True,chrome=b.version)
        assert not report['errors'] and not report['production_requests']
        context.close();b.close()
    with connect() as c:assert scores==c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
    report['test_answers_did_not_affect_rating']=True
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
