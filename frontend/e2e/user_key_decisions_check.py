"""Isolated browser checks for approved keys, explanations and the category master checkbox."""
import json,sys
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from question_search_isolated import isolation,DATABASE
from resolve_user_key_decisions import OUT,PERSONAL,table_digest,write

BASE='http://127.0.0.1:5177'


def run():
    from frontend.e2e.question_review_check import snapshot
    target=OUT/'qa/browser';target.mkdir(parents=True,exist_ok=True)
    report={'isolated_database':DATABASE,'production_writes':0,'questions':[],'widths':[],'errors':[]}
    protected=set(PERSONAL)|{'question','answer_option','bank_record_review','question_rule_review','regulation_question','question_explanation','regulation_block'}
    with ProjectPostgres().connect() as production,isolation.connect() as test:
        before=snapshot(production,protected)
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True,timeout=30000)
            try:
                context=browser.new_context(viewport={'width':390,'height':900},color_scheme='light')
                context.set_default_timeout(8000);context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
                csrf=context.request.get(BASE+'/api/session').json()['csrf_token'];headers={'X-CSRF-Token':csrf}
                page=context.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
                for key,category,ordinal,qid in [('56:17','BE',1,2270),('53:37','D',3,2181)]:
                    response=context.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':[category]});assert response.status==200,response.text()
                    # A changed query forces a fresh document/preferences read;
                    # changing only a hash keeps the already-mounted profile.
                    with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as started:page.goto(BASE+'/?qa='+str(qid)+'#question/'+key)
                    assert started.value.status==200,started.value.text()
                    assert 'correct_ordinal' not in json.dumps(started.value.json())
                    expect(page.locator('[data-screen="quiz"]')).to_be_visible();expect(page.locator('.question-source')).to_have_text('ЗАПИТАННЯ '+key)
                    expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
                    with page.expect_response(lambda r:'/api/answers?' in r.url and r.request.method=='POST') as answered:page.locator('.answer-option').nth(ordinal-1).click()
                    assert answered.value.status==200,answered.value.text();answer=answered.value.json()
                    assert answer['is_correct'] and answer['correct_ordinal']==ordinal
                    with page.expect_response(lambda r:r.url.endswith('/explanation')) as explained:page.get_by_role('button',name='Пояснення',exact=True).click()
                    assert explained.value.status==200;explanation=explained.value.json()
                    if qid==2270:
                        assert explanation['status']=='ready';assert [r['locator'] for r in explanation['rules']]==['n645','n646','n648','n649']
                        expect(page.locator('.question-explanation')).to_contain_text('Правильна відповідь — №1')
                    else:
                        assert explanation['status']!='ready';assert 'official_key_verified' not in json.dumps(explanation)
                        expect(page.locator('.question-explanation')).to_contain_text('Пояснення готується')
                    page.screenshot(path=str(target/f'question-{key.replace(":","-")}.png'),full_page=True)
                    report['questions'].append({'source_key':key,'stored_key':ordinal,'normal_answer_verified':True,
                        'explanation_status':explanation['status'],'official_conflict_open':qid==2181})
                    page.get_by_role('button',name='Далі',exact=True).click();expect(page.get_by_role('heading',name='Тест завершено',exact=True)).to_be_visible()
                def categories():
                    page.get_by_role('navigation',name='Головна навігація').get_by_role('button',name='Параметри',exact=True).click()
                    page.get_by_role('button',name='Вибір категорій',exact=False).click()
                    expect(page.get_by_role('heading',name='Вибір категорії',exact=True)).to_be_visible()
                def save(expected):
                    with page.expect_response(lambda r:'/api/me/preferences' in r.url and r.request.method=='PATCH') as saved:page.get_by_role('button',name='Зберегти вибір',exact=True).click()
                    assert saved.value.status==200,saved.value.text();assert set(saved.value.json()['categories'])==set(expected)
                    expect(page.locator('[data-screen="parameters"]')).to_be_visible()
                from backend.app.categories import VehicleCategory
                codes=[v.value for v in VehicleCategory]
                for width in (320,390,768,1440):
                    page.set_viewport_size({'width':width,'height':900})
                    assert context.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':['B']}).status==200
                    page.goto(BASE+'/?qa-width='+str(width));categories()
                    group=page.get_by_role('group',name='Категорії водійських прав');master=page.locator('.category-select-all input')
                    expect(group.get_by_role('checkbox')).to_have_count(14);expect(page.get_by_role('checkbox')).to_have_count(15)
                    expect(master).to_have_js_property('indeterminate',True);expect(master).not_to_be_checked()
                    expect(page.locator('.category-select-all')).to_have_attribute('title','Обрати всі категорії')
                    expect(page.get_by_role('button',name='Обрати всі',exact=True)).to_have_count(0)
                    expect(page.locator('.category-quick-actions')).to_have_count(0)
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
                    header=page.locator('.category-heading').bounding_box();box=master.bounding_box()
                    assert box['x']>header['x']+header['width']/2
                    personal_except_preferences={t:table_digest(test,t) for t in PERSONAL if t!='user_preference'}
                    # Partial -> all, keyboard all -> none, manual none -> partial.
                    master.click();expect(master).to_be_checked();expect(master).to_have_js_property('indeterminate',False)
                    expect(page.locator('.category-select-all')).to_have_attribute('title','Скасувати вибір усіх')
                    master.press('Space');expect(master).not_to_be_checked();expect(master).to_have_js_property('indeterminate',False)
                    for code in codes:expect(group.get_by_role('checkbox',name='Категорія '+code,exact=True)).not_to_be_checked()
                    group.get_by_role('checkbox',name='Категорія B',exact=True).click();expect(master).to_have_js_property('indeterminate',True)
                    master.click();group.get_by_role('checkbox',name='Категорія D',exact=True).click();expect(master).to_have_js_property('indeterminate',True)
                    master.click();expect(master).to_be_checked();page.screenshot(path=str(target/f'categories-all-{width}.png'),full_page=True)
                    save(codes)
                    page.reload();categories();expect(page.locator('.category-select-all input')).to_be_checked()
                    page.locator('.category-select-all input').click();save([])
                    page.reload();categories();master=page.locator('.category-select-all input')
                    expect(master).not_to_be_checked();expect(master).to_have_js_property('indeterminate',False)
                    group=page.get_by_role('group',name='Категорії водійських прав')
                    group.get_by_role('checkbox',name='Категорія B',exact=True).click();group.get_by_role('checkbox',name='Категорія D',exact=True).click()
                    expect(master).to_have_js_property('indeterminate',True);save(['B','D'])
                    page.reload();categories();expect(page.locator('.category-select-all input')).to_have_js_property('indeterminate',True)
                    page.screenshot(path=str(target/f'categories-partial-{width}.png'),full_page=True)
                    assert personal_except_preferences=={t:table_digest(test,t) for t in PERSONAL if t!='user_preference'}
                    report['widths'].append({'width':width,'all_14':True,'none':True,'partial':True,'manual_sync':True,
                        'keyboard_space':True,'tooltip':True,'saved_after_reload':True,'heading_right':True,'overflow':False})
                    print('Browser passed',width,flush=True)
                assert not report['errors'],report['errors']
            finally:browser.close()
        after=snapshot(production,protected)
        report['production_changed_tables']=[t for t in protected if before[t]!=after[t]]
        report['production_fingerprints_before']=before;report['production_fingerprints_after']=after
    write(OUT/'qa/browser-results.json',report)
    print(json.dumps({k:v for k,v in report.items() if 'fingerprints' not in k},ensure_ascii=False,indent=2))


if __name__=='__main__':run()
