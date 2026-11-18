"""Real published clips, read-only browser transport, rollback-only run fixtures.

No real profiles, test history, bookmarks or reading progress are persisted.
The browser uses current React components with actual reviewed API payloads.
YouTube playback itself is stubbed: iframe boundaries/no-autoplay are checked.
"""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import sys
import argparse
import time
from types import SimpleNamespace
from urllib.parse import urlparse,parse_qs
from uuid import uuid4

from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'database/scripts')]
from local_postgres import ProjectPostgres
from backend.app.explanations import ExplanationStore,text_sha,question_snapshot
from backend.app.theory import TheoryStore
from backend.app.theory_illustrations import TheoryImageStore

OUT=ROOT/'database/generated/video-transcripts/validation/browser'
BASE='http://127.0.0.1:5173'


def fixtures():
    result={};media={}
    with ProjectPostgres().connect() as c:
        c.execute('SET default_transaction_read_only=off')
        with c.transaction(force_rollback=True):
            profile,run=uuid4(),uuid4()
            c.execute("INSERT INTO anonymous_profile(id,token_sha256,expires_at) VALUES(%s,%s,now()+interval '1 day')",(profile,text_sha('SYNTHETIC BROWSER ROLLBACK '+str(profile))))
            ids=c.execute("SELECT DISTINCT question_id FROM question_video WHERE review_status='verified' ORDER BY question_id").fetchall()
            release=c.execute('SELECT release_id FROM practice_question WHERE id=%s',(ids[0]['question_id'],)).fetchone()['release_id']
            c.execute('''INSERT INTO learning_run(id,profile_id,request_id,request_sha256,release_id,
                mode,category_codes,selection_filter,analytics_origin)
                VALUES(%s,%s,%s,%s,%s,'practice',ARRAY['B'],'all','test')''',(run,profile,uuid4(),'0'*64,release))
            pool=SimpleNamespace(connection=lambda:nullcontext(c));store=ExplanationStore(SimpleNamespace(pool=pool));theory=TheoryStore(pool)
            for position,row in enumerate(ids,1):
                q=question_snapshot(c,row['question_id'])
                c.execute('INSERT INTO learning_run_question(run_id,position,question_id) VALUES(%s,%s,%s)',(run,position,q['id']))
                correct=next(o['ordinal'] for o in q['options'] if o['is_correct'])
                c.execute('''INSERT INTO learning_attempt(profile_id,attempt_id,run_id,question_id,
                    selected_ordinal,correct_ordinal) VALUES(%s,%s,%s,%s,%s,%s)''',(profile,uuid4(),run,q['id'],correct,correct))
                payload=store._read(c,profile,run,q['id'])
                assert payload['videos'],q['source_key']
                public={k:q[k] for k in ('id','source_key','body')}
                public.update(topic_id=1,options=[{'ordinal':o['ordinal'],'body':o['body']} for o in q['options']],images=[])
                for image in c.execute('''SELECT a.*,m.ordinal FROM question_media m JOIN media_asset a ON a.id=m.media_id WHERE m.question_id=%s ORDER BY m.ordinal''',(q['id'],)).fetchall():
                    url=f"/api/images/{image['id']}";public['images'].append({'id':image['id'],'ordinal':image['ordinal'],'url':url})
                    path=(ROOT/image['local_path']).resolve();media[url]=(path.read_bytes(), 'image/png')
                for image in payload.get('illustrations',[]):
                    record=c.execute('''SELECT i.* FROM explanation_illustration m JOIN regulation_illustration i ON i.id=m.illustration_id WHERE m.id=%s''',(image['id'],)).fetchone()
                    media[image['url']]=TheoryImageStore().read(record)
                answer={'question_id':q['id'],'selected_ordinal':correct,'correct_ordinal':correct,'is_correct':True,'history_saved':True}
                session={'topic':{'id':1,'code':q['source_key'].split(':')[0],'title':'Перевірка відеопояснень','question_count':1},
                    'questions':[public],'size':1,'startedAt':0,'index':0,'answers':{str(q['id']):answer},
                    'finished':False,'categories':['B'],'runId':str(run),'filter':'all','runType':'standard'}
                result[q['id']]={'question':public,'session':session,'explanation':payload}
            catalogue=theory.catalogue();videos=theory.videos();section=theory.section(1);video=theory.video(14,4036,4153)
            # Theory artwork is not the subject of this focused browser test.
            for block in section['section']['blocks']:block['illustrations']=[]
            # Restrict fixtures to current public fields, serialize dates.
            result=json.loads(json.dumps(result,default=str))
            data=json.loads(json.dumps({'catalogue':catalogue,'videos':videos,'section':section,'video':video},default=str))
        assert c.execute('SELECT id FROM anonymous_profile WHERE id=%s',(profile,)).fetchone() is None
    return result,data,media


