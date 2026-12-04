"""Check actual learner copy/source links using isolated Chrome and API only."""
import json
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from author_note_publication import write
OUT=ROOT/'database/generated/explanation-copy-cleanup/20261121'
BASE='http://127.0.0.1:5191'


def main():
    audit=json.loads((OUT/'copy-audit.json').read_text('utf8'))
    report={'passed':False,'widths':[320,390,768,1440],'questions':[],'errors':[],'production_requests':[]}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1000})
        context.add_init_script("if(window===window.top)sessionStorage.setItem('pdr:splash:seen','1')")
        def route(r):
            if ':5191/api/' not in r.request.url:report['production_requests'].append(r.request.url);r.abort()
            else:r.continue_()
        context.route('**/api/**',route)
        token=context.request.get(BASE+'/api/session').json()['csrf_token']
        assert context.request.patch(BASE+'/api/me/preferences',headers={'X-CSRF-Token':token},data={
            'categories':['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T'],'auto_advance':False}).ok
        page=context.new_page();expect.set_options(timeout=15000)
        page.on('pageerror',lambda e:report['errors'].append(str(e)))
        for key in ['33:149','12:4','54:14','53:29','55:20','26:10','1:17']:
            page.goto(BASE+'/#question/'+key);expect(page.locator('[data-screen="quiz"]')).to_be_visible()
            toggle=page.get_by_role('button',name='Пояснення',exact=True);expect(toggle).to_be_disabled()
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST'):page.locator('.answer-option').first.click()
            expect(toggle).to_be_enabled()
            with page.expect_response(lambda r:r.url.endswith('/explanation')) as response:toggle.click()
            payload=response.value.json();panel=page.locator('.question-explanation')
            expect(panel.get_by_text('Завантажуємо пояснення…',exact=True)).not_to_be_visible()
            assert panel.get_by_text('Правило, умови застосування та наявні відмінності від формулювання тесту пояснені в погодженому тексті.',exact=True).count()==0
            assert panel.locator('h3').filter(has_text='ПДР ·').count()==0
            if key in audit['display']:
                main=panel.locator(':scope > article').first
                expected=audit['display'][key]
                assert main.locator(':scope > p').all_text_contents()==expected['main'].split('\n\n')
                note=panel.get_by_role('complementary',name='Примітка автошколи')
                assert '\n\n'.join(note.locator('p').all_text_contents())==expected['note']==payload['author_note']['text']
                assert main.get_by_role('link',name='Переглянути джерело').get_attribute('href')==payload['external']['source_url']
            if key=='26:10':expect(panel.get_by_label('Відеопояснення',exact=True)).to_be_visible()
            if key=='1:17':assert panel.locator('.rule-illustration').count()>0
            for img in panel.locator('.rule-illustration img').all():img.scroll_into_view_if_needed();img.evaluate('(img)=>img.decode()')
            for width in report['widths']:
                page.set_viewport_size({'width':width,'height':1000});panel.scroll_into_view_if_needed()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                if key in ['12:4','33:149']:
                    folder=OUT/'browser';folder.mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(folder/(key.replace(':','-')+'-'+str(width)+'.png')),full_page=True)
            report['questions'].append({'source_key':key,'passed':True})
        assert not report['errors'] and not report['production_requests']
        report['passed']=True;context.close();browser.close()
    write(OUT/'browser-results.json',report);print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
