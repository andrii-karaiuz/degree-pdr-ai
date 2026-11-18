"""Real browser resets ONLY newly created isolated profiles, never saved cookies."""
import hashlib,json,sys
from datetime import datetime,timezone
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
BASE='http://127.0.0.1:5173'
OUT=ROOT/'database/generated/data-reset-review/20261113/browser'
LABELS={'tests':'Обнулити статистику тестів','bookmarks':'Обнулити збережені запитання','exams':'Обнулити історію іспитів','all':'Скинути все до початкового стану'}


def run():
    OUT.mkdir(parents=True,exist_ok=True);checks=[];errors=[];allowed=set();actual=[]
    with ProjectPostgres().connect() as db,sync_playwright() as p:
        original={r['id'] for r in db.execute('SELECT id FROM anonymous_profile')}
        q=db.execute("SELECT id FROM practice_question WHERE source_key='1:1'").fetchone()['id']
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        try:
            for scope in (*LABELS,'active'):
                # Incognito context: no saved storage state / user data directory.
                with browser.new_context(viewport={'width':390,'height':844}) as context:
                    context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
                    response=context.request.get(BASE+'/api/session');assert response.status==200
                    csrf=response.json()['csrf_token'];headers={'X-CSRF-Token':csrf}
                    cookie=next(c['value'] for c in context.cookies() if c['name']=='pdr_anonymous')
                    identity=db.execute('SELECT id FROM anonymous_profile WHERE token_sha256=%s',(hashlib.sha256(cookie.encode()).hexdigest(),)).fetchone()['id']
                    assert identity not in original;allowed.add(identity)
                    def api(method,path,data=None):
                        r=context.request.fetch(BASE+path,method=method,headers=headers,data=data)
                        assert r.status==200,(path,r.status,r.text());return r.json()
                    def guard(route):
                        current=next(c['value'] for c in context.cookies() if c['name']=='pdr_anonymous')
                        owner=db.execute('SELECT id FROM anonymous_profile WHERE token_sha256=%s',(hashlib.sha256(current.encode()).hexdigest(),)).fetchone()['id']
                        assert owner in allowed and owner not in original and owner==identity
                        body=route.request.post_data_json;assert body['scope']==scope
                        actual.append({'profile':str(owner),'scope':scope});route.continue_()
                    context.route('**/api/me/progress/clear',guard)
                    api('PATCH','/api/me/preferences',{'categories':['B'],'question_count':'10','color_scheme':'dark','text_size':'large','auto_advance':True,'sound_enabled':True})
                    body={'request_id':str(uuid4()),'categories':['B'],'size':1,'question_ids':[q]}
                    training=api('POST','/api/runs',body)
                    wrong=db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND NOT is_correct ORDER BY ordinal LIMIT 1',(q,)).fetchone()['ordinal']
                    api('POST','/api/answers',{'run_id':training['id'],'question_id':q,'attempt_id':str(uuid4()),'selected_ordinal':wrong})
                    if scope!='active':api('POST',f"/api/runs/{training['id']}/finish")
                    api('PUT',f'/api/bookmarks/{q}?categories=B')
                    block=api('GET','/api/theory/sections/1')['section']['blocks'][0]['id']
                    api('PUT',f'/api/theory/bookmarks/{block}');api('PUT','/api/theory/progress',{'block_id':block});api('PUT','/api/theory/font',{'font_size':24})
                    exam=api('POST','/api/exams',{'request_id':str(uuid4()),'category':'B'})
                    eq=exam['questions'][0]['id'];right=db.execute('SELECT ordinal FROM answer_option WHERE question_id=%s AND is_correct',(eq,)).fetchone()['ordinal']
                    api('POST','/api/answers?mode=exam',{'run_id':exam['id'],'question_id':eq,'attempt_id':str(uuid4()),'selected_ordinal':right})
                    api('POST',f"/api/exams/{exam['id']}/finish")
                    # Live local instances are unclassified; synthetic browser
                    # activity must never contribute to the real learner ranking.
                    assert all(r['analytics_origin']!='learner' for r in db.execute('SELECT analytics_origin FROM learning_run WHERE profile_id=%s',(identity,)))
                    page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
                    page.goto(BASE);page.get_by_role('navigation',name='Головна навігація').get_by_role('button',name='Параметри',exact=True).click()
                    expect(page.locator('[data-screen="parameters"]')).to_be_visible()
                    section=page.get_by_role('region',name='Керування даними')
                    if scope=='active':
                        expect(page.locator('.reset-panel-entry')).to_be_disabled()
                        page.get_by_role('button',name='Завершити активні сесії',exact=True).click()
                        page.get_by_role('dialog').get_by_role('button',name='Скасувати',exact=True).click()
                        assert api('GET','/api/me/progress/reset-status')['active_sessions']
                        page.get_by_role('button',name='Завершити активні сесії',exact=True).click()
                        page.get_by_role('dialog').get_by_role('button',name='Завершити сесії',exact=True).click()
                        expect(page.locator('.reset-panel-entry')).to_be_enabled()
                        assert not api('GET','/api/me/progress/reset-status')['active_sessions']
                        checks.append('active_session_blocks_all_actions_until_explicit_finish_and_cancel_is_safe')
                        continue
                    button=page.locator('.reset-panel-entry');expect(button).to_be_enabled()
                    def choose():
                        button.click()
                        if scope=='all':page.get_by_role('button',name=LABELS[scope],exact=True).click()
                        else:
                            page.get_by_role('checkbox',name=LABELS[scope],exact=True).check()
                            page.get_by_role('button',name='Обнулити вибране',exact=True).click()
                    if scope=='tests':
                        for width in (320,390,1440):
                            page.set_viewport_size({'width':width,'height':900})
                            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
                            section.screenshot(path=str(OUT/f'four-reset-buttons-{width}.png'))
                    before=api('GET','/api/me/statistics')['overall'];theory_before=api('GET','/api/theory/state')
                    choose();dialog=page.get_by_role('dialog')
                    confirm=dialog.get_by_role('button',name='Перейти до підтвердження' if scope=='all' else 'Підтвердити скидання',exact=True)
                    expect(confirm).to_be_enabled();dialog.get_by_role('button',name='Скасувати',exact=True).click()
                    assert api('GET','/api/me/statistics')['overall']==before
                    choose();dialog=page.get_by_role('dialog');confirm=dialog.get_by_role('button',name='Перейти до підтвердження' if scope=='all' else 'Підтвердити скидання',exact=True)
                    expect(confirm).to_be_enabled()
                    if scope=='all':
                        confirm.click();confirm=dialog.get_by_role('button',name='Підтвердити скидання',exact=True);expect(confirm).to_be_disabled()
                        dialog.get_by_role('textbox',name='Підтвердження очищення',exact=True).fill('ОЧИСТИТИ')
                    with page.expect_response(lambda r:r.url.endswith('/api/me/progress/clear') and r.request.method=='POST') as result:confirm.click()
                    assert result.value.status==200,result.value.text()
                    expect(page.locator('.settings-success')).to_be_visible();expect(page.locator('.settings-statistics')).to_be_visible()
                    now=api('GET','/api/me/statistics')['overall'];theory=api('GET','/api/theory/state')
                    for label,field in [('Унікальних пройдених','answered_unique'),('Правильних відповідей','correct_answers'),('Неправильних відповідей','incorrect_answers'),('У закладках','bookmarked'),('Завершених іспитів','completed_exams')]:
                        expect(page.get_by_text(label,exact=True).locator('..').locator('dd')).to_have_text(str(now[field]))
                    if scope=='tests':
                        assert now['correct_answers']==1 and now['incorrect_answers']==0 and now['completed_exams']==1 and now['bookmarked']==1
                    elif scope=='bookmarks':
                        assert now['bookmarked']==0 and {k:v for k,v in now.items() if k!='bookmarked'}=={k:v for k,v in before.items() if k!='bookmarked'}
                    elif scope=='exams':
                        assert now['correct_answers']==0 and now['incorrect_answers']==1 and now['completed_exams']==0 and now['bookmarked']==1
                    else:
                        assert all(v==0 for v in now.values());assert theory=={'bookmarks':[],'progress':None,'font_size':18}
                        expect(page.get_by_role('combobox',name='Стандартна кількість запитань')).to_have_value('20')
                        expect(page.get_by_role('combobox',name='Тема оформлення')).to_have_value('system')
                        assert api('GET','/api/me/preferences')['categories']==[]
                        assert next(c['value'] for c in context.cookies() if c['name']=='pdr_anonymous')==cookie
                    if scope!='all':assert theory==theory_before
                    page.reload();page.get_by_role('navigation',name='Головна навігація').get_by_role('button',name='Параметри',exact=True).click()
                    expect(page.locator('.settings-statistics')).to_be_visible();assert api('GET','/api/me/statistics')['overall']==now
                    checks.append(scope+'_scoped_reset_real_postgresql_cancel_immediate_refresh_and_reload')
            assert not errors,errors
            report={'passed':True,'checks':checks,'scopes_cleared':actual,'only_new_isolated_profiles':True,'preexisting_profile_used':False,'page_errors':errors,'viewports':[320,390,1440],'checked_at':datetime.now(timezone.utc).isoformat()}
            (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
            print(json.dumps(report,ensure_ascii=False))
        finally:browser.close()

if __name__=='__main__':run()
