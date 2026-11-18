"""300 real questions; live permission fallback plus isolated viewer previews.

Only a fresh anonymous profile is used. Preview grants are synthetic and ALWAYS
rolled back before rendering. Playwright intercepts preview transport locally;
the running application never receives an explanation-use permission. The
report deliberately distinguishes previews from a published 300-question pilot.
"""
from contextlib import nullcontext
import argparse
import hashlib,json,re,sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from backend.app.explanations import ExplanationStore
from backend.app.theory_illustrations import TheoryImageStore

BASE='http://127.0.0.1:5173'
OUT=ROOT/'database/generated/explanation-illustrations/browser'
CATEGORIES=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']


def run(smoke=False,live_mode=False,expanded=False):
 OUT.mkdir(parents=True,exist_ok=True)
 ledger=json.loads((ROOT/'docs/illustrations'/('explanation-expanded-review.json' if expanded else 'explanation-pilot-300.json')).read_text(encoding='utf8'))
 reviews={q['question_id']:q for q in ledger['questions']}
 if expanded:
  # One real selected question per normative section, plus each high-risk
  # replacement discovered during visual review. The full API audit checks all.
  sections=set();samples={}
  critical={'1:39','1:74','4:6','4:14','5:1','5:12','8.1:69','8.1:73','11:27','11:30','11:33','11:34','11:37','20:18','22:1','22:2','23:13','23:15','23:17','43:19','54:18'}
  for index,q in enumerate(reviews.values(),1):
   if not q['selections']:continue
   section=q['selections'][0]['section']
   if section not in sections or q['source_key'] in critical:
    samples[q['question_id']]={**q,'index':10000+index};sections.add(section)
  reviews=samples
 if smoke:reviews={i:q for i,q in reviews.items() if q['index'] in (2,101,104,140,177,195,219,258,298,300)}
 question_data=json.loads((ROOT/'database/generated/explanation-illustrations/inventory.json').read_text(encoding='utf8'))['questions'] if expanded else json.loads((ROOT/'database/generated/explanation-illustrations/pilot-proposals.json').read_text(encoding='utf8'))
 questions={q['id']:q for q in question_data}
 checks=[];errors=[];checked=[];previews={};run_id=None;run_order=[]
 with ProjectPostgres().connect() as db,sync_playwright() as p:
  before_grants=db.execute('SELECT * FROM explanation_artwork_permission ORDER BY illustration_id').fetchall()
  if not live_mode:assert not any(r['allowed'] for r in before_grants),'Use --live for the confirmed-permission pilot.'
  class Pool:
   def connection(self):return nullcontext(db)
  store=ExplanationStore(SimpleNamespace(pool=Pool()))
  browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
  try:
   context=browser.new_context(viewport={'width':1440,'height':1000},has_touch=True,reduced_motion='reduce')
   context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
   response=context.request.get(BASE+'/api/session');assert response.status==200
   headers={'X-CSRF-Token':response.json()['csrf_token']}
   token=next(c['value'] for c in context.cookies() if c['name']=='pdr_anonymous')
   profile=db.execute('SELECT id FROM anonymous_profile WHERE token_sha256=%s',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()['id']
   def api(method,path,data=None,status=200):
    r=context.request.fetch(BASE+path,method=method,headers=headers,data=data)
    assert r.status==status,(path,r.status,r.text()[:300])
    return r.json()
   api('PATCH','/api/me/preferences',{'categories':CATEGORIES,'auto_advance':False,'sound_enabled':False,'color_scheme':'light'})
   page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
   def start(route):
    nonlocal run_id,run_order
    if route.request.method!='POST':route.continue_();return
    data={'request_id':str(uuid4()),'size':len(reviews),'categories':CATEGORIES,'question_ids':list(reviews)}
    result=route.fetch(post_data=json.dumps(data),headers={**route.request.headers,'content-type':'application/json'})
    assert result.status==200,result.text();run_id=result.json()['id'];run_order=[q['id'] for q in result.json()['questions']];route.fulfill(response=result)
   page.route('**/api/runs',start)
   def explanation(route):
    qid=int(re.search(r'/questions/(\d+)/',route.request.url).group(1));review=reviews[qid]
    live=route.fetch();assert live.status==200,live.text()
    actual=live.json();assert actual['status']=='ready'
    if live_mode:
     assert len(actual.get('illustrations',[]))==len(review['selections']),(qid,actual)
     previews[qid]=actual
     route.fulfill(response=live);return
    assert not actual.get('illustrations')
    if review['selections']:
     with db.transaction(force_rollback=True):
      for s in review['selections']:
       db.execute('''INSERT INTO explanation_artwork_permission(illustration_id,allowed,usage_scope,illustration_sha256,evidence)
        VALUES(%s,true,'test_explanations',%s,'SYNTHETIC BROWSER TRANSPORT ONLY; forced rollback before rendering; no actual grant')''',
        (s['illustration_id'],s['illustration_sha256']))
      payload=store.read(profile,run_id,qid)
      assert len(payload['illustrations'])==len(review['selections']),(qid,payload)
     payload=json.loads(json.dumps(payload,default=str))
     previews[qid]=payload
     route.fulfill(response=live,json=payload)
    else:route.fulfill(response=live)
   def media(route):
    qid,selected=map(int,re.search(r'/questions/(\d+)/explanation/illustrations/(\d+)',route.request.url).groups())
    assert any(i['id']==selected and i['url']==route.request.url.split(BASE)[1] for i in previews[qid]['illustrations'])
    row=db.execute('SELECT i.* FROM explanation_illustration m JOIN regulation_illustration i ON i.id=m.illustration_id WHERE m.id=%s AND m.question_id=%s',(selected,qid)).fetchone()
    data,kind=TheoryImageStore().read(row);route.fulfill(status=200,body=data,content_type=kind,headers={'Cache-Control':'no-store'})
   page.route(re.compile(r'/api/runs/[^/]+/questions/\d+/explanation$'),explanation)
   if not live_mode:page.route(re.compile(r'/api/runs/[^/]+/questions/\d+/explanation/illustrations/\d+$'),media)
   page.goto(BASE);page.get_by_role('button',name='За темами',exact=True).click()
   topic=api('GET','/api/me/topics?categories=B')[0]
   page.get_by_role('button',name=re.compile(re.escape(topic['title']))).click()
   page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click()
   expect(page.locator('[data-screen="quiz"]')).to_be_visible()
   for index,qid in enumerate(run_order):
    review=reviews[qid];q=questions[qid];expect(page.locator('#question-title')).to_have_text(q['body'])
    expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
    if index==0:api('GET',f'/api/runs/{run_id}/questions/{qid}/explanation',status=403)
    right=next(o['ordinal'] for o in q['options'] if o['is_correct'])
    page.locator('.answer-option').nth(right-1).click()
    expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_enabled()
    page.get_by_role('button',name='Пояснення',exact=True).click()
    panel=page.locator('.question-explanation');expect(panel.locator('blockquote').first).to_be_visible()
    expect(panel.locator('.rule-illustration')).to_have_count(len(review['selections']))
    for s in review['selections']:
     selected=db.execute('SELECT id FROM explanation_illustration WHERE question_id=%s AND illustration_id=%s',(qid,s['illustration_id'])).fetchone()['id']
     figure=panel.locator(f'[data-illustration-id="{selected}"]');figure.scroll_into_view_if_needed()
     expect(figure.locator('figcaption strong')).to_have_text(s['caption'])
     assert 'None' not in s['caption']
     expect(figure.locator('img')).to_have_js_property('complete',True)
     assert figure.locator('img').evaluate('(i)=>i.naturalWidth>0&&i.naturalHeight>0')
     article=figure.locator('xpath=ancestor::article[1]')
     body=next(r['body'] for r in q['rules'] if r['block_id']==s['block_id'])
     expect(article.locator('blockquote')).to_have_text(body)
     rect=figure.locator('img').bounding_box();assert abs(rect['width']/rect['height']-s['width']/s['height'])<.025
    if expanded or review['index'] in (2,101,104,140,177,195,219,258,298):
     page.screenshot(path=str(OUT/f"preview-question-{q['source_key'].replace(':','-')}.png"),full_page=True)
    checked.append({'source_key':review['source_key'],'question_id':qid,'selected_artwork':[s['illustration_id'] for s in review['selections']],
      'live_images':len(review['selections']) if live_mode else 0,'preview_images':0 if live_mode else len(review['selections']),'exact_blocks':True})
    if (index+1)%30==0:print(f'Browser {index+1}/{len(reviews)}: {"live approved images" if live_mode else "isolated previews"}; exact bindings decoded',flush=True)
    if index<len(reviews)-1:page.get_by_role('button',name='Далі',exact=True).click()
   # The last question has a wide source diagram, suitable for panning.
   opener=page.locator('.question-explanation .rule-illustration-open').first
   for width,height in ((320,780),(390,844),(768,1024),(1440,1000)):
    page.set_viewport_size({'width':width,'height':height});opener.scroll_into_view_if_needed()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
    opener.click();dialog=page.get_by_role('dialog');expect(dialog).to_be_visible()
    rect=dialog.bounding_box();assert abs(rect['width']-width)<2 and abs(rect['height']-height)<2
    for _ in range(6):page.get_by_role('button',name='Збільшити ілюстрацію',exact=True).click()
    expect(page.get_by_role('button',name='Скинути масштаб')).to_have_text('400%')
    frame=page.locator('.illustration-viewport');box=frame.bounding_box()
    page.mouse.move(box['x']+220,box['y']+100);page.mouse.down();page.mouse.move(box['x']+60,box['y']+30,steps=4);page.mouse.up()
    assert frame.evaluate('(e)=>e.scrollLeft')>0
    page.screenshot(path=str(OUT/f'preview-fullscreen-{width}.png'))
    page.keyboard.press('Escape');expect(dialog).not_to_be_visible();expect(opener).to_be_focused()
   page.set_viewport_size({'width':390,'height':844});opener.click();frame=page.locator('.illustration-viewport');box=frame.bounding_box();cdp=context.new_cdp_session(page)
   y=box['y']+min(250,box['height']/2)
   def touch(kind,xs):cdp.send('Input.dispatchTouchEvent',{'type':kind,'touchPoints':[{'x':x,'y':y,'id':i+1} for i,x in enumerate(xs)]})
   touch('touchStart',[140,240]);touch('touchMove',[90,290]);touch('touchEnd',[])
   expect(page.get_by_role('button',name='Скинути масштаб')).to_have_text('200%')
   touch('touchStart',[260]);touch('touchMove',[120]);touch('touchEnd',[]);assert frame.evaluate('(e)=>e.scrollLeft')>0
   page.keyboard.press('Escape');checks.append('four_widths_fullscreen_400_percent_mouse_pan_and_real_touch_pinch_pan')
   page.get_by_role('button',name='Зберегти запитання',exact=True).click();expect(page.get_by_role('button',name='Прибрати зі збережених',exact=True)).to_be_visible()
   s=reviews[run_order[-1]]['selections'][0]
   page.locator('.question-explanation article').filter(has=page.locator('.rule-illustration')).first.get_by_role('button',name='Перейти до теорії',exact=True).click()
   expect(page.locator('[data-screen="theory-section"]')).to_be_visible();assert page.url.endswith(f"#theory/section/{s['section']}/{s['locator']}")
   page.get_by_role('button',name='Повернутися до тесту',exact=True).click();expect(page.locator('.quiz-counter')).to_have_text(f'{len(reviews)} / {len(reviews)}')
   expect(page.locator('.answer-option').first).to_be_disabled();expect(page.get_by_role('button',name='Прибрати зі збережених',exact=True)).to_be_visible()
   checks.append('exact_theory_deep_link_returns_to_same_answered_bookmarked_question')
   exam=api('POST','/api/exams',{'request_id':str(uuid4()),'category':'B'})
   try:
    eq=exam['questions'][0]['id'];assert 'correct_ordinal' not in json.dumps(exam)
    api('GET',f'/api/runs/{run_id}/questions/{run_order[-1]}/explanation',status=403)
    api('GET',f'/api/runs/{run_id}/questions/{run_order[-1]}/explanation/illustrations/1',status=403)
    api('GET',f"/api/runs/{exam['id']}/questions/{eq}/explanation",status=403)
   finally:api('POST',f"/api/exams/{exam['id']}/finish")
   checks.append('live_exam_blocks_own_explanation_and_old_practice_metadata_and_media')
   assert db.execute('SELECT * FROM explanation_artwork_permission ORDER BY illustration_id').fetchall()==before_grants
   assert not errors,errors
   report={'passed':True,'published_pilot':live_mode,'permission_status':'confirmed' if live_mode else 'pending_confirmation','questions_checked':len(checked),
    'selected_questions':sum(bool(r['live_images'] or r['preview_images']) for r in checked),'preview_placements':sum(r['preview_images'] for r in checked),'live_explanations_with_images':sum(bool(r['live_images']) for r in checked),
    'viewports':[320,390,768,1440],'checks':checks,'questions':checked,'page_errors':errors,'permissions_unchanged':True}
   report_name='expanded-live-report.json' if expanded else ('live-smoke-report.json' if smoke else 'live-report.json') if live_mode else ('smoke-report.json' if smoke else 'report.json')
   (OUT/report_name).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(json.dumps({k:v for k,v in report.items() if k!='questions'}),flush=True)
  finally:browser.close()


if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--smoke',action='store_true');parser.add_argument('--live',action='store_true');parser.add_argument('--expanded',action='store_true');args=parser.parse_args();run(args.smoke,args.live,args.expanded)
