"""Real YouTube playback in a disposable browser; no application or database imports."""
import argparse
import functools
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
OUTPUT=ROOT/'database/generated/video-transcripts/lectures-2-3/validation/youtube-isolated'
IDS={'nzcp6-asEsE','1HfA9xoKsVE'}


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*args):pass


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--video',choices=sorted(IDS),required=True)
    p.add_argument('--start',type=int,required=True)
    a=p.parse_args()
    if not 0<=a.start<20000:raise ValueError('Invalid offset')
    OUTPUT.mkdir(parents=True,exist_ok=True)
    end=a.start+5
    html='''<!doctype html><html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:20px;font:16px Arial}#player{width:100%;max-width:1100px;aspect-ratio:16/9}button{padding:16px;margin-bottom:12px}</style><button id="play">Play isolated test fragment</button><div id="player"></div><pre id="status"></pre><script>
    window.log={ready:false,states:[],errors:[]};window.onYouTubeIframeAPIReady=function(){window.player=new YT.Player('player',{host:'https://www.youtube-nocookie.com',videoId:VIDEO,playerVars:{start:START,end:END,autoplay:0,playsinline:1,origin:location.origin},events:{onReady(){log.ready=true;log.before_click_state=player.getPlayerState();log.before_click_time=player.getCurrentTime();},onStateChange(e){log.states.push({state:e.data,time:player.getCurrentTime()});},onError(e){log.errors.push(e.data);}}});};document.getElementById('play').onclick=function(){log.clicked=true;player.playVideo();};setInterval(()=>{document.getElementById('status').textContent=JSON.stringify(log,null,2)},300);
    </script><script src="https://www.youtube.com/iframe_api"></script></html>'''.replace('VIDEO',json.dumps(a.video)).replace('START',str(a.start)).replace('END',str(end))
    target=OUTPUT/f'{a.video}.html';target.write_text(html,encoding='utf8')
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(OUTPUT)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    forbidden=[];telemetry=[];report={'youtube_id':a.video,'requested_start':a.start,'requested_end':end,'autoplay_requested':False,'application_loaded':False,'database_connections':0}
    try:
        with sync_playwright() as w:
            browser=w.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
            context=browser.new_context(viewport={'width':1280,'height':900},service_workers='block')
            def protect(route):
                u=urlparse(route.request.url)
                if u.port in (5173,8000) or u.hostname in ('127.0.0.1','localhost') and u.path.startswith('/api/'):
                    forbidden.append(route.request.url);route.abort()
                elif u.path.startswith('/api/stats/'):
                    telemetry.append(u.path);route.abort()
                else:route.continue_()
            context.route('**/*',protect)
            page=context.new_page()
            try:
                page.goto(f'http://127.0.0.1:{server.server_port}/{target.name}',wait_until='domcontentloaded',timeout=30000)
                page.wait_for_function('()=>window.log?.ready===true',timeout=45000)
                report['before_click']=page.evaluate('({state:player.getPlayerState(),time:player.getCurrentTime()})')
                assert report['before_click']['state']!=1,'Unexpected autoplay'
                page.locator('#play').click()
                page.wait_for_function('()=>player.getPlayerState()===1',timeout=30000)
                report['first_playing_time']=page.evaluate('player.getCurrentTime()')
                assert abs(report['first_playing_time']-a.start)<2
                page.wait_for_function('()=>player.getPlayerState()===0',timeout=20000)
                report['stopped_time']=page.evaluate('player.getCurrentTime()')
                assert abs(report['stopped_time']-end)<1
                report['passed']=True
            except Exception as e:
                report.update(passed=False,error=str(e))
            report['player_log']=page.evaluate('window.log')
            report['forbidden_app_requests']=forbidden
            report['youtube_telemetry_requests_blocked']=len(telemetry)
            assert not forbidden
            page.screenshot(path=str(OUTPUT/f'{a.video}-playback.png'))
            browser.close()
    finally:
        server.shutdown();server.server_close()
    (OUTPUT/f'{a.video}-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
