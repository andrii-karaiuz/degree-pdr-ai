"""Real Chrome verification against a disposable local PostgreSQL clone."""
import json
from pathlib import Path
import re
import secrets
import sys
from threading import Thread
import time
from urllib.request import urlopen
from uuid import uuid4

import uvicorn
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect,sync_playwright
from pydantic import SecretStr

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from fixed_pilot_isolated import FixedPilotDatabase
from backend.app.accounts import digest,password_hash
from backend.app.main import create_app
from backend.app.study_protocol import FIXED_CONSENT_VERSION

OUT=ROOT/'database/generated/pilot-fixed-45/chrome'
SITE='http://127.0.0.1:8053'
MANIFEST=json.loads((ROOT/'backend/app/study_fixed_questions.json').read_text(encoding='utf-8'))
KEYS={q['id']:next(o['ordinal'] for o in q['options'] if o['is_correct']) for topic in MANIFEST['topics'] for q in topic['questions']}


def api(page,path,method='GET',body=None):
    if method=='GET':return page.request.get(SITE+'/api/account'+path)
    csrf=page.request.get(SITE+'/api/session').json()['csrf_token']
    return page.request.fetch(SITE+'/api/account'+path,method=method,headers={'X-CSRF-Token':csrf},data=body)


def login(page,alias,password):
    page.goto(SITE+'/?auth=password#pilot',wait_until='domcontentloaded')
    page.get_by_label('Email, номер телефону або логін').fill(alias)
    page.locator('input[autocomplete="current-password"]').fill(password)
    page.get_by_role('button',name='Увійти',exact=True).click()
    expect(page.get_by_role('heading',name='Дослідження навчання',exact=True)).to_be_visible()


def enroll(page):
    for label,option in (('Вікова група','25–39'),('Досвід вивчення ПДР','Вивчаю ПДР самостійно'),
        ('Досвід керування транспортним засобом','Ніколи не керував(ла)'),
        ('Попереднє знайомство з реальними дорожніми ситуаціями','Час від часу')):
        page.get_by_role('button',name=re.compile('^'+label)).click()
        page.get_by_role('dialog').get_by_role('button',name=option,exact=True).click()
    expect(page.locator('.pilot-consent-choice input')).not_to_be_checked()
    page.locator('.pilot-consent-choice span').click()
    page.get_by_role('button',name='Зберегти анкету',exact=True).click()
    expect(page.get_by_role('heading',name='Ваш прогрес')).to_be_visible()


def opened(page,label,suffix):
    with page.expect_response(lambda r:r.request.method=='POST' and '/pilot/topics/' in r.url and suffix in r.url) as response:
        page.get_by_role('button',name=label,exact=True).first.click()
    assert response.value.ok,response.value.text()
    return response.value.json()


def shot(page,name):
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
    page.screenshot(path=str(OUT/name),full_page=True)


