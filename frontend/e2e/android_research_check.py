"""Exercise the offline research screens and IndexedDB with a simulated Android bridge."""
import hashlib
import json
import os
from base64 import b64decode
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def main():
    output=os.environ.get('PDR_PARITY_SCREENSHOTS')
    def capture(page,name):
        if output:
            folder=Path(output)
            folder.mkdir(parents=True,exist_ok=True)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.screenshot(path=folder/(name+'.png'),animations='disabled')
    image=b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jH0sAAAAASUVORK5CYII=')
    image_url='/api/account/offline/media/1'
    content={'questions':[{'id':i,'topic_id':1,'source_key':f'1:{i}','body':f'Питання {i}',
                           'options':[{'ordinal':1,'body':'Варіант А'},{'ordinal':2,'body':'Варіант Б'}],
                           'images':[],'correct_ordinal':1,'categories':['B']} for i in range(1,21)],
             'topics':[{'id':1,'code':'1','title':'Загальні положення','question_count':20}],
             'sections':[{'id':1,'number':1,'title':'Загальні положення','groups':[],'videos':[],
                          'blocks':[{'id':1,'locator':'1.1','number':'1.1','body':'Загальні правила дорожнього руху.',
                                     'kind':'point','group_code':None,'source_anchor':None,'cells':None}]}],
             'links':[],'assets':{},'collections':{'main':[],'author':[]}}
    content['questions'][0]['images']=[{'id':1,'ordinal':1,'url':image_url}]
    content['assets'][image_url]=hashlib.sha256(image).hexdigest()
    fingerprint=hashlib.sha256(json.dumps(content,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    people=[str(uuid4()) for _ in range(4)]
    issued=datetime.now(timezone.utc)
    policy={'version':'fixture-v1','controller':'Synthetic test','contact':'test@example.test','retention_days':10,
            'document':'Тестовий текст умов участі. Лише для ізольованої перевірки.'}
    behavior_policy={**policy,'version':'fixture-behavior-v1','document':'Окрема тестова політика додаткової аналітики.'}
    state={'index':0,'offline':False,'admin':False}
    records={}
    practice_sync={}

    def route_api(route):
        if state['offline']:
            route.abort('internetdisconnected');return
        index=state['index']
        owner=people[index]
        path=route.request.url.split('/api/',1)[1]
        if path=='health':
            route.fulfill(json={'status':'ok','database':'ok'})
        elif path=='session':
            route.fulfill(json={'csrf_token':'fixture','account':{'id':owner,'authenticated':True,'login':'fixture@example.test',
                'school_access':False,'admin':state['admin'],'recent_confirmation':True,'device_limit':3,'pilot_alias':'fixture'}})
        elif path=='account/offline/prepare':
            tasks=[{'code':f'{n}','title':f'Тема {n}','position':n,'baseline_at':None,'followup_at':None,
                    'followup_due':None,'baseline':[n]} for n in (1,2,3)]
            route.fulfill(json={'permit':{'schema':1,'owner':owner,'device':'fixture','version':'fixture-v1',
                'issued':issued.isoformat(),'expires':(issued+timedelta(days=7)).isoformat()},
                'lease':'fixture-'+owner,'package':fingerprint,'content':content,'progress':[],'bookmarks':[],
                'preferences':{'categories':['B'],'question_count':'20','auto_advance':False,'sound_enabled':False,
                               'color_scheme':'light','text_size':'standard','revision':0,'initialized':True},
                'research':{'protocol':'pilot-18-v1','claim':'research-'+owner,'accepted':issued.isoformat() if index==0 else None,
                    'questionnaire_saved':index==0,'policy':policy,'behavior_policy':behavior_policy if index!=2 else None,
                    'behavior_grant':issued.isoformat() if index==0 else None,'tasks':tasks},
                'exams':[{'id':str(uuid4()),'ticket':'exam-'+owner,'category':'B','questions':list(range(1,21))}]})
        elif path=='account/offline/organizer/authorize':
            route.fulfill(status=200 if state['admin'] else 403,json={'allowed':state['admin']})
        elif path=='account/offline/media/1':
            route.fulfill(content_type='image/png',body=image)
        elif state['admin'] and path=='account/offline/organizer/run':
            body=route.request.post_data_json
            practice_sync[body['id']]=body
            route.fulfill(json={'id':body['id'],'server_run':body['id'],'answers':[a['id'] for a in body['answers']],
                                'finished':bool(body['finished_at']),'received_at':datetime.now(timezone.utc).isoformat()})
        elif state['admin'] and path in {'account/offline/organizer/research','account/offline/organizer/exam'}:
            body=route.request.post_data_json
            assert body['id'] not in records
            records[body['id']]=body
            route.fulfill(json={'id':body['id'],'saved':True,'received_at':datetime.now(timezone.utc).isoformat()})
        else:
            route.fulfill(status=404,json={'detail':'synthetic fixture'})

    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':390,'height':844})
        context.route('**/api/**',route_api)
        context.add_init_script("""
        const device=sessionStorage.getItem('device-storage')==='enabled';
        const profiles='fixture-native-profile:';
        const content='fixture-native-content:';
        const names=(prefix)=>Object.keys(localStorage).filter(key=>key.startsWith(prefix)).map(key=>key.slice(prefix.length));
        const chunks=new Map();
        function execute(command){
          const {operation,id,field,vault,outbox,offset,value,type}=command;
          if(operation==='list')return JSON.stringify(names(profiles));
          if(operation==='managed-list')return '[]';
          if(operation==='content-list')return JSON.stringify(names(content+'media/'));
          if(operation==='content-pack'){localStorage.setItem(content+'packs/'+id,value);return 'ok';}
          if(operation==='content-write'){
            if(!offset)chunks.set(id,[]);
            chunks.get(id).push(atob(value));return 'ok';
          }
          if(operation==='content-finish'){
            localStorage.setItem(content+'media/'+id,JSON.stringify({type,value:btoa(chunks.get(id).join(''))}));
            chunks.delete(id);return 'ok';
          }
          const key=profiles+id;
          const record=JSON.parse(localStorage.getItem(key)||'{}');
          if(operation==='read')return JSON.stringify(record[field]??null);
          if(operation==='migrate'&&record.vault)return 'ok';
          localStorage.setItem(key,JSON.stringify({...record,...(vault?{vault}:{}),...(outbox?{outbox}:{})}));
          return 'ok';
        }
        const network=window.fetch.bind(window);
        window.fetch=async(url,options)=>{
          if(typeof url!=='string'||!url.startsWith('/offline-local/'))return network(url,options);
          const relative=url.slice('/offline-local/'.length);
          const value=localStorage.getItem(content+relative);
          if(!value)return new Response(null,{status:404});
          if(relative.startsWith('packs/'))return new Response(value,{headers:{'Content-Type':'application/json'}});
          const image=JSON.parse(value);
          return new Response(Uint8Array.from(atob(image.value),c=>c.charCodeAt(0)),{headers:{'Content-Type':'image/'+image.type}});
        };
        window.PdrOfflineNative={postMessage(message){
          const elapsed=Math.floor(performance.timeOrigin+performance.now());
          const boot=sessionStorage.getItem('fixture-boot')||1;
          queueMicrotask(()=>this.onmessage?.({data:message==='clock'?boot+':'+elapsed+':6000000000'+(device?':1':''):
            message==='forget-session'?'ok':message.startsWith('storage:')?execute(JSON.parse(message.slice(8))):btoa(message.slice(4,36))}));
        }};
        """)
        page=context.new_page()
        page.set_default_timeout(12000)
        page.set_viewport_size({'width':390,'height':844})
        page.goto(os.environ.get('PDR_OFFLINE_E2E_URL','http://127.0.0.1:5173')+'/#offline')
        expect(page.get_by_text('Для роботи без інтернету необхідно підготувати автономний профіль.')).to_be_visible()
        page.get_by_label('Локальний ідентифікатор').fill('research-0')
        page.get_by_label('Локальний код доступу').fill('research-local-0')
        page.get_by_role('button',name='Завантажити навчальні матеріали').click()
        expect(page.get_by_text('Матеріали перевірено й збережено.')).to_be_visible()
        page.get_by_role('link',name='До онлайн-застосунку').click()
        expect(page.get_by_role('heading',name='Як тренуємося сьогодні?')).to_be_visible()
        state['offline']=True
        page.evaluate("location.hash='#pilot'; window.dispatchEvent(new Event('pdr-api-unreachable'))")
        expect(page.get_by_role('heading',name='Дослідження навчання')).to_be_visible()
        expect(page.get_by_role('button',name='Початковий тест · 1')).to_be_visible()
        assert page.url.endswith('/#offline/pilot')
        state['offline']=False
        page.goto(os.environ.get('PDR_OFFLINE_E2E_URL','http://127.0.0.1:5173')+'/#offline')
        for index in range(4):
            state['index']=index
            page.evaluate("""async i=>{
                const {prepare}=await import('/src/offline/service.ts');
                await prepare('research-'+i,'research-local-'+i,()=>{},new AbortController().signal);
            }""",index)
        assert page.evaluate("""async ()=>{
            const {countProfiles}=await import('/src/offline/storage.ts');
            const transaction=IDBDatabase.prototype.transaction;
            let recovered=false;
            IDBDatabase.prototype.transaction=function(...args){
                if(!recovered&&args[0]==='vaults'){
                    recovered=true;
                    this.close();
                    throw new DOMException('The database connection is closing.','InvalidStateError');
                }
                return transaction.apply(this,args);
            };
            try{return await countProfiles()===4&&recovered;}
            finally{IDBDatabase.prototype.transaction=transaction;}
        }""")
        state['index']=0
        page.evaluate("sessionStorage.setItem('device-storage','enabled')")
        page.reload()
        assert page.evaluate("""async ()=>{
          const {countProfiles}=await import('/src/offline/storage.ts');
          const {prepare}=await import('/src/offline/service.ts');
          if(await countProfiles()!==4)return false;
          await prepare('research-0','research-local-0',()=>{},new AbortController().signal);
          return [...Object.keys(localStorage)].some(k=>k.startsWith('fixture-native-content:media/'))
            && !Object.keys(localStorage).filter(k=>k.startsWith('fixture-native-profile:'))
                  .some(key=>localStorage.getItem(key).includes('pilot-18-v1'));
        }""")
        page.evaluate("""()=>new Promise((resolve,reject)=>{
          const open=indexedDB.open('degree-pdr-android-offline',2);
          open.onsuccess=()=>{
            const db=open.result;
            const tx=db.transaction(['vaults','outbox','packs','media'],'readwrite');
            for(const name of ['vaults','outbox','packs','media'])tx.objectStore(name).clear();
            tx.oncomplete=()=>{db.close();resolve();};
            tx.onabort=()=>reject(tx.error);
          };
        })""")
        state['offline']=True
        page.reload()
        expect(page.get_by_role('heading',name='Автономний режим та синхронізація')).to_be_visible()
        capture(page,'android-offline-access')

        def tab(name):
            page.get_by_role('navigation',name='Головна навігація').get_by_role('button',name=name,exact=True).click()

        def login(index):
            page.get_by_label('Локальний ідентифікатор').fill(f'research-{index}')
            page.get_by_label('Локальний код доступу').fill(f'research-local-{index}')
            page.get_by_role('button',name='Увійти автономно').click()

        for index in range(4):
            login(index)
            expect(page.get_by_role('heading',name='Як тренуємося сьогодні?')).to_be_visible()
            if not index:
                capture(page,'android-offline-tests')
                page.get_by_role('button',name='Повторення',exact=True).click()
                capture(page,'android-offline-personal-review')
                page.get_by_role('button',name='Назад',exact=True).click()
                tab('Теорія')
                expect(page.get_by_role('heading',name='Теорія',exact=True)).to_be_visible()
                capture(page,'android-offline-theory')
                page.get_by_role('button',name='Читати ПДР',exact=False).click()
                page.get_by_role('button',name='1. Загальні положення').click()
                expect(page.get_by_text('Загальні правила дорожнього руху.')).to_be_visible()
                tab('Кабінет')
                expect(page.get_by_role('heading',name='Мій прогрес')).to_be_visible()
                capture(page,'android-offline-cabinet-progress')
                page.get_by_role('button',name='Налаштування',exact=True).click()
                expect(page.get_by_role('heading',name='Налаштування',exact=True)).to_be_visible()
                page.get_by_label('Тема оформлення').select_option('dark')
                expect(page.locator('html')).to_have_attribute('data-theme','dark')
                capture(page,'android-offline-settings-dark')
                page.get_by_label('Тема оформлення').select_option('light')
                tab('Тести')
                page.get_by_role('button',name='За темами').click()
                page.get_by_role('button',name='Загальні положення',exact=False).click()
                page.get_by_role('button',name='Почати тест',exact=False).click()
                expect(page.get_by_role('heading',name='Питання 1')).to_be_visible()
                capture(page,'android-offline-question')
                page.get_by_role('button',name='1 Варіант А').click()
                expect(page.get_by_text('Правильно! Так тримати.')).to_be_visible()
                page.get_by_role('button',name='Назад',exact=True).click()
                page.get_by_role('button',name='Продовжити пізніше').click()
                tab('Іспит')
                capture(page,'android-offline-exam')
                page.get_by_role('button',name='Почати іспит').click()
                expect(page.get_by_text('Правильна відповідь',exact=True)).to_have_count(0)
                for n in range(3):
                    expect(page.get_by_role('heading',name=f'Питання {n+1}')).to_be_visible()
                    page.get_by_role('button',name='2 Варіант Б').press('Enter')
                    if n<2:
                        expect(page.get_by_role('button',name='2 Варіант Б')).to_be_disabled()
                        page.wait_for_timeout(280)
                        page.get_by_role('button',name='Далі').click()
                expect(page.get_by_text('Третя помилка',exact=False)).to_be_visible()
                tab('Тести')
            page.get_by_role('link',name='Автономне дослідження').click()
            if index:
                mandatory=page.get_by_role('checkbox',name='Підтверджую добровільну участь',exact=False)
                optional=page.get_by_role('checkbox',name='Окремо дозволяю',exact=False)
                save=page.get_by_role('button',name='Зберегти анкету')
                expect(mandatory).not_to_be_checked()
                expect(optional).not_to_be_checked()
                expect(save).to_be_disabled()
                if index==1:capture(page,'android-offline-survey')
                page.get_by_role('button',name='Умови дослідження').click()
                expect(page.get_by_text(policy['document'])).to_be_visible()
                page.get_by_role('button',name='Закрити').click()
                if index==2:
                    expect(optional).to_be_disabled()
                else:
                    page.get_by_role('button',name='Які дані збираються?').click()
                    expect(page.get_by_text(behavior_policy['document'])).to_be_visible()
                    page.get_by_role('button',name='Закрити').click()
                for name,options,chosen in [
                    ('Вікова група',['16–17','18–24','25–39','40–49','50+'],1),
                    ('Досвід вивчення ПДР',['Раніше не вивчав(ла) ПДР','Вивчаю ПДР самостійно','Навчаюся в автошколі',
                        'Склав(ла) теоретичний іспит, але ще не склав(ла) практичний','Склав(ла) теоретичний і практичний іспити'],3),
                    ('Досвід керування транспортним засобом',['Ніколи не керував(ла)',
                        'Маю досвід керування, але ще не отримав(ла) посвідчення водія','Менше 2 років водійського стажу',
                        'Від 2 до 5 років водійського стажу','Понад 5 до 10 років водійського стажу','Понад 10 років водійського стажу'],1),
                    ('Попереднє знайомство з реальними дорожніми ситуаціями',['Майже ніколи','Час від часу','Регулярно','Майже щодня'],1),
                ]:
                    page.get_by_role('button',name=name+' Оберіть варіант',exact=True).click()
                    dialog=page.get_by_role('dialog',name=name)
                    expect(dialog.locator('.pilot-survey-options button')).to_have_text(options)
                    assert dialog.evaluate('node => node.scrollWidth <= node.clientWidth')
                    dialog.get_by_role('button',name=options[chosen],exact=True).click()
                    expect(page.get_by_role('button',name=name+' '+options[chosen],exact=True)).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth === innerWidth')
                if index==1:
                    optional.check()
                    expect(save).to_be_disabled()
                mandatory.check()
                save.click()
            for n in range(1,4):
                page.get_by_role('button',name=f'Початковий тест · {n}').click()
                expect(page.get_by_role('heading',name=f'Питання {n}')).to_be_visible()
                if index==0 and n==1:capture(page,'android-offline-research-question')
                page.get_by_role('button',name='1 Варіант А').click()
                expect(page.get_by_text('Правильна відповідь',exact=True)).to_have_count(0)
                expect(page.get_by_role('button',name='Завершити')).to_be_enabled()
                if index==3 and n==1:
                    page.reload()
                    page.evaluate("sessionStorage.setItem('fixture-boot','2')")
                    login(index)
                    expect(page.get_by_role('heading',name='Дослідження навчання')).to_be_visible()
                    page.get_by_role('button',name=f'Початковий тест · {n}').click()
                page.get_by_role('button',name='Завершити').click()
                expect(page.get_by_text('Збережено на телефоні',exact=False)).to_be_visible()
            if not index:
                page.get_by_role('button',name='Відкликати згоду на додатковий збір').click()
                expect(page.get_by_role('button',name='Відкликати згоду на додатковий збір')).to_have_count(0)
            page.get_by_role('button',name='До автономного режиму').click()
            tab('Кабінет')
            page.get_by_role('button',name='Вийти з автономного профілю').click()
            expect(page.get_by_role('button',name='Увійти автономно')).to_be_visible()
        state.update(offline=False,admin=True)
        page.reload()
        page.get_by_role('button',name='Синхронізувати всі дані').click()
        expect(page.get_by_text('Синхронізацію телефона завершено.')).to_be_visible(timeout=20000)
        page.get_by_role('button',name='Синхронізувати всі дані').click()
        expect(page.get_by_text('Дослідницькі операції · 0',exact=False)).to_be_visible()
        assert len(records)==17
        assert len(practice_sync)==1
        assert len(next(iter(practice_sync.values()))['answers'])==1
        assert {r['lease'] for r in records.values()}=={'fixture-'+owner for owner in people}
        assert len([r for r in records.values() if r.get('assessment')])==12
        assert all(not r['assessment']['events'] for r in records.values() if r.get('assessment'))
        surveys=[r['survey'] for r in records.values() if r.get('survey')]
        assert all(s['questionnaire']=={'version':'pilot-survey-v2','age':'18-24','study':'theory_exam_passed',
                   'driving':'practice_without_license','familiarity':'occasionally'} for s in surveys)
        assert sum(s['behavior']['granted'] for s in surveys)==1
        web=browser.new_page(viewport={'width':390,'height':844})
        web_state={'policy':None,'submission':None}

        def web_api(route):
            path=route.request.url.split('/api/',1)[1]
            saved=web_state['submission'] is not None
            if path=='session':
                route.fulfill(json={'csrf_token':'fixture','account':{'id':people[0],'authenticated':True,'pilot_alias':'test1',
                    'login':'fixture@example.test','school_access':False,'admin':False}})
            elif path=='account/pilot':
                route.fulfill(json={'alias':'test1','policy':web_state['policy'],'questionnaire_saved':saved,'accepted':saved,
                    'behavior_policy':behavior_policy if web_state['policy'] else None,'behavior_granted':False,
                    'behavior_recorded':False,'topics':[]})
            elif path=='account/pilot/survey' and route.request.method=='PUT':
                web_state['submission']=route.request.post_data_json
                route.fulfill(json={})
            else:
                route.fulfill(status=404,json={'detail':'synthetic fixture'})

        web.route('**/api/**',web_api)
        web.goto(os.environ.get('PDR_OFFLINE_E2E_URL','http://127.0.0.1:5173')+'/#pilot')
        expect(web.get_by_text('Умови участі ще не затверджені.',exact=False)).to_be_visible()
        expect(web.get_by_role('checkbox').first).to_be_disabled()
        expect(web.get_by_role('checkbox').last).to_be_disabled()
        web_state['policy']=policy
        web.reload()
        web.get_by_role('button',name='Умови дослідження').click()
        expect(web.get_by_text(policy['document'])).to_be_visible()
        web.get_by_role('button',name='Закрити').click()
        web.get_by_role('button',name='Які дані збираються?').click()
        expect(web.get_by_text(behavior_policy['document'])).to_be_visible()
        web.get_by_role('button',name='Закрити').click()
        expect(web.get_by_role('checkbox').first).not_to_be_checked()
        expect(web.get_by_role('checkbox').last).not_to_be_checked()
        for label,choice in [
            ('Вікова група','18–24'),('Досвід вивчення ПДР','Склав(ла) теоретичний іспит, але ще не склав(ла) практичний'),
            ('Досвід керування транспортним засобом','Маю досвід керування, але ще не отримав(ла) посвідчення водія'),
            ('Попереднє знайомство з реальними дорожніми ситуаціями','Час від часу'),
        ]:
            web.get_by_role('button',name=label+' Оберіть варіант',exact=True).click()
            web.get_by_role('dialog',name=label).get_by_role('button',name=choice,exact=True).click()
        web.get_by_role('checkbox').first.check()
        expect(web.get_by_role('checkbox').last).not_to_be_checked()
        web.get_by_role('button',name='Зберегти анкету').click()
        expect(web.get_by_role('heading',name='Ваші навчальні завдання')).to_be_visible()
        assert web_state['submission']['questionnaire']==surveys[0]['questionnaire']
        assert web_state['submission']['behavior']['granted'] is False
        browser.close()
    print('Chrome 390px: web and offline v2 survey, 4 migrated profiles, 12 assessments, rebooted draft, opt-out and revocation, exam and organizer upload.')


if __name__=='__main__':
    main()
