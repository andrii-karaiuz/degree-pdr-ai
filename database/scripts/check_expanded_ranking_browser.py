"""Chrome QA for the current 226-file archive and 126-position audit."""
import json,sys
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2];UI=ROOT/'database/review-ui/ranking-selection';HTML=UI/'index.html';COVERAGE=UI/'source-coverage.html';OUT=ROOT/'database/generated/ranking-screens/20261118'

def main():
 report={'passed':False,'errors':[],'network_requests':[],'widths':[320,390,768,1440]}
 with sync_playwright() as p:
  b=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
  c=b.new_context(accept_downloads=True);c.route('http://**',lambda r:(report['network_requests'].append(r.request.url),r.abort()));c.route('https://**',lambda r:(report['network_requests'].append(r.request.url),r.abort()))
  page=c.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)));expect.set_options(timeout=15000)
  page.goto(HTML.as_uri());expect(page.locator('#questionSelect option')).to_have_count(106)
  assert page.evaluate('Object.values(RankingEditor.getState().decisions).every(d=>d.decision==="unreviewed")')
  expect(page.locator('#issueTitle')).to_contain_text('Потребують уточнення: 1');expect(page.locator('#issueTitle')).to_contain_text('Уже в основних: 19')
  expect(page.locator('#coverageTitle')).to_contain_text('Повнота архіву: 125 / 126')
  page.locator('#coverage summary').click();cov=page.context.new_page();cov.goto(COVERAGE.as_uri());cov.wait_for_load_state();expect(cov.locator('tbody tr')).to_have_count(127);expect(cov.get_by_text('missing_screenshot',exact=True)).to_have_count(1)
  cov.close();page.bring_to_front()
  # Direct hash opens a mapped candidate without exposing a key as an approval.
  first=page.locator('#questionSelect option').first.get_attribute('value');page.goto(HTML.as_uri()+'#question/'+first);expect(page.locator('#card')).to_be_visible();assert page.locator('#number').inner_text().startswith('Запитання ')
  # All candidate decisions begin unreviewed and an explicit author choice persists.
  page.get_by_role('button',name='Авторський вибір',exact=True).click();page.reload();expect(page.get_by_role('button',name='Авторський вибір',exact=True)).to_have_class('active')
  assert page.evaluate('(id)=>RankingEditor.getState().decisions[id].decision',first)=='author'
  # Search and status filtering operate on the new candidates.
  page.fill('#search',page.locator('#number').inner_text().split()[-1]);expect(page.locator('#questionSelect option')).to_have_count(1);page.fill('#search','');page.select_option('#filter','author');expect(page.locator('#questionSelect option')).to_have_count(1);page.select_option('#filter','all')
  mapped=page.evaluate("()=>Object.fromEntries(RankingEditor.getState().candidates.flatMap(c=>c.sources.map(s=>[String(s.source_position),c.source_key])))")
  assert {str(k):mapped.get(str(k)) for k in [7,37,89,94,106]}=={'7':'15:3','37':'33:9','89':'9:5','94':'15:47','106':'33:325'}
  assert mapped.get('86') is None
  for key in ['15:3','33:9','9:5','15:47','33:325']:
   qid=page.evaluate("(key)=>RankingEditor.getState().candidates.find(c=>c.source_key===key).id",key);page.select_option('#questionSelect',qid);expect(page.locator('#body')).not_to_be_empty();assert page.locator('#options li').count()==page.evaluate("(key)=>RankingEditor.bank.questions.find(q=>q.source_key===key).options.length",key);expect(page.locator('#key')).to_contain_text('Правильна відповідь')
  alternatives=page.evaluate("()=>RankingEditor.getState().candidates.filter(c=>c.alternative_group==='source-position-63').map(c=>c.source_key)")
  assert alternatives==['37:19','37:34']
  alt_first=page.evaluate("()=>RankingEditor.getState().candidates.find(c=>c.source_key==='37:19').id");page.select_option('#questionSelect',alt_first);expect(page.locator('#mappingNote')).to_be_visible();expect(page.locator('#body')).to_contain_text('Ви не бачите джерело кровотечі')
  page.locator('[data-decision=main]').click();alt_second=page.evaluate("()=>RankingEditor.getState().candidates.find(c=>c.source_key==='37:34').id");page.select_option('#questionSelect',alt_second);page.locator('[data-decision=main]').click();expect(page.locator('#message')).to_contain_text('лише один відповідник');page.evaluate('localStorage.clear()');page.reload()
  # Image modal and 400% zoom are checked on a mapped candidate with a bank image.
  image_id=page.evaluate("()=>{for(const o of document.querySelectorAll('#questionSelect option')){document.querySelector('#questionSelect').value=o.value;window.RankingEditor.render();if(document.querySelector('#images img'))return o.value}return null}")
  assert image_id;expect(page.locator('#images img')).to_have_count(1);page.locator('#images img').click();expect(page.locator('#imageDialog')).to_be_visible();page.locator('#zoom').evaluate('(el)=>{el.value=400;el.dispatchEvent(new Event("input",{bubbles:true}))}');expect(page.locator('#zoomLabel')).to_have_text('400%');page.click('#closeImage')
  # Fill only the available 20 slots in this isolated context and verify the
  # approved export excludes held/unreviewed entries.
  page.select_option('#filter','all');opts=page.locator('#questionSelect option').all();
  for option in opts[:20]:
   page.select_option('#questionSelect',option.get_attribute('value'));page.locator('[data-decision=main]').click()
  expect(page.locator('#counts')).to_contain_text('До основних: 20 / 20');
  with page.expect_download() as dl:page.click('#approved')
  approved=json.loads(dl.value.path().read_text(encoding='utf8'))
  assert len(approved['payload']['candidates'])==20 and all(d['decision']=='main' for d in approved['payload']['decisions'])
  for width in report['widths']:
   page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1');page.screenshot(path=str(OUT/f'expanded-editor-{width}.png'),full_page=False)
  report.update(passed=True,candidates=106,unresolved=1,excluded_existing=19,coverage_positions=126,missing_positions=1,main_cap=20,
   all_initially_unreviewed=True,author_persisted=True,approved_export_count=20,image_zoom=400,chrome=b.version)
  assert not report['errors'] and not report['network_requests'];c.close();b.close()
 (OUT/'expanded-browser-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