def visit(page,payload,wrong_first=False):
    questions=payload['run']['questions']
    for index,q in enumerate(questions):
        expect(page.locator('#question-title')).to_have_text(q['body'])
        page.wait_for_timeout(300)
        choices=[option['ordinal'] for option in q['options']]
        choice=next(n for n in choices if n!=KEYS[q['id']]) if wrong_first and index==0 else KEYS[q['id']]
        with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/pilot/answer')) as answer:
            page.locator('.answer-option').nth(choices.index(choice)).click()
        assert answer.value.ok,answer.value.text()
        if index==0:
            with page.expect_response(lambda r:r.url.endswith('/explanation')) as explanation:
                page.get_by_role('button',name='Пояснення',exact=True).click()
            assert explanation.value.ok
            page.wait_for_timeout(1200)
            expect(page.locator('#question-title')).to_have_text(q['body'])
            page.get_by_role('button',name='Пояснення',exact=True).click()
            page.get_by_role('button',name='Далі',exact=True).click()
        if index+1<len(questions):expect(page.locator('#question-title')).to_have_text(questions[index+1]['body'])
    expect(page.locator('[data-screen="results"]')).to_be_visible()


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    errors=[];report={'browser':'Google Chrome','environment':'local disposable PostgreSQL clone','deployed':False}
    with FixedPilotDatabase() as database:
        cfg=database.settings(pilot_terms_version=FIXED_CONSENT_VERSION,
            pilot_terms_document=(ROOT/'docs/pilot-18-combined-v3-uk.txt').read_text(encoding='utf-8'),
            pilot_controller='Synthetic browser controller',pilot_contact='research@test.invalid',pilot_retention_days=30,
            behavior_review_enabled=True,auth_secret=SecretStr('fixed browser only '+secrets.token_hex(24))).model_copy(update={
            'accounts_enabled':True,'public_origin':SITE,'allowed_origins':[SITE]})
        credentials=[]
        with database.connect(write=True) as conn,conn.transaction():
            for alias in ('test988001','test988002'):
                identity=uuid4();password=secrets.token_urlsafe(24)
                conn.execute("INSERT INTO anonymous_profile(id,token_sha256,expires_at) VALUES(%s,%s,now()+interval '2 days')",(identity,digest(uuid4().hex)))
                conn.execute('INSERT INTO learner_account(id,login,password_hash,is_test,leaderboard_visible) VALUES(%s,%s,%s,true,false)',(identity,alias,password_hash(password)))
                conn.execute("INSERT INTO study_pilot_participant(account_id,alias,admission,local_password_only) VALUES(%s,%s,'active',false)",(identity,alias))
                conn.execute('''INSERT INTO study_pilot_assignment(account_id,topic_code,position,assigned)
                    SELECT %s,a.topic_code,a.position,a.assigned FROM study_pilot_assignment a
                    JOIN study_pilot_participant p ON p.account_id=a.account_id WHERE p.alias='test1' ''',(identity,))
                credentials.append((alias,password,identity))
        app=create_app(cfg);app.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True))
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=8053,log_level='warning',access_log=False))
        worker=Thread(target=server.run,daemon=True);worker.start()
        try:
            until=time.monotonic()+20
            while time.monotonic()<until:
                try:
                    with urlopen(SITE+'/api/health',timeout=1) as response:
                        if json.load(response).get('status')=='ok':break
                except OSError:time.sleep(.1)
            else:raise RuntimeError('Isolated server did not start')
            with sync_playwright() as play:
                browser=play.chromium.launch(channel='chrome',headless=True)
                with browser.new_context(viewport={'width':1440,'height':1000},service_workers='block') as context:
                    context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
                    page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
                    alias,password,_=credentials[0]
                    login(page,alias,password);enroll(page)
                    preference=page.request.get(SITE+'/api/me/preferences').json()
                    assert preference['auto_advance'] and not preference['initialized']
                    run=opened(page,'Пройти тему','/open')['run']
                    question=run['questions'][0]
                    page.wait_for_timeout(300)
                    page.locator('.answer-option').nth([o['ordinal'] for o in question['options']].index(KEYS[question['id']])).click()
                    page.get_by_role('button',name='Пояснення',exact=True).click()
                    page.wait_for_timeout(1300)
                    expect(page.locator('#question-title')).to_have_text(question['body'])
                    shot(page,'desktop-explanation-pauses-auto.png')
                    page.get_by_role('button',name='Пояснення',exact=True).click()
                    page.get_by_role('button',name='Далі',exact=True).click()
                    page.get_by_role('button',name='Завершити тест',exact=True).click()
                    page.get_by_role('button',name='Продовжити пізніше').click()
                    page.goto(SITE+'/#parameters/settings')
                    toggle=page.get_by_role('checkbox',name='Автоматично переходити далі')
                    expect(toggle).to_be_checked();toggle.uncheck()
                    expect(toggle).not_to_be_checked()
                    page.reload();expect(toggle).not_to_be_checked()
                    assert api(page,'/logout','POST').ok
                    login(page,alias,password)
                    page.goto(SITE+'/#parameters/settings');expect(toggle).not_to_be_checked()
                    assert not page.request.get(SITE+'/api/me/preferences').json()['auto_advance']
                    report.update(default_auto_advance=True,explanation_cancels_auto=True,explicit_false_after_reload_and_login=True)
                    print('Chrome desktop: default enabled; explanations pause transition; false survives reload and login',flush=True)
                with browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,service_workers='block') as context:
                    context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
                    page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
                    login(page,*credentials[1][:2]);enroll(page)
                    overview=api(page,'/pilot').json()
                    assert {t['code']:t['total'] for t in overview['full_topics']}=={'1':15,'2':15,'33.2':15}
                    for topic in range(3):
                        payload=opened(page,'Пройти тему','/open')
                        visit(page,payload,wrong_first=True)
                        page.get_by_role('button',name='До дослідження',exact=True).click()
                        expect(page.get_by_role('heading',name='Ваш прогрес')).to_be_visible()
                        print('Chrome mobile: fixed theme '+str(topic+1)+' completed with auto advance',flush=True)
                    stages=0
                    for topic in range(3):
                        repeat=opened(page,'Почати повторення','/repeat')
                        while repeat['phase']=='review':
                            action=page.get_by_role('button',name=re.compile('Одразу до запитань|Перейти до запитань|Перевірити знання|Продовжити перевірку знань'))
                            with page.expect_response(lambda r:r.request.method=='POST' and '/pilot/topics/' in r.url and '/review/' in r.url) as started:action.first.click()
                            assert started.value.ok,started.value.text()
                            visit(page,started.value.json())
                            with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/repeat')) as more:
                                page.get_by_role('button',name='До повторення теми',exact=True).click()
                            assert more.value.ok,more.value.text()
                            repeat=more.value.json();stages+=1
                            assert stages<60
                    final=api(page,'/pilot').json()
                    assert all(t['reviewed_at'] for t in final['full_topics'])
                    shot(page,'mobile-fixed45-results.png')
                    report.update(fixed45_completed_with_auto=True,immediate_abc_repetition=True,review_stages=stages)
                browser.close()
        finally:
            server.should_exit=True;worker.join(timeout=10)
    assert not errors,errors
    report.update(javascript_errors=errors,passed=True)
    (OUT/'verification.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report),flush=True)


if __name__=='__main__':main()
