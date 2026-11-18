"""Reviewed PDR links on real questions; isolated cookies, no clearing requests."""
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
 ROOT/'database/generated/pdr-candidate-review/browser'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))

def main():
 if not OUT.is_relative_to(ROOT/'database/generated'):raise ValueError('Reports must stay outside Git')
 OUT.mkdir(parents=True,exist_ok=True)
 with ProjectPostgres().connect() as db,sync_playwright() as p:
  previous={str(r['id']) for r in db.execute('SELECT id FROM anonymous_profile')}
  browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
  try:
   with browser.new_context(viewport={'width':390,'height':900}) as context:
    context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
    session=context.request.get(BASE+'/api/session');assert session.status==200
    headers={'X-CSRF-Token':session.json()['csrf_token']}
    token=next(c['value'] for c in context.cookies() if c['name']=='pdr_anonymous')
    profile=db.execute('SELECT id FROM anonymous_profile WHERE token_sha256=%s',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()['id']
    assert str(profile) not in previous
    def api(method,path,body=None,status=200):
     assert method!='DELETE' and '/clear' not in path
     r=context.request.fetch(BASE+path,method=method,headers=headers,data=body)
     assert r.status==status,(path,r.status,r.text())
     return r.json()
    api('PATCH','/api/me/preferences',{'categories':['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T'],'auto_advance':False,'color_scheme':'light'})
    errors=[];page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(BASE);checks=[];first_path=None
    for key in ['15:2','16.2:1','6:16','51:42','33:293','10:24','35:155']:
     if not page.get_by_role('textbox',name='Пошук запитань',exact=True).is_visible():
      page.get_by_role('button',name='Пошук запитань',exact=True).click()
     page.get_by_role('textbox',name='Пошук запитань',exact=True).fill(key)
     expect(page.locator('.search-result-row')).to_have_count(1)
     with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as response:
      page.locator('.search-result-row').click()
     run=response.value.json();assert 'correct_ordinal' not in json.dumps(run)
     assert db.execute('SELECT analytics_origin FROM learning_run WHERE id=%s',(run['id'],)).fetchone()['analytics_origin']!='learner'
     qid=db.execute('SELECT id FROM practice_question WHERE source_key=%s',(key,)).fetchone()['id']
     path=f"/api/runs/{run['id']}/questions/{qid}/explanation"
     if first_path is None:first_path=path
     api('GET',path,status=403);expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
     page.wait_for_function("Array.from(document.querySelectorAll('.question-images img')).every(i=>i.complete&&i.naturalWidth>0)")
     ordinal=db.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct',(qid,)).fetchone()['ordinal']
     with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as answered:
      page.locator('.answer-option').nth(ordinal-1).click()
     assert answered.value.status==200
     assert api('POST','/api/answers',answered.value.request.post_data_json)==answered.value.json()
     page.get_by_role('button',name='Пояснення',exact=True).click()
     panel=page.locator('.question-explanation')
     status=db.execute('SELECT status FROM question_rule_review WHERE question_id=%s AND revision_id=2',(qid,)).fetchone()['status']
     if status=='verified':
      rows=db.execute('''SELECT b.body,b.locator FROM regulation_question m JOIN regulation_block b ON b.id=m.block_id
       WHERE m.question_id=%s AND m.revision_id=2 ORDER BY priority''',(qid,)).fetchall()
      expect(panel.locator('blockquote')).to_have_count(len(rows))
      for block,row in zip(panel.locator('blockquote').all(),rows):expect(block).to_have_text(row['body'])
      if key=='15:2':
       for width in [320,390,1440]:
        page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.screenshot(path=str(OUT/f'confirmed-15-2-{width}.png'),full_page=True)
       panel.get_by_role('button',name='Відкрити в теорії',exact=True).first.click()
       expect(page.locator('[data-screen="theory-section"]')).to_be_visible()
       expect(page.locator('#rule-'+rows[0]['locator'])).to_be_visible()
       page.get_by_role('button',name='Повернутися до тесту',exact=True).click()
       expect(page.locator('.answer-option').first).to_be_disabled()
       expect(page.locator('.quiz-counter')).to_have_text('1 / 1')
      for width in [320,1440]:
       page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
     else:
      expect(panel.get_by_role('status')).to_contain_text('Пояснення готується')
      expect(panel.locator('blockquote')).to_have_count(0)
     checks.append({'source_key':key,'status':status,'api_gate_and_retry':True})
     page.get_by_role('button',name='Далі',exact=True).click()
     expect(page.locator('[data-screen="results"]')).to_be_visible()
     page.get_by_role('button',name='На головний екран «Тести»',exact=True).click()
    exam=api('POST','/api/exams',{'request_id':str(uuid4()),'category':'B'})
    api('GET',first_path,status=403)
    qid=exam['questions'][0]['id'];ordinal=db.execute('SELECT ordinal FROM answer_option WHERE question_id=%s AND is_correct',(qid,)).fetchone()['ordinal']
    result=api('POST','/api/answers?mode=exam',{'run_id':exam['id'],'attempt_id':str(uuid4()),'question_id':qid,'selected_ordinal':ordinal})
    assert 'correct_ordinal' not in result and 'correct_answer' not in result
    api('GET',f"/api/runs/{exam['id']}/questions/{qid}/explanation",status=403)
    api('POST',f"/api/exams/{exam['id']}/finish")
    assert api('GET',first_path)['status']=='ready';assert not errors,errors
    report={'passed':True,'checks':checks,'viewports':[320,390,1440],'exact_normative_quotations':True,'theory_return_preserved_answer':True,
     'active_exam_gate':True,'clear_requests':0,'existing_profile_used':False,'fresh_QA_profile':str(profile),'page_errors':errors}
    with (OUT/'report.json').open('x',encoding='utf8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps(report))
  finally:browser.close()

if __name__=='__main__':main()
