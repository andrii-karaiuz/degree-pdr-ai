"""Optional live YouTube playback probe. Streams in Chrome; never downloads MP4s."""
import json,sys
from datetime import datetime,timezone
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]

def run():
    out=ROOT/'database/generated/frontend-validation'/('theory-player-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        page=browser.new_page(viewport={'width':1280,'height':900});page.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        try:
            page.goto('http://127.0.0.1:5173/#theory/videos',wait_until='domcontentloaded')
            expect(page.locator('.theory-video-row')).to_have_count(13)
            page.locator('.theory-video-row').last.scroll_into_view_if_needed()
            page.wait_for_function("[...document.querySelectorAll('.theory-video-row img')].every(i=>i.complete&&i.naturalWidth>0)")
            data=page.request.get('http://127.0.0.1:5173/api/theory/videos').json();video=data[0]
            page.goto(f'http://127.0.0.1:5173/#theory/video/{video["id"]}/60',wait_until='domcontentloaded')
            expect(page.locator('iframe')).to_be_visible();page.wait_for_timeout(6000)
            frame=next(f for f in page.frames if 'youtube-nocookie.com/embed/' in f.url)
            button=frame.locator('.ytmCuedOverlayPlayButton,.ytp-large-play-button').filter(visible=True)
            if button.count():button.first.click()
            else:
                rect=page.locator('iframe').bounding_box();page.mouse.click(rect['x']+rect['width']/2,rect['y']+rect['height']/2)
            # YouTube's Trusted Types policy blocks Playwright's string-polling
            # helper. Wait normally and inspect the DOM without altering policy.
            page.wait_for_timeout(5000)
            media=frame.evaluate("()=>{const v=document.querySelector('video');return {readyState:v.readyState,time:v.currentTime,duration:v.duration,paused:v.paused}}")
            assert 58<=media['time']<90 and media['readyState']>=2 and not media['paused'],media
            page.screenshot(path=str(out/'playback.png'),full_page=False)
            for width in [320,390]:
                page.set_viewport_size({'width':width,'height':844});rect=page.locator('iframe').bounding_box()
                assert rect['width']>=200 and rect['height']>=200,rect
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),page.evaluate('({width:innerWidth,scroll:document.documentElement.scrollWidth})')
            (out/'report.json').write_text(json.dumps({'youtube_id':video['youtube_id'],'requested_start':60,'media':media,
                'thumbnails_loaded':13,'mobile_minimum_player_size':'200x200','thematic_timestamp_created':False},indent=2),encoding='utf8')
            print(str(out/'report.json'))
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True);raise
        finally:browser.close()

if __name__=='__main__':run()
