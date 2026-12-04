"""Real Chrome; disposable API only. Never use real learner cookies/profiles."""
import json
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from improve_two_explanations import TEXTS, OUT
BASE='http://127.0.0.1:5189'


def main():
    folder=OUT/'browser';folder.mkdir(parents=True,exist_ok=True)
    report={'passed':False,'database':'degree_pdr_hardest_ranking_test','errors':[],
        'widths':[320,390,768,1440],'questions':[],'production_requests':[]}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':390,'height':900})
        context.add_init_script("if(window===window.top)sessionStorage.setItem('pdr:splash:seen','1')")
        token=context.request.get(BASE+'/api/session').json()['csrf_token']
        response=context.request.patch(BASE+'/api/me/preferences',headers={'X-CSRF-Token':token},data={
            'categories':['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T'],
            'auto_advance':False,'color_scheme':'light'})
        assert response.ok,response.text()
        page=context.new_page();expect.set_options(timeout=15000)
        page.on('pageerror',lambda e:report['errors'].append(str(e)))
        page.on('request',lambda r:report['production_requests'].append(r.url) if ':8000/' in r.url or ':5173/' in r.url else None)
        for key,text in TEXTS.items():
            page.goto(BASE+'/#question/'+key)
            expect(page.locator('[data-screen="quiz"]')).to_be_visible()
            button=page.get_by_role('button',name='Пояснення',exact=True)
            expect(button).to_be_disabled();assert page.locator('.question-explanation').count()==0
            for image in page.locator('.question-images img').all():image.evaluate('(im)=>im.decode()')
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST'):
                page.locator('.answer-option').first.click()
            expect(button).to_be_enabled();button.click()
            expect(page.locator('.question-explanation article p').first).to_have_text(text.split('\n\n')[0])
            explanation=page.locator('.question-explanation')
            for paragraph in text.split('\n\n'):expect(explanation.get_by_text(paragraph,exact=True)).to_be_visible()
            assert explanation.locator('p strong,p b').count()==0
            assert page.get_by_role('heading',name='Примітка автошколи').count()==0
            for width in report['widths']:
                page.set_viewport_size({'width':width,'height':900})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(key,width)
                explanation.scroll_into_view_if_needed()
                page.screenshot(path=str(folder/(key.replace(':','-')+'-'+str(width)+'.png')),full_page=True)
            report['questions'].append({'source_key':key,'paragraphs':len(text.split('\n\n')),
                'after_answer_only':True,'plain_text':True,'author_note_absent':True})

        # A synthetic authorized response exercises only the optional UI block;
        # no synthetic note is persisted in any database or published.
        page.get_by_role('button',name='Пояснення',exact=True).click()
        def with_note(route):
            response=route.fetch();data=response.json()
            data['author_note']={'text':'Синтетична примітка для перевірки інтерфейсу.\n\nОкремий абзац.',
                'source_title':'Тестове джерело','source_url':'https://example.org/checked'}
            route.fulfill(response=response,json=data)
        page.route('**/explanation',with_note)
        page.get_by_role('button',name='Пояснення',exact=True).click()
        note=page.get_by_role('complementary',name='Примітка автошколи')
        expect(note).to_be_visible();assert note.locator('p').count()==2
        for width in report['widths']:
            page.set_viewport_size({'width':width,'height':900})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        report.update(passed=True,optional_note_separate=True,chrome=browser.version)
        assert not report['errors'] and not report['production_requests']
        context.close();browser.close()
    (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
