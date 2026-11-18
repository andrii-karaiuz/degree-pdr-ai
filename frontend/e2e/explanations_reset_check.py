"""New private browser profiles only; combined reset, explanation and exam gates."""
import hashlib,json,sys
from datetime import datetime,timezone
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
BASE='http://127.0.0.1:5173';OUT=ROOT/'database/generated/rule-links-review/20261113/browser'


def run():
 OUT.mkdir(parents=True,exist_ok=True);checks=[];errors=[];clear_calls=[]
 with ProjectPostgres().connect() as db,sync_playwright() as p:
  previous={r['id'] for r in db.execute('SELECT id FROM anonymous_profile')}
  browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
  try:
   with browser.new_context(viewport={'width':390,'height':844},color_scheme='light') as context:
    context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
    response=context.request.get(BASE+'/api/session');assert response.status==200
    headers={'X-CSRF-Token':response.json()['csrf_token']}
    token=next(c['value'] for c in context.cookies() if c['name']=='pdr_anonymous')
    profile=db.execute('SELECT id FROM anonymous_profile WHERE token_sha256=%s',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()['id'];assert profile not in previous
    def api(method,path,body=None,status=200):
     r=context.request.fetch(BASE+path,method=method,headers=headers,data=body);assert r.status==status,(path,r.status,r.text());return r.json()
    def protect_clear(route):
     current=next(c['value'] for c in context.cookies() if c['name']=='pdr_anonymous')
     assert current==token and profile not in previous
     clear_calls.append(route.request.post_data_json);route.continue_()
    context.route('**/api/me/progress/clear',protect_clear)
    api('PATCH','/api/me/preferences',{'categories':['B'],'color_scheme':'light','auto_advance':False})
    page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(BASE);expect(page.locator('.category-filter-note')).to_contain_text('Категорії: B')
    page.get_by_role('button',name='Пошук запитань',exact=True).click();page.get_by_role('textbox',name='Пошук запитань',exact=True).fill('1:2')
    expect(page.locator('.search-result-row')).to_have_count(1);page.locator('.search-result-row').click();expect(page.locator('[data-screen="quiz"]')).to_be_visible()
    expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
    question=db.execute("SELECT id FROM practice_question WHERE source_key='1:2'").fetchone()['id']
    run_id=api('GET','/api/me/history?categories=B')['items']
    wrong=db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND NOT is_correct ORDER BY ordinal LIMIT 1',(question,)).fetchone()['ordinal']
    with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as answer:
     page.locator('.answer-option').nth(wrong-1).click()
    assert answer.value.status==200;attempt=answer.value.json();run=attempt['run_id']
    page.get_by_role('button',name='Зберегти запитання',exact=True).click();expect(page.get_by_role('button',name='Прибрати зі збережених',exact=True)).to_be_visible()
    page.get_by_role('button',name='Пояснення',exact=True).click();expect(page.locator('.question-explanation blockquote')).to_have_count(1)
    original=db.execute("SELECT body FROM regulation_block WHERE revision_id=(SELECT id FROM regulation_revision WHERE is_current) AND locator='n1360'").fetchone()['body']
    expect(page.locator('.question-explanation blockquote')).to_have_text(original)
    for width in (320,390,1440):
     page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
     page.locator('.question-explanation').screenshot(path=str(OUT/f'explanation-real-{width}.png'))
    page.get_by_role('button',name='Відкрити в теорії',exact=True).click();expect(page.locator('[data-screen="theory-section"]')).to_be_visible()
    expect(page.locator('#rule-n1360')).to_be_visible();assert page.url.endswith('#theory/section/1/n1360')
    page.get_by_role('button',name='Повернутися до тесту',exact=True).click();expect(page.locator('[data-screen="quiz"]')).to_be_visible()
    expect(page.locator('.answer-option').first).to_be_disabled();expect(page.locator('.quiz-counter')).to_have_text('1 / 1')
    assert api('GET','/api/me/history?categories=B')['total']==1
    page.get_by_role('button',name='Далі',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
    checks.append('real_question_1_2_exact_rule_1_10_deep_link_and_return_preserves_answer_bookmark_and_run')
    # A finished exam is preserved by the combined practice + bookmark reset.
    exam=api('POST','/api/exams',{'request_id':str(uuid4()),'category':'B'})
    q=exam['questions'][0]['id'];right=db.execute('SELECT ordinal FROM answer_option WHERE question_id=%s AND is_correct',(q,)).fetchone()['ordinal']
    result=api('POST','/api/answers?mode=exam',{'run_id':exam['id'],'attempt_id':str(uuid4()),'question_id':q,'selected_ordinal':right})
    assert 'correct_ordinal' not in result and 'correct_answer' not in result
    for path in ('/api/runs/'+exam['id'],'/api/exams/'+exam['id'],'/api/runs/'+run):
     value=api('GET',path);assert 'correct_ordinal' not in json.dumps(value) and 'correct_answer' not in json.dumps(value)
    api('GET',f"/api/runs/{exam['id']}/questions/{q}/explanation",status=403)
    api('GET',f'/api/theory/question-links/{q}?run_id='+exam['id'],status=403)
    api('POST','/api/exams/'+exam['id']+'/finish')
    assert api('GET','/api/exams/'+exam['id'])['answers'][0]['correct_ordinal']==right
    api('GET',f"/api/runs/{exam['id']}/questions/{q}/explanation")
    checks.append('active_exam_post_get_legacy_links_and_practice_history_hide_keys_until_finish')
    page.get_by_role('navigation',name='Головна навігація').get_by_role('button',name='Параметри',exact=True).click();expect(page.locator('[data-screen="parameters"]')).to_be_visible()
    entry=page.get_by_role('button',name='Обнулити дані Вибіркове або повне очищення прогресу',exact=True);expect(entry).to_be_enabled()
    for width in (320,390,1440):
     page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
     page.get_by_role('region',name='Керування даними').screenshot(path=str(OUT/f'compact-reset-{width}.png'))
    entry.click();dialog=page.get_by_role('dialog',name='Обнулити дані',exact=True);expect(dialog.get_by_role('checkbox')).to_have_count(3)
    expect(dialog.get_by_role('button',name='Обнулити вибране',exact=True)).to_be_disabled()
    dialog.get_by_role('checkbox',name='Обнулити статистику тестів',exact=True).check();dialog.get_by_role('checkbox',name='Обнулити збережені запитання',exact=True).check()
    dialog.screenshot(path=str(OUT/'combined-reset-selection.png'))
    dialog.get_by_role('button',name='Скасувати',exact=True).click();assert clear_calls==[]
    assert api('GET','/api/me/statistics')['overall']['bookmarked']==1
    entry.click();dialog=page.get_by_role('dialog',name='Обнулити дані',exact=True)
    dialog.get_by_role('checkbox',name='Обнулити статистику тестів',exact=True).check();dialog.get_by_role('checkbox',name='Обнулити збережені запитання',exact=True).check();dialog.get_by_role('button',name='Обнулити вибране',exact=True).click()
    confirm=page.get_by_role('button',name='Підтвердити скидання',exact=True);expect(confirm).to_be_enabled();page.get_by_role('dialog').screenshot(path=str(OUT/'combined-reset-confirmation.png'))
    confirm.click();expect(page.locator('.settings-success')).to_be_visible();expect(page.locator('.settings-statistics')).to_be_visible()
    assert len(clear_calls)==1 and clear_calls[0]['scopes']==['tests','bookmarks']
    now=api('GET','/api/me/statistics')['overall'];assert now['completed_exams']==1 and now['bookmarked']==0 and now['correct_answers']==1 and now['incorrect_answers']==0
    assert db.execute("SELECT count(*) n FROM learning_run WHERE profile_id=%s AND mode='practice'",(profile,)).fetchone()['n']==0
    assert len(api('GET','/api/exams/history'))==1
    checks.append('one_compact_entry_three_checkboxes_cancel_and_atomic_tests_plus_bookmarks_preserves_exam')
    # Full reset is separate and cannot be selected with partial checkboxes.
    expect(entry).to_be_enabled();entry.click();dialog=page.get_by_role('dialog',name='Обнулити дані',exact=True)
    dialog.get_by_role('button',name='Скинути все до початкового стану',exact=True).click();expect(page.get_by_role('button',name='Перейти до підтвердження',exact=True)).to_be_enabled();page.get_by_role('button',name='Перейти до підтвердження',exact=True).click()
    expect(page.get_by_role('button',name='Підтвердити скидання',exact=True)).to_be_disabled();page.get_by_role('textbox',name='Підтвердження очищення',exact=True).fill('ОЧИСТИТИ');page.get_by_role('dialog').get_by_role('button',name='Скасувати',exact=True).click()
    assert len(clear_calls)==1 and api('GET','/api/me/statistics')['overall']==now
    checks.append('full_reset_is_separate_requires_second_confirmation_and_cancellation_never_deletes')
    assert not errors,errors
    report={'passed':True,'checks':checks,'page_errors':errors,'clearing_only_fresh_profile':str(profile),'preexisting_profile_used':False,'clear_requests':len(clear_calls),'viewports':[320,390,1440],'checked_at':datetime.now(timezone.utc).isoformat()}
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(json.dumps(report,ensure_ascii=False))
  finally:browser.close()

if __name__=='__main__':run()
