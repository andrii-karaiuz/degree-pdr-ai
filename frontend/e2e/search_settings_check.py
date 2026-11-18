"""Real-browser search/preferences QA, always using a fresh anonymous profile.

The final progress-clear endpoint is intercepted and NEVER executed in this test.
Existing user cookies, profiles and data are not used or modified.
"""
import json,re,sys,time
from pathlib import Path
from datetime import datetime,timezone
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from backend.app.categories import VehicleCategory
BASE='http://127.0.0.1:5173'
OUT=ROOT/'database/generated/search-settings/browser'

def run():
 OUT.mkdir(parents=True,exist_ok=True);checks=[];errors=[];forbidden_clear=[];metrics=[]
 db=ProjectPostgres().connect()
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
  context=browser.new_context(viewport={'width':390,'height':844},color_scheme='light')
  context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
  context.route('**/api/me/progress/clear',lambda route:(forbidden_clear.append(route.request.url),route.abort()))
  page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
  def api(path):
   r=context.request.get(BASE+path);assert r.status==200,(path,r.status);return r.json()
  csrf=api('/api/session')['csrf_token'];headers={'X-CSRF-Token':csrf}
  assert context.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':['B'],'color_scheme':'light'}).status==200
  def home():page.get_by_role('button',name='На головний екран «Тести»',exact=True).click()
  def search(query='',filter='all'):
   home();page.get_by_role('button',name='Пошук запитань',exact=True).click()
   page.get_by_role('textbox',name='Пошук запитань',exact=True).fill(query)
   page.get_by_role('combobox',name='Фільтр пошуку',exact=True).select_option(filter)
   expect(page.locator('.search-count')).to_be_visible()
  def settings():
   page.get_by_role('navigation',name='Головна навігація').get_by_role('button',name='Параметри',exact=True).click()
   expect(page.locator('[data-screen="parameters"]')).to_be_visible()
  def preference(label,value):
   with page.expect_response(lambda r:'/api/me/preferences' in r.url and r.request.method=='PATCH') as pending:
    page.get_by_role('combobox',name=label,exact=True).select_option(value)
   assert pending.value.status==200;expect(page.get_by_role('combobox',name=label,exact=True)).to_have_value(value)
   expect(page.get_by_role('combobox',name=label,exact=True)).to_be_enabled()
  def answer(ordinal):
   for image in page.locator('.question-images img').all():expect(image).to_have_js_property('complete',True);assert image.evaluate('(i)=>i.naturalWidth>0')
   with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as pending:
    page.locator('.answer-option').nth(ordinal-1).click()
   assert pending.value.status==200;return pending.value.json(),pending.value.request.post_data_json,pending.value.url
  try:
   page.goto(BASE);expect(page.locator('.category-filter-note')).to_contain_text('Категорії: B')
   search('33:111');expect(page.locator('.search-result-row')).to_have_count(1)
   item=api('/api/search/questions?q=33%3A111&categories=B')['items'][0];qid=item['id']
   opts=db.execute('SELECT ordinal,is_correct FROM practice_answer_option WHERE question_id=%s ORDER BY ordinal',(qid,)).fetchall()
   correct=next(x['ordinal'] for x in opts if x['is_correct']);wrong=next(x['ordinal'] for x in opts if not x['is_correct'])
   page.locator('.search-result-row').click();expect(page.locator('[data-screen="quiz"]')).to_be_visible();expect(page.locator('.question-source')).to_have_text('ЗАПИТАННЯ 33:111')
   result,body,url=answer(wrong);assert not result['is_correct']
   retry=context.request.post(url,headers=headers,data=body);assert retry.status==200 and retry.json()['answered_at']==result['answered_at']
   page.get_by_role('button',name='Зберегти запитання',exact=True).click();expect(page.get_by_role('button',name='Прибрати зі збережених',exact=True)).to_be_visible()
   page.get_by_role('button',name='Далі',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
   page.get_by_role('button',name='Назад',exact=True).click();expect(page.locator('[data-screen="search"]')).to_be_visible();expect(page.get_by_role('textbox',name='Пошук запитань',exact=True)).to_have_value('33:111')
   for selection,count in [('all',1),('new',0),('mistakes',1),('correct',0),('saved',1)]:
    assert api('/api/search/questions?'+urlencode({'q':'33:111','categories':'B','selection_filter':selection}))['total']==count
   expect(page.locator('.search-result-row')).to_have_count(1);page.locator('.search-result-row').click();result,_,_=answer(correct);assert result['is_correct']
   page.get_by_role('button',name='Далі',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible();page.get_by_role('button',name='Назад',exact=True).click()
   stats=api('/api/me/statistics?categories=B');assert stats['overall']=={'answered_unique':1,'correct_answers':1,'incorrect_answers':1,'bookmarked':1,'completed_exams':0}
   checks.append('exact_id_real_image_wrong_then_correct_history_bookmark_and_idempotent_http_retry')
   checks.append('return_to_search_retains_query_and_all_five_history_filters_are_correct')
   for text in ['ПІШОХІД','пішохід']:
    t=time.perf_counter();r=api('/api/search/questions?'+urlencode({'q':text,'categories':'B'}));metrics.append({'query_kind':'ukrainian_case','total':r['total'],'seconds':round(time.perf_counter()-t,3)})
   assert metrics[0]['total']==metrics[1]['total']>0
   settings();page.get_by_role('button',name=re.compile('Вибір категорій')).click();expect(page.get_by_role('group',name='Категорії водійських прав').get_by_role('checkbox')).to_have_count(14)
   page.get_by_role('checkbox',name='Обрати всі категорії',exact=True).click();page.get_by_role('button',name='Зберегти вибір',exact=True).click();expect(page.locator('[data-screen="parameters"]')).to_be_visible()
   search('');expect(page.locator('.search-count')).to_contain_text('2 332')
   expect(page.locator('.search-result-row')).to_have_count(20)
   first_page=api('/api/search/questions?page=1');second_page=api('/api/search/questions?page=2');assert not {x['id'] for x in first_page['items']}&{x['id'] for x in second_page['items']}
   page.locator('.search-quantity-settings summary').click();page.get_by_role('button',name='Усі',exact=True).click()
   with page.expect_response(lambda r:r.url.endswith('/api/runs') and r.request.method=='POST') as pending:page.get_by_role('button',name='ТРЕНУВАТИ ДОБІРКУ',exact=True).click()
   ticket=pending.value.json();assert pending.value.status==200 and ticket['session_type']=='search' and len(ticket['question_ids'])==2332 and len(ticket['questions'])==20 and len(set(ticket['question_ids']))==2332
   expect(page.locator('[data-screen="quiz"]')).to_be_visible();expect(page.locator('.quiz-counter')).to_have_text('1 / 2332')
   page.get_by_role('button',name='Перейти до запитання 2332',exact=True).click();expect(page.locator('.question-card')).to_be_visible();expect(page.locator('.quiz-counter')).to_have_text('2332 / 2332')
   assert page.locator('.question-source').inner_text().strip().endswith(api('/api/runs/'+ticket['id']+'?page=117')['questions'][-1]['source_key'])
   page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Продовжити тест',exact=True).click();expect(page.locator('[data-screen="quiz"]')).to_be_visible()
   page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Результати',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
   expect(page.locator('.result-ring strong')).to_have_text('—');assert api('/api/me/history?categories=B')['total']==2
   page.get_by_role('button',name='Назад',exact=True).click();expect(page.locator('[data-screen="search"]')).to_be_visible()
   checks.append('all_2332_fixed_unique_ids_carousel_loads_question_bodies_in_pages_of_20')
   checks.append('continue_results_and_unanswered_questions_preserve_existing_statistics')
   settings();page.get_by_role('button',name=re.compile('Вибір категорій')).click();page.get_by_role('checkbox',name='Скасувати вибір усіх',exact=True).click()
   page.get_by_role('checkbox',name='Категорія B',exact=True).check();page.get_by_role('checkbox',name='Категорія D',exact=True).check();page.get_by_role('button',name='Зберегти вибір',exact=True).click();expect(page.locator('[data-screen="parameters"]')).to_be_visible()
   assert api('/api/me/preferences')['categories']==['B','D']
   preference('Стандартна кількість запитань','10');preference('Розмір тексту застосунку','large');preference('Тема оформлення','dark')
   assert page.locator('html').get_attribute('data-theme')=='dark'
   for width in [320,390,1440]:
    page.set_viewport_size({'width':width,'height':900});page.evaluate('scrollTo(0,0)');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
    page.screenshot(path=str(OUT/f'settings-dark-{width}.png'))
   preference('Тема оформлення','system');page.emulate_media(color_scheme='light');expect(page.locator('html')).to_have_attribute('data-theme','light');page.emulate_media(color_scheme='dark');expect(page.locator('html')).to_have_attribute('data-theme','dark')
   preference('Тема оформлення','light');preference('Розмір тексту застосунку','standard')
   page.reload();settings();expect(page.get_by_role('combobox',name='Стандартна кількість запитань',exact=True)).to_have_value('10')
   checks.append('fourteen_categories_multi_selection_postgresql_persistence_and_unique_progress')
   checks.append('light_dark_system_live_os_change_font_sizes_and_reload_restore')
   for label in ['Автоматично переходити далі','Звуки відповідей']:
    checkbox=page.get_by_role('checkbox',name=re.compile('^'+label))
    with page.expect_response(lambda r:'/api/me/preferences' in r.url and r.request.method=='PATCH') as pending:checkbox.check()
    assert pending.value.status==200
   search('');page.locator('.search-quantity-settings summary').click();page.get_by_role('slider').fill('2');page.get_by_role('button',name='ТРЕНУВАТИ ДОБІРКУ',exact=True).click();expect(page.locator('.quiz-counter')).to_have_text('1 / 2')
   answer(1);expect(page.locator('.quiz-counter')).to_have_text('2 / 2');answer(1);page.wait_for_timeout(1100);expect(page.locator('.quiz-counter')).to_have_text('2 / 2')
   page.get_by_role('button',name='Далі',exact=True).click();expect(page.locator('[data-screen="results"]')).to_be_visible()
   checks.append('auto_advance_only_after_saved_answer_sound_option_is_nonblocking_and_last_question_stays')
   settings();before_reset=api('/api/me/statistics');page.get_by_role('button',name='Відновити стандартні параметри',exact=True).click();page.get_by_role('dialog').get_by_role('button',name='Відновити',exact=True).click();expect(page.get_by_role('combobox',name='Стандартна кількість запитань',exact=True)).to_have_value('20')
   assert api('/api/me/statistics')['overall']==before_reset['overall'];assert api('/api/me/preferences')['categories']==[]
   page.locator('.reset-panel-entry').click();page.get_by_role('button',name='Скинути все до початкового стану',exact=True).click();expect(page.get_by_role('dialog').get_by_role('button',name='Скасувати',exact=True)).to_be_enabled();page.get_by_role('dialog').get_by_role('button',name='Скасувати',exact=True).click()
   page.locator('.reset-panel-entry').click();page.get_by_role('button',name='Скинути все до початкового стану',exact=True).click();expect(page.get_by_role('dialog').get_by_role('button',name='Перейти до підтвердження',exact=True)).to_be_enabled();page.get_by_role('dialog').get_by_role('button',name='Перейти до підтвердження',exact=True).click()
   expect(page.get_by_role('textbox',name='Підтвердження очищення',exact=True)).to_be_visible();expect(page.get_by_role('dialog').get_by_role('button',name='Підтвердити скидання',exact=True)).to_be_disabled()
   page.get_by_role('textbox',name='Підтвердження очищення',exact=True).fill('ОЧИСТИТИ');expect(page.get_by_role('dialog').get_by_role('button',name='Підтвердити скидання',exact=True)).to_be_enabled()
   page.get_by_role('dialog').get_by_role('button',name='Скасувати',exact=True).click();assert not forbidden_clear
   assert api('/api/me/statistics')['overall']==before_reset['overall']
   assert context.request.patch(BASE+'/api/me/preferences',data={'question_count':'10'}).status==403
   checks.append('settings_reset_preserves_history_and_bookmarks_progress_clear_double_confirmation_is_cancelled_no_deletion')
   assert context.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':['B','D'],'color_scheme':'light'}).status==200
   page.reload();settings();expect(page.get_by_role('combobox',name='Тема оформлення',exact=True)).to_have_value('light')
   for width in [320,390,1440]:
    page.set_viewport_size({'width':width,'height':900});page.evaluate('scrollTo(0,0)');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(OUT/f'settings-light-{width}.png'))
   search('Пішохід');expect(page.locator('.search-result-row')).to_have_count(20)
   for width in [320,390,1440]:
    page.set_viewport_size({'width':width,'height':900});page.evaluate('scrollTo(0,0)');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(OUT/f'search-light-{width}.png'))
   page.set_viewport_size({'width':390,'height':900});page.locator('.search-result-list').evaluate('(e)=>e.scrollIntoView({block:"start"})');page.screenshot(path=str(OUT/'search-results-390.png'))
   cookies=context.cookies();reopened=browser.new_context(viewport={'width':390,'height':844});reopened.add_cookies(cookies);reopened.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')");other=reopened.new_page();other.goto(BASE);other.get_by_role('navigation',name='Головна навігація').get_by_role('button',name='Параметри',exact=True).click();expect(other.locator('[data-screen="parameters"]')).to_be_visible();expect(other.get_by_role('combobox',name='Тема оформлення')).to_have_value('light');assert reopened.request.get(BASE+'/api/me/statistics').json()['overall']==before_reset['overall'];reopened.close()
   checks.append('new_browser_context_same_http_only_cookie_recovers_postgresql_settings_and_progress')
   # Smoke checks for untouched navigation and normative/exam endpoints.
   home();page.get_by_role('button',name='За темами',exact=True).click();expect(page.locator('[data-screen="topics"]')).to_be_visible();page.locator('.topic-row').first.click();expect(page.locator('[data-screen="settings"]')).to_be_visible();expect(page.get_by_role('slider')).to_have_value('20')
   page.get_by_role('navigation',name='Головна навігація').get_by_role('button',name='Іспит',exact=True).click();expect(page.locator('[data-screen="exam-intro"]')).to_be_visible()
   page.get_by_role('navigation',name='Головна навігація').get_by_role('button',name='Теорія',exact=True).click();expect(page.locator('[data-screen="theory-home"]')).to_be_visible();assert len(api('/api/theory/sections/1')['section']['blocks'])==139
   assert context.request.patch(BASE+'/api/me/preferences',headers=headers,data={'color_scheme':'dark'}).status==200
   page.reload();expect(page.locator('[data-screen="theory-home"]')).to_be_visible();expect(page.locator('html')).to_have_attribute('data-theme','dark')
   assert page.locator('.app-shell').evaluate('(e)=>getComputedStyle(e).color')=='rgb(40, 40, 46)'
   checks.append('theory_keeps_its_previous_light_presentation_under_dark_application_preference')
   checks.append('topic_settings_exam_and_theory_navigation_remain_functional')
   assert not errors,errors
  finally:
   context.close();browser.close();db.close()
 report={'passed':True,'checks':checks,'page_errors':errors,'progress_clear_requests':forbidden_clear,'actual_progress_deletions':0,'search_metrics':metrics,'checked_at':datetime.now(timezone.utc).isoformat()}
 (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':run()
