"""Offline QA in a fresh system Chrome context; never opens the application/API."""
import hashlib,json,re,sys
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
UI=ROOT/'database/review-ui'
OUT=ROOT/'database/generated/review-editorial/20261116/browser-final'
OUT.mkdir(parents=True,exist_ok=True)
data=json.loads((UI/'data.json').read_text(encoding='utf8'))
report={'url':(UI/'index.html').as_uri(),'browser':'system Google Chrome','profile':'fresh isolated context',
        'application_requests':[],'console_errors':[],'cards':[],'viewports':[],'images':[]}
paths={}
for q in data['questions']:
    for img in q['images']:paths[img['path']]=img
for name,img in paths.items():
    path=UI/name
    with Image.open(path) as im:im.verify()
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest==img['sha256'],name
    report['images'].append({'path':name,'sha256':digest})

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True,
        downloads_path=str(OUT/'downloads'))
    context=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True)
    def block(route):
        report['application_requests'].append(route.request.url);route.abort()
    context.route(re.compile(r'^https?://'),block)
    page=context.new_page()
    page.on('pageerror',lambda e:report['console_errors'].append(str(e)))
    page.on('dialog',lambda d:d.accept() if d.type=='beforeunload' else d.dismiss())
    page.goto(report['url'])
    page.wait_for_function('!!window.PDRReview')
    assert page.evaluate('window.PDRReview.dataset.questions.length')==468
    assert page.evaluate('Object.values(window.PDRReview.getState().decisions).every(d=>d.status==="unreviewed")')
    flow_only='--flows-only' in sys.argv
    if flow_only:
        report['cards']=json.loads((OUT/'cards.json').read_text(encoding='utf8'))
        assert [(r['key'],r['characters']) for r in report['cards']]==[(q['source_key'],len(q['proposal']['text'])) for q in data['questions']]
    for i,q in enumerate([] if flow_only else data['questions']):
        page.select_option('#questionSelect',str(q['id']))
        assert page.locator('#questionText').inner_text()==q['body'],q['source_key']
        actual=page.locator('#proposalText').text_content()
        assert actual==q['proposal']['text'],q['source_key']
        assert page.locator('#options li').count()==len(q['options']),q['source_key']
        assert page.locator('#approve').is_disabled()==q['approval_blocked'],q['source_key']
        if not actual:assert page.locator('#unresolvedCase').is_visible()
        for image in page.locator('#images img').all():
            assert image.evaluate('(im)=>{im.loading="eager";return im.decode().then(()=>im.naturalWidth>0)}')
        report['cards'].append({'key':q['source_key'],'characters':len(actual),'paragraphs':len(actual.split('\n\n')) if actual else 0,
            'status':q['editorial_status'],'approval_blocked':q['approval_blocked']})
        if i in (0,6,233,234,400,467):page.screenshot(path=str(OUT/f'card-{i+1:03}.png'),full_page=True)
        if i%100==99:print('cards',i+1,flush=True)
    (OUT/'cards.json').write_text(json.dumps(report['cards'],ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('All cards checked; testing decisions',flush=True)
    # Decisions, manual edits, reload and real JSON/CSV download in this synthetic profile only.
    ready=next(q for q in data['questions'] if q['editorial_status']=='ready' and q['images'])
    page.select_option('#questionSelect',str(ready['id']))
    manual=ready['proposal']['text']+'\n\nРедакторська примітка ізольованого тесту.'
    page.fill('#finalText',manual)
    page.fill('#notes','Тестові дані, не дані користувача.')
    page.click('#approve');page.reload()
    d=page.evaluate('(id)=>window.PDRReview.getState().decisions[id]',ready['id'])
    assert d['status']=='approved' and d['final_explanation']==manual
    page.click('#rework');page.reload()
    assert page.evaluate('(id)=>window.PDRReview.getState().decisions[id].status',ready['id'])=='rework'
    for button,extension in [('exportJSON','json'),('exportCSV','csv')]:
        with page.expect_download() as info:page.click('#'+button)
        target=OUT/('synthetic-decisions.'+extension);info.value.save_as(target)
        assert target.stat().st_size>1000
    envelope=json.loads((OUT/'synthetic-decisions.json').read_text(encoding='utf8'))
    assert len(envelope['payload']['decisions'])==468
    assert next(d for d in envelope['payload']['decisions'] if d['question_id']==ready['id'])['final_explanation']==manual
    # Current envelope imports through the real file control without touching user storage.
    page.set_input_files('#importFile',str(OUT/'synthetic-decisions.json'))
    page.locator('#importDialog').wait_for(state='visible');page.click('#mergeImport')
    assert page.evaluate('(id)=>window.PDRReview.getState().decisions[id].final_explanation',ready['id'])==manual
    # Images, zoom, panning, fullscreen and responsive layout.
    page.select_option('#questionSelect',str(ready['id']))
    for width in (320,390,768,1440):
        page.set_viewport_size({'width':width,'height':900})
        assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'),width
        page.locator('.image-button').first.click()
        page.locator('#largeImage').evaluate('(im)=>im.decode()')
        page.locator('#zoom').evaluate('(el)=>{el.value="400";el.dispatchEvent(new Event("input",{bubbles:true}))}')
        assert page.locator('#zoomLabel').inner_text()=='400%'
        view=page.locator('#imageViewport');box=view.bounding_box()
        view.evaluate('(el)=>{el.scrollLeft=0;el.scrollTop=0}')
        page.mouse.move(box['x']+box['width']*.7,box['y']+box['height']*.7)
        before=view.evaluate('(el)=>[el.scrollLeft,el.scrollTop]')
        page.mouse.down();page.mouse.move(box['x']+box['width']*.3,box['y']+box['height']*.3,steps=5);page.mouse.up()
        after=view.evaluate('(el)=>[el.scrollLeft,el.scrollTop]')
        assert before!=after,(width,before,after)
        page.click('#fullscreen');page.wait_for_function('!!document.fullscreenElement')
        page.screenshot(path=str(OUT/f'zoom-{width}.png'))
        page.click('#closeImage')
        report['viewports'].append({'width':width,'overflow':False,'zoom':400,'panning':True,'fullscreen':True})
    report['decisions']={'approved_reload':True,'rejected_reload':True,'manual_edit_preserved':True,'json_csv_export':True,'json_import':True}
    legacy=json.loads((ROOT/'database/generated/expert-review/20261114/interactive-review/questions.json').read_text(encoding='utf8'))
    legacy_envelope=page.evaluate('''(old)=>{const M=window.ReviewModel,s=M.blankState(old),q=old.questions[0];
        Object.assign(s.decisions[q.id],{status:'approved',final_explanation:'Ручний погоджений текст зі старого пакета.',notes:'Зберегти старе рішення',updated_at:'2026-11-16T00:00:00.000Z'});
        return M.exportEnvelope(old,s)}''',legacy)
    legacy_context=browser.new_context()
    legacy_key='degree-pdr-offline-review:'+legacy['dataset_id']
    legacy_json=json.dumps(legacy_envelope,ensure_ascii=False,separators=(',',':'))
    legacy_context.add_init_script('if(location.protocol==="file:"&&!localStorage.getItem('+json.dumps(legacy_key)+'))localStorage.setItem('+json.dumps(legacy_key)+','+json.dumps(legacy_json)+');')
    legacy_page=legacy_context.new_page();legacy_page.goto(report['url'])
    legacy_page.wait_for_function('!!window.PDRReview')
    assert legacy_page.evaluate('(id)=>window.PDRReview.getState().decisions[id].final_explanation',legacy['questions'][0]['id'])=='Ручний погоджений текст зі старого пакета.'
    assert legacy_page.evaluate('(key)=>localStorage.getItem(key)',legacy_key)==legacy_json
    report['decisions']['legacy_storage_restore_without_overwriting_original']=True
    legacy_context.close()
    report['chrome_version']=browser.version
    assert not report['application_requests']
    assert not report['console_errors']
    context.close();browser.close()
report['passed']=True
(OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print(json.dumps({'passed':True,'cards':len(report['cards']),'images':len(report['images']),'viewports':len(report['viewports'])}))
