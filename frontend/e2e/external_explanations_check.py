"""Real external explanations, fresh QA cookies, no progress clearing."""
import hashlib,json,sys
from datetime import datetime,timezone
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres

BASE='http://127.0.0.1:5173'
OUT=(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else
 ROOT/'database/generated/external-explanations/browser'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))

def run():
 if not OUT.is_relative_to(ROOT/'database/generated'):raise ValueError('Browser reports must stay outside Git')
 OUT.mkdir(parents=True,exist_ok=True)
 with ProjectPostgres().connect() as db,sync_playwright() as p:
  previous={str(r['id']) for r in db.execute('SELECT id FROM anonymous_profile')}
  browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
  try:
   with browser.new_context(viewport={'width':390,'height':844}) as context:
    context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
    session=context.request.get(BASE+'/api/session');assert session.status==200
    headers={'X-CSRF-Token':session.json()['csrf_token']}
    token=next(c['value'] for c in context.cookies() if c['name']=='pdr_anonymous')
    profile=db.execute('SELECT id FROM anonymous_profile WHERE token_sha256=%s',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()['id']
    assert str(profile) not in previous
    def api(method,path,body=None,status=200):
     assert '/clear' not in path and method!='DELETE'
     r=context.request.fetch(BASE+path,method=method,headers=headers,data=body)
     assert r.status==status,(path,r.status,r.text())
     return r.json()
    api('PATCH','/api/me/preferences',{'categories':['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T'],'auto_advance':False,'color_scheme':'light'})
    errors=[];page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(BASE)
    def open_question(key):
     if not page.get_by_role('textbox',name='Пошук запитань',exact=True).is_visible():
      page.get_by_role('button',name='Пошук запитань',exact=True).click()
     page.get_by_role('textbox',name='Пошук запитань',exact=True).fill(key)
     expect(page.locator('.search-result-row')).to_have_count(1)
     with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as response:page.locator('.search-result-row').click()
     run=response.value.json();expect(page.locator('[data-screen="quiz"]')).to_be_visible()
     origin=db.execute('SELECT analytics_origin FROM learning_run WHERE id=%s',(run['id'],)).fetchone()['analytics_origin'];assert origin!='learner'
     question=db.execute('SELECT id FROM practice_question WHERE source_key=%s',(key,)).fetchone()['id']
     path=f"/api/runs/{run['id']}/questions/{question}/explanation"
     api('GET',path,status=403);expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
     ordinal=db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct',(question,)).fetchone()['ordinal']
     with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as answer:page.locator('.answer-option').nth(ordinal-1).click()
     assert answer.value.status==200
     assert api('POST','/api/answers',answer.value.request.post_data_json)==answer.value.json()
     page.get_by_role('button',name='Пояснення',exact=True).click()
     return run,question,path
    run,question,path=open_question('45:21')
    expected=db.execute('SELECT * FROM question_explanation WHERE question_id=%s',(question,)).fetchone();assert expected['review_status']=='verified'
    panel=page.locator('.question-explanation');expect(panel.locator('article > p').first).to_have_text(expected['explanation_text'])
    source=panel.get_by_role('link',name='Переглянути джерело',exact=True)
    expect(source).to_have_attribute('href',expected['source_url']);expect(source).to_have_attribute('rel','noopener noreferrer')
    page.wait_for_function("Array.from(document.querySelectorAll('.question-images img')).length>0&&Array.from(document.querySelectorAll('.question-images img')).every(i=>i.complete&&i.naturalWidth>0)")
    for width in [320,390,1440]:
     page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
     page.evaluate('window.scrollTo(0,document.documentElement.scrollHeight)')
     source.click(trial=True)
     link_box=source.bounding_box();nav_box=page.locator('.bottom-nav').bounding_box()
     assert link_box['y']+link_box['height']<=nav_box['y'],'Source link is covered by bottom navigation'
     page.screenshot(path=str(OUT/f'external-{width}.png'),full_page=True)
    page.get_by_role('button',name='Далі',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
    page.get_by_role('button',name='На головний екран «Тести»',exact=True).click()
    draft,draft_question,draft_path=open_question('37:8')
    expect(panel.get_by_role('status')).to_contain_text('Пояснення готується')
    expect(panel.get_by_role('link')).to_have_count(0);assert 'external' not in api('GET',draft_path)
    page.get_by_role('button',name='Далі',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
    exam=api('POST','/api/exams',{'request_id':str(uuid4()),'category':'B'})
    api('GET',path,status=403);api('GET',draft_path,status=403)
    q=exam['questions'][0]['id'];ordinal=db.execute('SELECT ordinal FROM answer_option WHERE question_id=%s AND is_correct',(q,)).fetchone()['ordinal']
    result=api('POST','/api/answers?mode=exam',{'run_id':exam['id'],'attempt_id':str(uuid4()),'question_id':q,'selected_ordinal':ordinal})
    assert 'correct_ordinal' not in result and 'correct_answer' not in result and 'external' not in result
    api('GET',f"/api/runs/{exam['id']}/questions/{q}/explanation",status=403)
    api('POST',f"/api/exams/{exam['id']}/finish")
    assert api('GET',path)['status']=='ready'
    assert not errors,errors
    report={'passed':True,'ui_question':'45:21','medical_candidate_hidden':'37:8','viewports':[320,390,1440],
     'image_loaded':True,'source_href_checked':True,'active_exam_gates':True,'retry_idempotent':True,
     'fresh_QA_profile':str(profile),'preexisting_profile_used':False,'clear_requests':0,'page_errors':errors}
    with (OUT/'report.json').open('x',encoding='utf8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps(report))
  finally:browser.close()

if __name__=='__main__':run()
