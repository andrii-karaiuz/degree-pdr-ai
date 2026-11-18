"""Actual UI navigation; all answers/profiles confined to the disposable API."""
import json,sys
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'database/scripts'))
from owner_ranking_import_isolated import connect,DATABASE
BASE='http://127.0.0.1:5198';OUT=ROOT/'database/generated/practice-return-20261118'
ALL=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']

def main():
 OUT.mkdir(parents=True,exist_ok=True);report={'passed':False,'database':DATABASE,'scenarios':[],'errors':[],'production_requests':[]}
 with connect() as c:before=c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
  for source,full in [('difficult',False),('author',False),('saved',False),('mistakes',False),('search',False),('topic',False),('random',False),('difficult',True),('author',True)]:
   ctx=browser.new_context(viewport={'width':390,'height':900});ctx.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
   headers={'X-CSRF-Token':ctx.request.get(BASE+'/api/session').json()['csrf_token']}
   assert ctx.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':ALL,'auto_advance':False,'color_scheme':'light'}).ok
   first=ctx.request.get(BASE+'/api/difficult-questions').json()['items'][0];qid=first['id']
   if source in ('saved','mistakes'):
    if source=='saved':assert ctx.request.put(BASE+f'/api/bookmarks/{qid}',headers=headers).ok
    else:
     run=ctx.request.post(BASE+'/api/runs',headers=headers,data={'request_id':str(uuid4()),'categories':ALL,'size':1,'question_ids':[qid]}).json()
     with connect() as c:wrong=c.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND NOT is_correct LIMIT 1',(qid,)).fetchone()['ordinal']
     assert ctx.request.post(BASE+'/api/answers',headers=headers,data={'run_id':run['id'],'question_id':qid,'attempt_id':str(uuid4()),'selected_ordinal':wrong}).ok
   page=ctx.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
   page.on('request',lambda r:report['production_requests'].append(r.url) if ':8000/' in r.url or ':5173/' in r.url else None)
   page.goto(BASE)
   if source in ('difficult','author'):
    page.get_by_role('button',name='100 найпоширеніших помилок',exact=True).click()
    if source=='author':page.get_by_role('tab',name='Додаткові 100 від автошколи',exact=True).click()
    expect(page.locator('.collection-list article')).to_have_count(100)
    for width in [320,390,1440]:
     page.set_viewport_size({'width':width,'height':900});page.evaluate('scrollTo(0,0)');button=page.locator('.ranking-start-all');box=button.bounding_box();panel=page.locator('#ranking-panel').bounding_box()
     assert abs(box['width']-panel['width'])<1 and abs(box['x']-panel['x'])<1
     assert not page.locator('.collection-heading').count();page.screenshot(path=str(OUT/f'{source}-{width}.png'))
    target=page.get_by_role('button',name='Пройти всі',exact=True) if full else page.locator('.collection-question').nth(8)
   elif source in ('saved','mistakes'):
    page.get_by_role('button',name='Закладки' if source=='saved' else 'Мої помилки',exact=True).click();target=page.locator('.collection-question').first
   elif source=='search':
    page.get_by_role('button',name='Пошук запитань',exact=True).click();page.get_by_role('textbox',name='Пошук запитань',exact=True).fill(first['source_key']);target=page.locator('.search-result-row').first
   else:
    page.get_by_role('button',name='За темами' if source=='topic' else 'Випадкові питання',exact=True).click()
    if source=='topic':page.locator('.topic-row').first.click()
    page.get_by_role('slider').fill('1');target=page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True)
   target.scroll_into_view_if_needed();original_scroll=page.evaluate('scrollY')
   with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as created:target.click()
   run=created.value.json();ids=[q['id'] for q in run['questions']];expect(page.locator('[data-screen="quiz"]')).to_be_visible()
   assert len(ids)==(100 if full else 1),(source,len(ids))
   for i in range(len(ids)):
    page.locator('.answer-option').first.click();expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_enabled();page.get_by_role('button',name='Далі',exact=True).click()
   expect(page.locator('[data-screen="results"]')).to_be_visible()
   if not full:
    with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as repeated:page.get_by_role('button',name='Пройти ще раз',exact=True).click()
    assert [q['id'] for q in repeated.value.json()['questions']]==ids
    page.locator('.answer-option').first.click();expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_enabled();page.get_by_role('button',name='Далі',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
   label={'difficult':'Повернутися до основних 100','author':'Повернутися до додаткових 100','saved':'Повернутися до закладок','mistakes':'Повернутися до моїх помилок','search':'Повернутися до пошуку','topic':'Обрати іншу тему','random':'Повернутися до випадкових запитань'}[source]
   page.get_by_role('button',name=label,exact=True).click();destination={'topic':'topics','random':'random-settings'}.get(source,source)
   expect(page.locator(f'[data-screen="{destination}"]')).to_be_visible()
   if source in ('difficult','author'):
    expect(page.locator('.collection-question')).to_have_count(100)
    expect(page.get_by_role('tab',name='Основні 100' if source=='difficult' else 'Додаткові 100 від автошколи')).to_have_attribute('aria-selected','true')
    page.wait_for_timeout(250);assert abs(page.evaluate('scrollY')-original_scroll)<10,(page.evaluate('scrollY'),original_scroll)
   if source=='search':expect(page.get_by_role('textbox',name='Пошук запитань',exact=True)).to_have_value(first['source_key'])
   report['scenarios'].append({'source':source,'questions_answered':len(ids),'return_screen':destination,'repeat_exact_question':not full,'passed':True});print(source,len(ids),'PASS',flush=True);ctx.close()
  browser.close()
 with connect() as c:assert before==c.execute('SELECT * FROM hardest_question_rating ORDER BY question_id').fetchall()
 assert not report['errors'] and not report['production_requests'],report
 report.update(passed=True,rating_unchanged=True,production_writes=0);(OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
 print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':main()
