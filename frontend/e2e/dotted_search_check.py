"""Number-format regression in fresh Chrome and the disposable search database."""
import json,sys
from uuid import uuid4
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from frontend.e2e import normal_search_check as previous
from question_search_isolated import isolation,DATABASE
from local_postgres import ProjectPostgres
from frontend.e2e.question_review_check import snapshot

OUT=ROOT/'database/generated/video-transcripts/lectures-11-13/validation/search-browser'

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    previous.OUT=OUT
    previous.KEYS['56:17']=('BE',2270,1)
    if '--skip-normal' not in sys.argv:previous.run()
    report={'isolated_database':DATABASE,'production_writes':0,'formats':[],'subsections':[],'errors':[]}
    protected=isolation.PERSONAL|{'question','answer_option','question_explanation','regulation_block','media_asset'}
    with ProjectPostgres().connect() as production,isolation.connect() as test:
        before=snapshot(production,protected)
        samples={section:test.execute('SELECT id,source_key FROM practice_question WHERE source_key LIKE %s AND question_matches_categories(id,ARRAY[\'B\']) ORDER BY id LIMIT 1',(section+':%',)).fetchone() for section in ('16.1','16.2')}
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
            context=browser.new_context(viewport={'width':390,'height':844})
            context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
            csrf=context.request.get(previous.BASE+'/api/session').json()['csrf_token']
            headers={'X-CSRF-Token':csrf};page=context.new_page()
            page.on('pageerror',lambda error:report['errors'].append(str(error)))
            def category(code):
                response=context.request.patch(previous.BASE+'/api/me/preferences',headers=headers,data={'categories':[code],'color_scheme':'light'})
                assert response.status==200
                # This test changes preferences outside React. Remount before
                # hash-only navigation, which deliberately preserves app state.
                with page.expect_response(lambda r:r.url.endswith('/api/me/preferences') and r.request.method=='GET'):
                    page.goto(previous.BASE+'/?qa='+str(uuid4()))
            def search(query):
                page.goto(previous.BASE)
                page.get_by_role('button',name='Пошук запитань',exact=True).click()
                page.get_by_role('textbox',name='Пошук запитань',exact=True).fill(query)
                expect(page.locator('.search-count')).to_be_visible()
            def safe():
                expect(page.locator('.question-explanation,.review-saved-key,.review-audit')).to_have_count(0)
                expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
            category('D')
            for query in ('53:37','53.37','53 37','53: 37','53. 37'):
                search(query);expect(page.locator('.search-result-row')).to_have_count(1)
                payload=context.request.get(previous.BASE+'/api/search/questions?'+urlencode({'q':query,'categories':'D'})).json()
                assert payload['items'][0]['id']==2181
                assert not any(key in json.dumps(payload) for key in previous.PRIVATE)
                page.locator('.search-result-row').click()
                expect(page.locator('.question-source')).to_have_text('ЗАПИТАННЯ 53:37');safe()
                report['formats'].append(query)
            category('B')
            search('53.37');expect(page.locator('.search-result-row')).to_have_count(0)
            expect(page.get_by_role('status').filter(has_text='не належить')).to_be_visible()
            assert context.request.get(previous.BASE+'/api/me/preferences').json()['categories']==['B']
            report['category_unchanged']=True
            for section,row in samples.items():
                search(section)
                payload=context.request.get(previous.BASE+'/api/search/questions?'+urlencode({'q':section,'categories':'B'})).json()
                assert payload['items'] and all(item['source_key'].startswith(section+':') for item in payload['items'])
                for query in (row['source_key'],row['source_key'].replace(':','.'),row['source_key'].replace(':','. ')):
                    search(query);expect(page.locator('.search-result-row')).to_have_count(1)
                    page.locator('.search-result-row').click();safe()
                    expect(page.locator('.question-source')).to_have_text('ЗАПИТАННЯ '+row['source_key'])
                report['subsections'].append({'section':section,**row,'formats_checked':3})
            category('D')
            for width in (320,390,768,1440):
                page.set_viewport_size({'width':width,'height':900})
                page.goto(previous.BASE+'/#question/53.37')
                expect(page.locator('.question-source')).to_have_text('ЗАПИТАННЯ 53:37');safe()
                page.reload();expect(page.locator('.question-source')).to_have_text('ЗАПИТАННЯ 53:37');safe()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                page.screenshot(path=str(OUT/f'dotted-direct-{width}.png'),full_page=True)
            browser.close()
        report['production_changed_tables']=[t for t in protected if before[t]!=snapshot(production,protected)[t]]
        assert not report['production_changed_tables'] and not report['errors']
    (OUT/'dotted-results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':main()
