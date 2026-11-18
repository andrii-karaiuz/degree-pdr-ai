"""Exercise the production UI with actual reviewed payloads and in-memory API transport.

Fresh browser profile, isolated static server, no live backend or personal writes.
YouTube transport is stubbed here; real playback is a separate isolated check.
"""
import functools
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import threading
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

from video_lectures_2_3 import ROOT,BATCH
from local_postgres import ProjectPostgres
from transcribe_video_pilot import atomic_json


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self,*args):
        pass


def check(*, output_folder=None):
    fixtures=json.loads((BATCH/'validation/api-fixtures.json').read_text(encoding='utf8'))
    batch_video_ids={int(v) for v in fixtures['videos']}
    screenshot_questions={fixtures['questions'][0]['question']['id']}
    image_question=next((c['question']['id'] for c in fixtures['questions'] if c.get('image_files')),None)
    if image_question:screenshot_questions.add(image_question)
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(QuietHandler,directory=str(ROOT/'frontend/dist')))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    origin=f'http://127.0.0.1:{server.server_port}'
    output=Path(output_folder) if output_folder is not None else BATCH/'validation/browser'
    output.mkdir(parents=True,exist_ok=True)
    errors,unexpected,live_api=[],[],[]
    state={'case':fixtures['questions'][0],'run':None,'exam':False,'calls':[]}
    # Resolve approved image files read-only; no use of profile-owned media endpoints.
    media={}
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        for row in c.execute('SELECT id,local_path FROM regulation_illustration WHERE status=\'approved\''):
            media[f'/api/theory/illustrations/{row["id"]}']=ROOT/row['local_path']
        for row in c.execute('''SELECT m.id,i.local_path FROM explanation_illustration m
            JOIN regulation_illustration i ON i.id=m.illustration_id WHERE m.review_status='verified' '''):
            media['selection:'+str(row['id'])]=ROOT/row['local_path']
    def fulfill(route,data,status=200):
        route.fulfill(status=status,content_type='application/json',body=json.dumps(data,ensure_ascii=False))
    def transport(route):
        request=route.request;url=urlparse(request.url);p=url.path
        if url.port in (5173,8000):
            live_api.append(request.url);route.abort();return
        if url.hostname not in ('127.0.0.1','localhost'):
            if '/embed/' in p:
                route.fulfill(content_type='text/html',body='<p>Isolated iframe transport fixture; actual playback checked separately.</p>')
            else:
                route.abort()
            return
        if not p.startswith('/api/'):
            route.continue_();return
        state['calls'].append((request.method,p))
        q=state['case']['question']
        if p=='/api/session':fulfill(route,{'csrf_token':'ISOLATED-MEMORY-ONLY'});return
        if p=='/api/me/preferences':
            fulfill(route,{'categories':['B'],'question_count':'10','auto_advance':False,'sound_enabled':False,'color_scheme':'light','text_size':'standard','revision':1,'initialized':True});return
        if p=='/api/me/topics':
            fulfill(route,[{'id':q['topic_id'],'code':'відео','title':'Ізольована перевірка відео','question_count':1,'filter_counts':{'all':1,'new':1,'mistakes':0,'correct':0,'saved':0}}]);return
        if p=='/api/runs' and request.method=='POST':
            state['run']={'id':fixtures['run_id'],'run_type':'standard','mode':'practice','category_codes':['B'],'selection_filter':'all',
                          'started_at':'2026-11-14T12:00:00Z','finished_at':None,'questions':[q],'answers':[]}
            fulfill(route,state['run']);return
        if p=='/api/answers':
            body=request.post_data_json
            answer={**body,'is_correct':body['selected_ordinal']==state['case']['correct_ordinal'],
                    'correct_ordinal':state['case']['correct_ordinal'],'correct_answer':next(o for o in q['options'] if o['ordinal']==state['case']['correct_ordinal']),
                    'history_saved':True}
            state['run']['answers'].append(answer);fulfill(route,answer);return
        if p.endswith('/explanation'):
            if state['exam']:fulfill(route,{'detail':'Пояснення недоступне під час іспиту'},403)
            else:fulfill(route,state['case']['explanation'])
            return
        if p=='/api/theory':fulfill(route,fixtures['catalogue']);return
        if p=='/api/theory/state':fulfill(route,{'bookmarks':[],'progress':None,'font_size':18});return
        if p=='/api/theory/videos':fulfill(route,fixtures['lectures']);return
        if p.startswith('/api/theory/videos/'):
            identity=p.rsplit('/',1)[1];fulfill(route,fixtures['videos'][identity]);return
        if p.startswith('/api/theory/sections/'):
            number=p.rsplit('/',1)[1];fulfill(route,fixtures['sections'][number]);return
        if p=='/api/theory/progress':fulfill(route,{'saved':True});return
        image=media.get(p)
        if '/explanation/illustrations/' in p:
            image=media.get('selection:'+p.rsplit('/',1)[1])
        for item in state['case'].get('image_files',[]):
            if p==f'/api/images/{item["id"]}':image=ROOT/item['local_path']
        if image and image.is_file():
            route.fulfill(content_type=mimetypes.guess_type(image.name)[0] or 'application/octet-stream',body=image.read_bytes());return
        unexpected.append((request.method,p));fulfill(route,{'detail':'Unexpected isolated fixture'},404)
    report={'questions':[],'widths':[320,390,768,1440],'api_transport':'actual DB payloads captured under synthetic rollback profile; all browser API requests intercepted in memory',
            'real_youtube_playback_in_this_check':False}
    try:
        with sync_playwright() as w:
            browser=w.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
            context=browser.new_context(viewport={'width':1440,'height':1000},service_workers='block')
            context.route('**/*',transport)
            context.add_init_script("if(!location.hash)localStorage.clear();sessionStorage.setItem('pdr:splash:seen','1')")
            page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
            for case in fixtures['questions']:
                state.update(case=case,run=None,exam=False,calls=[])
                q=case['question'];page.goto(origin)
                page.get_by_role('button',name='За темами',exact=True).click()
                page.get_by_role('button',name=re.compile('Ізольована перевірка відео')).click()
                page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click()
                page.get_by_role('heading',name=q['body'],exact=True).wait_for()
                assert page.get_by_role('button',name='Пояснення',exact=True).is_disabled()
                assert not any(p.endswith('/explanation') for _,p in state['calls'])
                correct=next(i for i,o in enumerate(q['options']) if o['ordinal']==case['correct_ordinal'])
                page.locator('.answer-option').nth(correct).click()
                assert page.locator('.question-images img').evaluate_all('(items)=>items.every(i=>i.complete&&i.naturalWidth>0)')
                page.get_by_role('button',name='Пояснення',exact=True).click()
                page.locator('.question-explanation').wait_for()
                expected=[v for v in case['explanation']['videos'] if v['video_id'] in batch_video_ids]
                assert expected
                for clip in expected:
                    href=f'#theory/video/{clip["video_id"]}/{clip["start_seconds"]}/{clip["end_seconds"]}'
                    link=page.locator(f'a[href="{href}"]')
                    assert link.count()==1 and link.get_attribute('target')=='_blank'
                    with page.expect_popup() as popup:
                        link.click()
                    video_page=popup.value
                    frame=video_page.locator('iframe');frame.wait_for()
                    src=frame.get_attribute('src')
                    assert f'/embed/{clip["youtube_id"]}?' in src
                    assert f'start={clip["start_seconds"]}' in src and f'end={clip["end_seconds"]}' in src
                    assert 'autoplay=' not in src
                    assert video_page.get_by_role('navigation',name='Розділи лекції').is_visible()
                    for width in report['widths']:
                        video_page.set_viewport_size({'width':width,'height':900})
                        assert video_page.evaluate('document.documentElement.scrollWidth<=innerWidth'),('player',q['source_key'],width)
                        assert 0<frame.bounding_box()['width']<=width
                        if q['id'] in screenshot_questions:
                            video_page.screenshot(path=str(output/f'player-{clip["video_id"]}-{width}.png'),full_page=True)
                    video_page.close()
                    assert page.get_by_role('heading',name=q['body'],exact=True).is_visible()
                for width in [320,390,768,1440]:
                    page.set_viewport_size({'width':width,'height':900})
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),(q['source_key'],width)
                    if q['id']==image_question:
                        page.screenshot(path=str(output/f'image-question-{image_question}-{width}.png'),full_page=True)
                report['questions'].append({'question_id':q['id'],'source_key':q['source_key'],'clip_ids':[x['id'] for x in expected]})
                print('BROWSER '+q['source_key'],flush=True)
            for width in [320,390,768,1440]:
                page.set_viewport_size({'width':width,'height':900})
                page.screenshot(path=str(output/f'explanation-{width}.png'),full_page=True)
            # Render every published exact block, rather than a chapter sample.
            report['theory_blocks']=[]
            for number,payload in fixtures['sections'].items():
                for item in payload['section']['blocks']:
                    clips=[v for v in item.get('video_explanations',[]) if v['video_id'] in batch_video_ids]
                    if not clips:continue
                    page.goto(origin+f'#theory/section/{number}/{item["locator"]}')
                    block=page.locator(f'[data-block-id="{item["id"]}"]');block.wait_for()
                    for clip in clips:
                        assert block.locator(f'a[href="#theory/video/{clip["video_id"]}/{clip["start_seconds"]}/{clip["end_seconds"]}"]').count()==1
                    report['theory_blocks'].append(item['id'])
            block.scroll_into_view_if_needed();page.screenshot(path=str(output/'theory-exact-block.png'))
            # Blocked-response UI never renders rule text or video hints.
            state.update(case=fixtures['questions'][0],run=None,exam=False,calls=[])
            page.goto(origin);page.get_by_role('button',name='За темами',exact=True).click()
            page.get_by_role('button',name=re.compile('Ізольована перевірка відео')).click()
            page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click()
            page.locator('.answer-option').first.click();state['exam']=True
            page.get_by_role('button',name='Пояснення',exact=True).click()
            page.locator('.question-explanation [role="alert"]').wait_for()
            assert page.locator('.question-explanation a[href^="#theory/video/"]').count()==0
            assert not errors,errors
            assert not live_api,live_api
            assert not unexpected,unexpected
            report.update(page_errors=errors,unexpected_api=unexpected,live_backend_requests=live_api,
                exact_start_end=True,autoplay=False,quiz_retained_after_new_tab=True,
                compact_exact_theory_link=True,blocked_explanation_response_hides_hints=True,
                player_mobile_widths=report['widths'],question_original_images_loaded=True,
                browser_version=browser.version)
            browser.close()
    finally:
        server.shutdown();server.server_close()
    atomic_json(output/'report.json',report)
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    check()
