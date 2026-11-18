"""Isolated public YouTube playback check: NO app, DB, profiles or API requests.

The only local HTML is supplied in-memory by Playwright at an unused origin.
No HTTP server is started. No real browser profile or application code loads.
"""
import json
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'database/generated/video-transcripts/validation/youtube-isolated'
ORIGIN='http://127.0.0.1:18765'


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    result={'youtube_id':'C2BBKodAOFw','requested_start':4036,'requested_end':4041,
        'app_loaded':False,'database_access':False,'application_api_requests':[],
        'autoplay':False,'observations':[],'passed':False}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':1280,'height':900})
        src='https://www.youtube-nocookie.com/embed/C2BBKodAOFw?start=4036&end=4041&enablejsapi=1&playsinline=1&origin=http%3A%2F%2F127.0.0.1%3A18765'
        html=f'<!doctype html><html><body><iframe width="960" height="540" src="{src}" title="First lecture isolated playback check" allow="encrypted-media" referrerpolicy="strict-origin-when-cross-origin"></iframe></body></html>'
        context.route(ORIGIN+'/youtube-only-check',lambda route:route.fulfill(body=html,content_type='text/html'))
        def reject_app(route):
            result['application_api_requests'].append(route.request.url)
            route.abort()
        # Extra guard: even an accidental application URL cannot be reached.
        context.route('http://127.0.0.1:5173/**',reject_app)
        context.route('http://127.0.0.1:8000/**',reject_app)
        page=context.new_page()
        try:
            page.goto(ORIGIN+'/youtube-only-check',wait_until='domcontentloaded')
            frame=page.locator('iframe').element_handle().content_frame()
            assert frame is not None
            play=frame.locator('.ytp-large-play-button,.ytmCuedOverlayPlayButton').first
            play.wait_for(state='visible',timeout=25000)
            # Explicit test click; the document never starts playback on load.
            play.click()
            deadline=time.monotonic()+25
            while time.monotonic()<deadline:
                page.wait_for_timeout(1000)
                sample=frame.evaluate('''()=>{const v=document.querySelector('video');return v?{time:v.currentTime,paused:v.paused,readyState:v.readyState}:null}''')
                if sample:result['observations'].append(sample)
                if sample and sample['time']>=4040 and sample['paused']:break
            observed=result['observations']
            assert any(4035<=s['time']<=4043 and not s['paused'] and s['readyState']>=2 for s in observed),observed
            assert observed[-1]['paused'] and 4040<=observed[-1]['time']<=4043,observed
            assert not result['application_api_requests']
            result['passed']=True
        except Exception as error:
            result['error']=type(error).__name__+': '+str(error)[:1000]
            result['frame_texts']=[f.locator('body').inner_text(timeout=3000)[:1500] for f in page.frames if f!=page.main_frame]
        finally:
            page.screenshot(path=str(OUT/'playback.png'),full_page=False)
            (OUT/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
            context.close();browser.close()
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(run())