def run(live_youtube=False):
    OUT.mkdir(parents=True,exist_ok=True)
    samples,data,media=fixtures();errors=[];checks=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':390,'height':844})
        state={'qid':46,'blocked':False}
        fixture_html='''<!doctype html><html lang="uk"><head><meta name="viewport" content="width=device-width,initial-scale=1"/></head><body><div id="root"></div>
        <script type="module">import RefreshRuntime from '/@react-refresh';RefreshRuntime.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>type=>type;window.__vite_plugin_react_preamble_installed__=true;</script>
        <script type="module" src="/e2e/video_pilot_preview.tsx"></script></body></html>'''
        context.route('**/video-pilot-preview*',lambda route:route.fulfill(content_type='text/html',body=fixture_html))
        context.add_init_script('window.videoPilotFixture='+json.dumps({'questionId':46,'session':samples['46']['session']},ensure_ascii=False))
        def api(route):
            path=urlparse(route.request.url).path
            if path in media:
                content,kind=media[path];route.fulfill(body=content,content_type=kind);return
            if path.endswith('/explanation'):
                qid=path.split('/questions/')[1].split('/')[0]
                route.fulfill(status=403 if state['blocked'] else 200,json={'detail':'Active exam'} if state['blocked'] else samples[qid]['explanation']);return
            if path=='/api/session':value={'csrf_token':'SYNTHETIC-LOCAL-TRANSPORT'}
            elif path=='/api/theory':value=data['catalogue']
            elif path=='/api/theory/videos':value=data['videos']
            elif path=='/api/theory/state':value={'bookmarks':[],'progress':None,'font_size':18}
            elif path=='/api/theory/sections/1':value=data['section']
            elif path=='/api/theory/videos/14':
                query=parse_qs(urlparse(route.request.url).query)
                value={**data['video'],'start_seconds':int(query.get('start',['0'])[0]),'end_seconds':int(query['end'][0]) if 'end' in query else None}
            elif path=='/api/theory/progress':value={'saved':True}
            else:raise AssertionError('Unexpected browser API request: '+path)
            route.fulfill(json=value)
        context.route('**/api/**',api)
        context.route('https://www.youtube-nocookie.com/**',lambda route:route.fulfill(body='<html><body>Playback transport stub</body></html>',content_type='text/html'))
        page=context.new_page();page.on('pageerror',lambda error:(errors.append(str(error)),print('BROWSER ERROR',str(error),flush=True)))
        for qid,sample in samples.items():
            page.goto(f'{BASE}/video-pilot-preview?mode=explanation&question={qid}',wait_until='networkidle')
            links=page.get_by_role('link',name='Відеопояснення ·',exact=False)
            expect(links).to_have_count(len(sample['explanation']['videos']))
            expected=sample['explanation']['videos'][0]
            expect(links.first).to_have_attribute('href',f"#theory/video/{expected['video_id']}/{expected['start_seconds']}/{expected['end_seconds']}")
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            checks.append({'question_id':int(qid),'source_key':sample['question']['source_key'],'clip_ids':[v['id'] for v in sample['explanation']['videos']]})
        page.goto(BASE+'/video-pilot-preview?mode=quiz',wait_until='networkidle')
        expect(page.get_by_text(samples['46']['question']['body'],exact=True)).to_be_visible()
        page.get_by_role('button',name='Пояснення',exact=True).click()
        clip=page.get_by_role('link',name='Відеопояснення ·',exact=False).first
        expect(clip).to_be_visible()
        with context.expect_page() as popup_info:clip.click()
        popup=popup_info.value;popup.wait_for_load_state('networkidle')
        expect(popup.locator('iframe')).to_have_attribute('src',__import__('re').compile(r'start=4036&end=4153&enablejsapi=1'))
        assert 'autoplay=1' not in popup.locator('iframe').get_attribute('src')
        expect(page.get_by_text(samples['46']['question']['body'],exact=True)).to_be_visible()
        popup.close()
        for width in [320,390,768,1440]:
            page.set_viewport_size({'width':width,'height':900})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
            page.screenshot(path=str(OUT/f'quiz-{width}.png'),full_page=True)
        page.goto(BASE+'/video-pilot-preview#theory/section/1/n1292',wait_until='networkidle')
        rule=page.locator('[data-block-id="1604"]')
        expect(rule.get_by_role('link',name='Відеопояснення ·',exact=False)).to_have_attribute('href','#theory/video/14/3824/3861')
        page.goto(BASE+'/video-pilot-preview#theory/video/14/4036/4153',wait_until='networkidle')
        expect(page.get_by_role('navigation',name='Розділи лекції')).to_be_visible()
        expect(page.get_by_role('navigation',name='Розділи лекції').get_by_role('button')).to_have_count(16)
        for width in [320,390,768,1440]:
            page.set_viewport_size({'width':width,'height':900})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
            frame=page.locator('iframe').bounding_box();assert frame['width']>=200 and frame['height']>=200
        state['blocked']=True
        page.goto(BASE+'/video-pilot-preview?mode=explanation&question=46',wait_until='networkidle')
        expect(page.get_by_role('link',name='Відеопояснення ·',exact=False)).to_have_count(0)
        assert not errors,errors
        live_result=None
        if live_youtube:
            context.unroute('https://www.youtube-nocookie.com/**')
            state['blocked']=False
            page.goto(BASE+'/video-pilot-preview#theory/video/14/4036/4041',wait_until='domcontentloaded')
            expect(page.locator('iframe')).to_be_visible()
            frame=page.locator('iframe').element_handle().content_frame()
            assert frame is not None
            play=frame.locator('.ytp-large-play-button,.ytmCuedOverlayPlayButton')
            try:play.first.wait_for(state='visible',timeout=20000)
            except Exception:
                page.screenshot(path=str(OUT/'youtube-live-failure.png'),full_page=True)
                failure={'stage':'waiting_for_play_control','frame_url':frame.url,
                    'frame_text':frame.locator('body').inner_text()[:2000],
                    'note':'This failure does not invalidate the separately passed local UI/API checks.'}
                (OUT/'youtube-live-failure.json').write_text(json.dumps(failure,ensure_ascii=False,indent=2),encoding='utf8')
                raise
            play.first.click()
            deadline=time.monotonic()+25;observations=[]
            while time.monotonic()<deadline:
                page.wait_for_timeout(1000)
                sample=frame.evaluate('''()=>{const v=document.querySelector('video');return v?{time:v.currentTime,paused:v.paused,readyState:v.readyState}:null}''')
                if sample:observations.append(sample)
                if sample and sample['time']>=4040 and sample['paused']:break
            assert any(4035<=s['time']<=4043 and not s['paused'] and s['readyState']>=2 for s in observations),observations
            assert observations[-1]['paused'] and 4040<=observations[-1]['time']<=4043,observations
            live_result={'requested_start':4036,'requested_end':4041,'observations':observations,'autoplay_requested':False}
            page.screenshot(path=str(OUT/'youtube-real-bounded-playback.png'),full_page=False)
        context.close();browser.close()
    report={'actual_published_questions':checks,'widths':[320,390,768,1440],
        'quiz_retained_after_video_new_tab':True,'exact_start_end':True,'autoplay':False,
        'theory_block_link':True,'chapters':16,'blocked_explanation_ui':True,
        'real_youtube_playback_tested':live_youtube,'real_playback':live_result,'browser_transport':'current React components, actual DB payloads, locally intercepted API; no persistent profile/history writes',
        'page_errors':errors}
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--live-youtube',action='store_true')
    run(parser.parse_args().live_youtube)
