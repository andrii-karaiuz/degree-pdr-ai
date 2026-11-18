"""Real Chrome normal-search QA. All HTTP writers target the disposable DB."""
import json,random,sys
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from question_search_isolated import DATABASE,isolation
from local_postgres import ProjectPostgres
from frontend.e2e.question_review_check import snapshot

BASE='http://127.0.0.1:5177'
OUT=ROOT/'database/generated/official-key-comparison/20261116/qa'
KEYS={'33:293':('B',1359,5),'43:34':('A',1815,3),'51:35':('C',2070,2),
      '55:4':('D',2227,2),'55:24':('D',2247,2),'56:17':('BE',2270,4)}
PRIVATE=('correct_ordinal','is_correct','correct_answer','proposed_ordinal','audit','local_path','sha256')


def run():
    import faulthandler
    faulthandler.dump_traceback_later(60,repeat=True)
    print('QA: starting isolated DB and production read-only fingerprints',flush=True)
    (OUT/'browser').mkdir(exist_ok=True)
    report={'base_url':BASE,'isolated_database':DATABASE,'production_writes':0,'keys':[],'formats':[],
            'random_sample':[],'widths':[],'errors':[],'legacy_review_requests':[]}
    protected=isolation.PERSONAL|{'question','answer_option','bank_record_review','question_explanation','regulation_block','media_asset'}
    bank_tables=protected-isolation.PERSONAL
    with ProjectPostgres().connect() as production,isolation.connect() as test:
        assert test.info.dbname==DATABASE
        production_before=snapshot(production,protected);bank_before=snapshot(test,bank_tables)
        print('QA: fingerprints saved, launching fresh Chrome',flush=True)
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True,timeout=30000)
            try:
                context=browser.new_context(viewport={'width':390,'height':844},color_scheme='light')
                context.set_default_timeout(8000)
                context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
                csrf=context.request.get(BASE+'/api/session').json()['csrf_token'];headers={'X-CSRF-Token':csrf}
                def category(code):
                    r=context.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':[code],'color_scheme':'light'})
                    assert r.status==200,r.text()
                category('B')
                print('QA: synthetic browser profile ready',flush=True)
                page=context.new_page();page.on('pageerror',lambda error:report['errors'].append(str(error)))
                page.on('request',lambda r:report['legacy_review_requests'].append(r.url) if '/api/question-review/' in r.url else None)
                def search(query,filter='all'):
                    page.goto(BASE);page.get_by_role('button',name='Пошук запитань',exact=True).click()
                    page.get_by_role('textbox',name='Пошук запитань',exact=True).fill(query)
                    page.get_by_role('combobox',name='Фільтр пошуку',exact=True).select_option(filter)
                    expect(page.locator('.search-count')).to_be_visible()
                def no_key():
                    expect(page.locator('.review-saved-key,.review-audit,.review-options')).to_have_count(0)
                    assert 'Ключ PostgreSQL' not in page.locator('#main-content').inner_text()
                def public(payload):
                    for field in PRIVATE:assert field not in json.dumps(payload),(field,payload)
                def finish_question():
                    page.get_by_role('button',name='Далі',exact=True).click()
                    expect(page.get_by_role('heading',name='Тест завершено',exact=True)).to_be_visible()
                    page.get_by_role('button',name='Назад',exact=True).click()
                    expect(page.get_by_role('heading',name='Пошук запитань',exact=True)).to_be_visible()
                # Under B, only the common question is returned. Foreign IDs yield
                # a message, without a row, thumbnail, key or preference mutation.
                for key,(code,qid,saved) in KEYS.items():
                    search(key);no_key()
                    data=context.request.get(BASE+'/api/search/questions?'+urlencode({'q':key,'categories':'B'})).json();public(data)
                    if code!='B':
                        expect(page.get_by_role('status').filter(has_text=f'Запитання {key} не належить')).to_be_visible()
                        expect(page.locator('.search-result-row')).to_have_count(0);assert data['items']==[] and data['excluded_by']=='category'
                    else:expect(page.locator('.search-result-row')).to_have_count(1)
                    assert context.request.get(BASE+'/api/me/preferences').json()['categories']==['B']
                    assert context.request.get(BASE+'/api/question-review/'+key).status==404
                for query in ('33:293','33 293','33: 293'):
                    search(query);expect(page.locator('.search-result-row')).to_have_count(1);report['formats'].append(query)
                search('забороняє зупинку');expect(page.get_by_role('button',name='Запитання 33:293 Який із зображених дорожніх знаків забороняє зупинку транспортних засобів?',exact=True)).to_be_visible()
                report['text_search']=True
                search('33:293','saved');expect(page.get_by_role('status').filter(has_text='виключено поточним фільтром історії')).to_be_visible()
                expect(page.locator('.search-result-row')).to_have_count(0)
                expect(page.get_by_role('combobox',name='Фільтр пошуку',exact=True)).to_have_value('saved')
                report['history_filter_unchanged']=True
                print('QA: B category isolation, three formats, text and history filters passed',flush=True)
                # Each question opens through the ordinary Quiz/answer API under
                # its explicitly selected category. Existing saved keys stay intact.
                for key,(code,qid,saved) in KEYS.items():
                    category(code);search(key)
                    with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as started:
                        page.locator('.search-result-row').click()
                    assert started.value.status==200,started.value.text();run=started.value.json();public(run)
                    expect(page.locator('[data-screen="quiz"]')).to_be_visible();expect(page.locator('.question-source')).to_have_text('ЗАПИТАННЯ '+key)
                    no_key();expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
                    expect(page.locator('.question-explanation')).to_have_count(0)
                    for image in page.locator('.question-images img').all():
                        expect(image).to_have_js_property('complete',True);assert image.evaluate('(i)=>i.naturalWidth>0')
                    page.screenshot(path=str(OUT/'browser'/f'before-{key.replace(":","-")}.png'),full_page=True)
                    with page.expect_response(lambda r:'/api/answers?' in r.url and r.request.method=='POST') as answered:
                        page.locator('.answer-option').nth(saved-1).click()
                    assert answered.value.status==200;assert answered.value.json()['correct_ordinal']==saved
                    expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_enabled()
                    with page.expect_response(lambda r:r.url.endswith('/explanation')) as explained:
                        page.get_by_role('button',name='Пояснення',exact=True).click()
                    assert explained.value.status==200
                    expect(page.locator('.question-explanation')).to_be_visible()
                    report['keys'].append({'source_key':key,'category':code,'question_id':qid,'normal_question_before_answer':True,
                        'stored_key_after_answer':saved,'explanation_after_answer':True,'official_mismatch_unmodified':key=='56:17'})
                    finish_question();expect(page.get_by_role('textbox',name='Пошук запитань',exact=True)).to_have_value(key)
                    print('QA: normal question completed',key,flush=True)
                category('B')
                rows=test.execute('SELECT id,source_key FROM practice_question WHERE question_matches_categories(id,%s::text[]) ORDER BY id',(['B'],)).fetchall()
                for row in random.Random(20261116).sample(rows,20):
                    search(row['source_key']);expect(page.locator('.search-result-row')).to_have_count(1);no_key()
                    data=context.request.get(BASE+'/api/search/questions?'+urlencode({'q':row['source_key'],'categories':'B'})).json()
                    assert data['items'][0]['id']==row['id'];public(data);report['random_sample'].append(row)
                print('QA: random 20 B-category searches passed',flush=True)
                # Old direct URLs now open normal unanswered practice. Refresh does
                # not reveal an answer, and Back uses the existing exit dialog.
                for width in (320,390,768,1440):
                    page.set_viewport_size({'width':width,'height':900})
                    with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as started:
                        page.goto(BASE+'/#question/33:293')
                    assert started.value.status==200;public(started.value.json())
                    expect(page.locator('[data-screen="quiz"]')).to_be_visible();no_key()
                    expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
                    page.screenshot(path=str(OUT/'browser'/f'direct-{width}.png'),full_page=True)
                    with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as refreshed:page.reload()
                    assert refreshed.value.status==200;public(refreshed.value.json());no_key()
                    expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
                    page.go_back();expect(page.get_by_role('dialog',name='Вийти з тесту?',exact=True)).to_be_visible()
                    page.get_by_role('button',name='Продовжити тест',exact=True).click();expect(page.locator('[data-screen="quiz"]')).to_be_visible();no_key()
                    page.get_by_role('button',name='Назад',exact=True).click()
                    page.get_by_role('button',name='Вийти',exact=True).click()
                    expect(page.get_by_role('heading',name='Пошук запитань',exact=True)).to_be_visible()
                    page.get_by_role('textbox',name='Пошук запитань',exact=True).fill('33:293')
                    expect(page.locator('.search-result-row')).to_have_count(1)
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
                    report['widths'].append({'width':width,'normal_search':True,'direct_unanswered':True,'refresh':True,'back_guard':True,'horizontal_overflow':False})
                    print('QA: responsive direct question passed',width,flush=True)
                page.goto(BASE+'/#question/43:34');expect(page.get_by_role('status').filter(has_text='Запитання 43:34 не належить')).to_be_visible();no_key()
                expect(page.locator('[data-screen="quiz"]')).to_have_count(0);report['foreign_direct_link_scoped']=True
                exam=context.request.post(BASE+'/api/exams',headers=headers,data={'request_id':str(uuid4()),'category':'B'});assert exam.status==200,exam.text()
                try:
                    page.goto(BASE+'/#question/33:293');expect(page.get_by_role('alert')).to_contain_text('Завершіть іспит перед початком навчального тесту')
                    no_key();expect(page.locator('[data-screen="quiz"]')).to_have_count(0)
                    denied=context.request.post(BASE+'/api/runs',headers=headers,data={'request_id':str(uuid4()),'categories':['B'],'run_type':'search','search_query':'33:293','size':1})
                    assert denied.status==409;assert 'correct_ordinal' not in denied.text()
                    assert context.request.get(BASE+'/api/question-review/33:293').status==404
                    report['active_exam_backend_and_frontend_blocked']=True
                finally:context.request.post(BASE+'/api/exams/'+exam.json()['id']+'/finish',headers=headers)
                assert not report['errors'] and not report['legacy_review_requests'],report
            finally:browser.close()
        assert bank_before==snapshot(test,bank_tables),'Read-only bank/theory/explanation data changed in isolated QA'
        production_after=snapshot(production,protected)
        report['production_changed_tables']=[t for t in protected if production_before[t]!=production_after[t]]
        report['production_fingerprints_before']=production_before;report['production_fingerprints_after']=production_after
        report['isolated_reference_data_unchanged']=True
    (OUT/'browser-results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if 'fingerprints' not in k and k not in ('keys','random_sample')},ensure_ascii=False,indent=2))


if __name__=='__main__':run()
