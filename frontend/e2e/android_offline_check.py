"""Desktop Chrome exercising the Android IndexedDB client with a simulated native bridge."""
import base64
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def main():
    png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO7+qXcAAAAASUVORK5CYII=')
    media={f'account/offline/media/{i}':body for i,body in [(11,png),(12,b'test-image-b'),(13,png)]}
    fingerprints={url:hashlib.sha256(body).hexdigest() for url,body in media.items()}
    sizes={fingerprints[url]:len(body) for url,body in media.items()}
    requested={url:0 for url in media}
    rule={'id':8,'locator':'fixture-rule','number':'1.1','body':'Нормативний контекст для технічного тесту','kind':'clause',
          'group_code':None,'source_anchor':None,'cells':None}
    content={'questions':[{'id':1,'topic_id':1,'source_key':'1:1','body':'Тестове запитання',
                         'options':[{'ordinal':1,'body':'Вибір'},{'ordinal':2,'body':'Помилковий варіант'}],
                         'images':[{'id':13,'ordinal':1,'url':'/api/account/offline/media/13'}],
                         'correct_ordinal':1,'categories':['B']}],
             'topics':[{'id':1,'code':'1','title':'Тема','question_count':1}],
             'sections':[{'id':1,'number':1,'title':'Тестовий розділ ПДР','groups':[],'blocks':[rule],'videos':[],
                          'presentation':{'parents':{},'labels':{'8':{'title':'Тестове правило','number':'1.1',
                                                                    'is_sign':False,'is_marking':False}},'shared':{}}}],
             'links':[{'question_id':1,'block_id':8,'section':1}], 'collections':{'main':[],'author':[]},
             'assets':{'/api/'+url:digest for url,digest in fingerprints.items()}}
    pack=hashlib.sha256(json.dumps(content,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    owners=[str(uuid4()) for _ in range(18)]
    state={'owner':0,'offline':False,'organizer':False,'interrupt':False,'interrupt_download':True}
    receipts={}

    def route_api(route):
        path=route.request.url.split('/api/',1)[1]
        if state['offline']:
            route.abort('internetdisconnected');return
        owner=owners[state['owner']]
        if path=='health':
            route.fulfill(json={'status':'ok','database':'ok'})
        elif path=='session':
            route.fulfill(json={'csrf_token':'fixture','account':{'id':owner,'authenticated':True,'login':'fixture@example.test',
                          'school_access':False,'admin':state['organizer'],'recent_confirmation':True,'device_limit':3}})
        elif path=='account/offline/prepare':
            # Fixed dates are used only in the synthetic fixture. The work below
            # exercises app startup, persisted permits and outboxes across reload.
            route.fulfill(json={'permit':{'schema':1,'owner':owner,'device':'fixture','version':'fixture-v1',
                'issued':'2026-11-28T10:00:00Z','expires':'2031-12-05T10:00:00Z'},
                'lease':'fixture-'+owner,'package':pack,'content':content,'asset_sizes':sizes,'progress':[],'bookmarks':[],
                'preferences':{'categories':['B'],'question_count':'20','auto_advance':False,'sound_enabled':False,
                               'color_scheme':'light','text_size':'standard','revision':0,'initialized':True}})
        elif path in media:
            requested[path]+=1
            if state['interrupt_download'] and path.endswith('/12'):
                route.abort('internetdisconnected')
            else:
                route.fulfill(body=media[path],content_type='image/png')
        elif path=='account/offline/organizer/authorize':
            route.fulfill(status=200 if state['organizer'] else 403,json={'allowed':state['organizer']})
        elif path=='account/offline/organizer/run' and state['organizer'] or path=='account/offline/sync/run':
            body=route.request.post_data_json
            if path=='account/offline/sync/run' and body['lease']!='fixture-'+owner:
                route.fulfill(status=403,json={'detail':'fixture owner'});return
            receipts[body['id']]=body
            if state['interrupt']:
                state['interrupt']=False
                route.abort('internetdisconnected');return
            route.fulfill(json={'id':body['id'],'finished':bool(body['finished_at']),
                                'answers':[a['id'] for a in body['answers']],'received_at':'2026-11-28T10:02:00Z',
                                'server_run':body['id']})
        elif path=='account/offline/snapshot':
            route.fulfill(json={'owner':owner,'progress':[],'bookmarks':[{'question_id':1,'created_at':'2026-11-28T10:02:00Z'}],
                               'history':{'items':[],'has_more':False}})
        elif path=='account/offline/sync/bookmark':
            body=route.request.post_data_json
            assert body['lease']=='fixture-'+owner and body['question_id']==1
            route.fulfill(json={'stamp':'2026-11-28T10:02:00Z' if body['saved'] else None})
        else:route.fulfill(status=404,json={'detail':'synthetic fixture'})

    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context()
        context.route('**/api/**',route_api)
        context.add_init_script('''
        window.PdrOfflineNative={postMessage(message){
          const boot=Number(sessionStorage.getItem('fixture-boot')||1);
          const value=message==='clock'?`${boot}:${1000000+Math.floor(performance.now())}:6000000000`:
            message==='forget-session'?'ok':btoa(message.slice(4,36));
          queueMicrotask(()=>this.onmessage?.({data:value}));
        }};
        ''')
        page=context.new_page()
        page.goto('http://127.0.0.1:5173/#offline')
        assert page.evaluate('''async()=>{
          const {prepare}=await import('/src/offline/service.ts');
          try{
            await prepare('profile-0','fixture-local-0',()=>{},new AbortController().signal);
            return false;
          }catch{return true;}
        }''')
        state['interrupt_download']=False
        for index in range(18):
            state['owner']=index
            page.evaluate('''async i=>{
              const {prepare}=await import('/src/offline/service.ts');
              const {resetAnonymousSession}=await import('/src/api.ts');
              resetAnonymousSession();
              await prepare('profile-'+i,'fixture-local-'+i,()=>{},new AbortController().signal);
            }''',index)
        assert page.evaluate('''async()=> {
          const {countProfiles}=await import('/src/offline/storage.ts');
          return countProfiles();
        }''')==18
        # Identical URLs share the hash. Only the failed file is retransferred.
        assert requested=={'account/offline/media/11':0,'account/offline/media/12':2,'account/offline/media/13':1},requested
        state['offline']=True
        run_ids=[]
        for index in range(4):
            run_ids.append(page.evaluate('''async i=>{
              const {unlock,recordTime,saveVault}=await import('/src/offline/service.ts');
              const local=await unlock('profile-'+i,'fixture-local-'+i);
              if(local.data.runs.length)throw Error('Private history appeared in a different vault');
              const time=await recordTime(local.data);
              const id=crypto.randomUUID();
              const run={id,version:local.data.permit.version,lease:local.data.lease,expires:local.data.permit.expires,
                source:'random',pack:local.pack.id,categories:['B'],question_ids:[1],started_at:time,finished_at:time,
                answers:[{id:crypto.randomUUID(),question_id:1,ordinal:1,recorded_at:time}],confirmed:0,synced:false};
              await saveVault(local,{...local.data,runs:[run],maximum:Date.parse(time)});
              return id;
            }''',index))
        page.reload()
        page.evaluate("sessionStorage.setItem('fixture-boot','2')")
        for index in range(4):
            assert page.evaluate('''async i=>{
              const {unlock,recordTime}=await import('/src/offline/service.ts');
              const local=await unlock('profile-'+i,'fixture-local-'+i);
              await recordTime(local.data);
              return local.data.runs[0].id;
            }''',index)==run_ids[index]
        assert page.evaluate('''async()=>{
          const {unlock}=await import('/src/offline/service.ts');
          try{await unlock('profile-0','fixture-local-1');return false;}catch{return true;}
        }''')
        state.update(offline=False, organizer=True, interrupt=True)
        assert page.evaluate('''async()=>{
          const {synchronizeDevice}=await import('/src/offline/service.ts');
          try{await synchronizeDevice(()=>{},new AbortController().signal);return false;}catch{return true;}
        }''')
        assert len(receipts)==1
        assert page.evaluate('''async()=>{
          const {synchronizeDevice,organizerStatus}=await import('/src/offline/service.ts');
          await synchronizeDevice(()=>{},new AbortController().signal);
          await synchronizeDevice(()=>{},new AbortController().signal);
          return (await organizerStatus()).answers;
        }''')==0
        assert set(receipts)==set(run_ids)
        assert {receipt['lease'] for receipt in receipts.values()}=={'fixture-'+owner for owner in owners[:4]}
        assert page.evaluate('''async()=>{
          const {unlock}=await import('/src/offline/service.ts');
          return (await unlock('profile-0','fixture-local-0')).data.runs[0].synced;
        }''')
        state.update(owner=0,organizer=False)
        assert page.evaluate('''async()=>{
          const {unlock,synchronize}=await import('/src/offline/service.ts');
          const profile=await unlock('profile-0','fixture-local-0');
          await synchronize(profile,()=>{},new AbortController().signal);
          const reloaded=await unlock('profile-0','fixture-local-0');
          return reloaded.data.bookmarks[1]?.saved&&reloaded.data.snapshotRefreshed;
        }''')
        state['owner']=1
        assert page.evaluate('''async()=>{
          const {unlock,synchronize}=await import('/src/offline/service.ts');
          const profile=await unlock('profile-0','fixture-local-0');
          try{await synchronize(profile,()=>{},new AbortController().signal);return false;}
          catch{return true;}
        }''')
        state.update(owner=17,offline=True)
        page.goto('http://127.0.0.1:5173/#offline')
        page.get_by_label('Локальний ідентифікатор').fill('profile-17')
        page.get_by_label('Локальний код доступу').fill('fixture-local-17')
        page.get_by_role('button',name='Увійти автономно').click()
        page.get_by_role('button',name='Випадкові питання',exact=True).click()
        page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click()
        expect(page.get_by_role('heading',name='Тестове запитання')).to_be_visible()
        page.get_by_role('button',name='Збільшити ілюстрацію 1').click()
        expect(page.get_by_role('dialog')).to_be_visible()
        page.get_by_role('button',name='Закрити зображення').click()
        page.get_by_role('button',name='Зберегти запитання').click()
        page.get_by_role('button',name='Прибрати зі збережених').click()
        page.get_by_role('button',name='Зберегти запитання').click()
        page.get_by_role('button',name='Помилковий варіант').click()
        expect(page.get_by_text('Цього разу — помилка')).to_be_visible()
        page.get_by_role('button',name='Пояснення').click()
        expect(page.get_by_text(rule['body'])).to_be_visible()
        page.get_by_role('button',name='Завершити тест').click()
        page.get_by_role('button',name='Результати',exact=True).click()
        expect(page.get_by_role('heading',name='Тест завершено')).to_be_visible()
        page.get_by_role('button',name='Кабінет',exact=True).last.click()
        expect(page.get_by_role('heading',name='Мій прогрес')).to_be_visible()
        expect(page.get_by_text('Помилкових спроб').locator('..').locator('dd')).to_have_text('1')
        latest=page.evaluate('''async()=>{
          const {unlock}=await import('/src/offline/service.ts');
          const {data}=await unlock('profile-17','fixture-local-17');
          return data.runs[0]?.answers.length===1&&!!data.runs[0].finished_at&&data.bookmarks[1]?.saved?data.runs[0].id:false;
        }''')
        assert latest
        state['offline']=False
        assert page.evaluate('''async()=>{
          const {unlock,synchronize,containsPending}=await import('/src/offline/service.ts');
          const profile=await unlock('profile-17','fixture-local-17');
          await synchronize(profile,()=>{},new AbortController().signal);
          await synchronize(profile,()=>{},new AbortController().signal);
          return profile.data.runs[0].synced&&!containsPending(profile.data);
        }''')
        assert set(receipts)==set(run_ids)|{latest}
        browser.close()
    print('Chrome IndexedDB: download resume, deduplication, offline quiz, image, explanation, bookmark, statistics, 18 vaults and reconnect sync verified.')


if __name__=='__main__':
    main()
