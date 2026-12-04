"""Real Chrome, synthetic learners and isolated PostgreSQL only."""
import json,socket,time
from contextlib import ExitStack
from threading import Thread
from unittest.mock import patch
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect
from check_accounts_browser import prepare,CHROME,OUT,state,PASSWORD
from check_cabinet_browser import answers,api
from author_notes_isolated import connect,DATABASE

def run(origin,mailbox):
 with sync_playwright() as p,ExitStack() as cleanup:
  browser=cleanup.enter_context(p.chromium.launch(executable_path=CHROME,headless=True))
  context=browser.new_context(viewport={'width':1440,'height':1000})
  headers={'X-CSRF-Token':state(context,origin)['csrf_token']}
  email='alias-'+uuid4().hex+'@test.invalid'
  terms=context.request.get(origin+'/api/account/methods').json()['registration_terms']['version']
  challenge=context.request.post(origin+'/api/account/challenge',headers=headers,data={'purpose':'register','channel':'email','destination':email,'terms_version':terms}).json()
  result=context.request.post(origin+'/api/account/challenge/verify',headers=headers,data={'id':challenge['id'],'code':mailbox[email],'password':PASSWORD,'first_name':'Марія','last_name':'Коваль','terms_version':terms})
  assert result.ok,result.text()
  identity=state(context,origin)['account']['id']
  def exclude():
   with connect(write=True) as c:c.execute('UPDATE learner_account SET is_test=true WHERE id=%s',(identity,))
  cleanup.callback(exclude)
  with connect() as c:ids=[c.execute("SELECT id FROM practice_question WHERE source_key='1:1'").fetchone()['id']]
  run_id=answers(context,origin,ids)
  with connect(write=True) as c:
   assert c.info.dbname==DATABASE
   c.execute('UPDATE learner_account SET is_test=false WHERE id=%s',(identity,))
   c.execute("UPDATE learning_run SET analytics_origin='learner' WHERE id=%s",(run_id,))
  baseline=context.request.get(origin+'/api/me/statistics?categories=B').json()
  context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
  page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
  page.goto(origin+'/#parameters')
  expect(page.locator('.cabinet-menu-card')).to_have_count(4)
  expect(page.get_by_role('region',name='Мій прогрес')).to_be_visible()
  expect(page.locator('#settings-progress')).not_to_contain_text('%')
  expect(page.get_by_role('button',name='Мій прогрес',exact=True)).to_have_count(0)
  expect(page.locator('.account-badge')).to_have_text('Базовий')
  expect(page.get_by_label('8-значний код')).to_be_visible()
  expect(page.get_by_role('button',name="Зв'язатися з нами")).to_be_visible()
  page.get_by_role('button',name='Налаштування',exact=True).click()
  expect(page.get_by_text('Створіть псевдонім, щоб з’явитися в рейтингу.')).to_be_visible()
  field=page.get_by_label('Псевдонім у рейтингу',exact=True)
  field.fill('Admin');page.get_by_role('button',name='Зберегти псевдонім').click()
  expect(page.get_by_role('alert')).to_contain_text('не може представляти')
  nickname='Водій'+uuid4().hex.translate(str.maketrans('0123456789abcdef','абвгдеєжзиіїйклм'))[:10]
  field.fill(nickname);page.get_by_role('button',name='Зберегти псевдонім').click()
  expect(page.get_by_role('status')).to_contain_text('Псевдонім збережено')
  def top():
   page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Топ користувачів',exact=True).click()
  top();expect(page.get_by_role('row').filter(has_text=nickname)).to_be_visible()
  payload=context.request.get(origin+'/api/account/leaderboard?limit=100').json()
  assert all(set(r)=={'display_name','position','answered_unique'} for r in payload['items'])
  assert not any(secret in json.dumps(payload,ensure_ascii=False) for secret in ('Марія','Коваль',identity,email))
  page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Налаштування',exact=True).click()
  replacement=nickname+'ко';field.fill(replacement);page.get_by_role('button',name='Зберегти псевдонім').click()
  expect(page.get_by_role('status')).to_contain_text('Псевдонім збережено')
  top();expect(page.get_by_role('row').filter(has_text=replacement)).to_be_visible()
  expect(page.get_by_text(nickname,exact=True)).to_have_count(0)
  page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Налаштування',exact=True).click()
  toggle=page.get_by_role('switch');toggle.click();expect(toggle).not_to_be_checked()
  top();expect(page.get_by_text(replacement,exact=True)).to_have_count(0)
  page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Налаштування',exact=True).click()
  toggle.click();expect(toggle).to_be_checked();page.reload();expect(field).to_have_value(replacement)
  assert context.request.get(origin+'/api/me/statistics?categories=B').json()==baseline
  for width,label in [(1440,'desktop'),(390,'phone')]:
   page.set_viewport_size({'width':width,'height':900})
   page.goto(origin+'/#parameters');expect(page.get_by_role('heading',name='Кабінет',exact=True)).to_be_visible()
   page.evaluate('document.activeElement?.blur();window.scrollTo(0,0)')
   page.screenshot(path=str(OUT/f'alias-home-{label}.png'),full_page=True)
   page.get_by_role('button',name='Налаштування',exact=True).click();expect(field).to_be_visible()
   assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
   page.evaluate('document.activeElement?.blur();window.scrollTo(0,0)')
   page.screenshot(path=str(OUT/f'alias-settings-{label}.png'),full_page=True)
  for role,paid,text in [('learner',True,'PRO активний'),('admin',True,'Адміністратор')]:
   with connect(write=True) as c:c.execute('UPDATE learner_account SET role=%s,school_access=%s WHERE id=%s',(role,paid,identity))
   page.goto(origin+'/#parameters');page.reload()
   expect(page.locator('.account-badge')).to_have_text(text)
   expect(page.get_by_label('8-значний код')).not_to_be_visible()
  assert not errors,errors
  return {'passed':True,'chrome':browser.version,'base_pro_admin':True,'compact_progress':True,'nickname_creation_edit':True,'reserved_nickname_rejected':True,'nickname_only_public_response':True,'visibility_toggle':True,'statistics_preserved':True,'widths':[1440,390],'errors':errors}

def main():
 OUT.mkdir(parents=True,exist_ok=True);mailbox={}
 def deliver(_,channel,address,code):mailbox[address]=code
 with socket.socket() as listener:
  listener.bind(('127.0.0.1',0));origin=f'http://127.0.0.1:{listener.getsockname()[1]}'
  server=prepare(origin,origin)
  with patch('backend.app.account_providers.deliver',side_effect=deliver):
   thread=Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True);thread.start()
   try:
    for _ in range(150):
     if server.started:break
     time.sleep(.05)
    result=run(origin,mailbox);(OUT/'alias-browser.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result))
   finally:server.should_exit=True;thread.join(timeout=10)
if __name__=='__main__':main()
