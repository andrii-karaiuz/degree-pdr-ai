"""Chrome with intercepted read-only content; --live additionally streams YouTube.

No request reaches the real API. Synthetic playback is explicitly separated from
the live YouTube probe in the report and screenshot filenames.
"""
import argparse,copy,json,sys,time
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from backend.app.theory_illustrations import TheoryImageStore
OUT=ROOT/'database/generated/lecture-theory'
BASE='http://127.0.0.1:5196/e2e/lecture-theory.html'
FAKE='''<!doctype html><meta charset="utf-8"><style>body{background:#25252a;color:white;font:18px system-ui;display:grid;place-content:center;height:90vh}button{font:inherit;padding:15px}</style><button id="toggle">Тест інтерфейсу плеєра</button><script>
let t=Number(new URL(location.href).searchParams.get('start')),paused=true,listening=false,end=null;window.commands=[];
function send(event,info){parent.postMessage(JSON.stringify({event,info}),'http://127.0.0.1:5196')}
onmessage=e=>{let d;try{d=JSON.parse(e.data)}catch{return}if(d.event==='listening'){listening=true;send('initialDelivery',{playerState:paused?2:1,currentTime:t})}if(d.event==='command'){commands.push(d);if(d.func==='seekTo'){t=d.args[0];end=null}if(d.func==='pauseVideo')paused=true;send('onStateChange',paused?2:1)}};
toggle.onclick=()=>{paused=!paused;send('onStateChange',paused?2:1)};
setInterval(()=>{if(!paused)t+=.2;if(listening)send('infoDelivery',{currentTime:t,playerState:paused?2:1})},200);
</script>'''


def main(live=False):
    fixture=json.loads((OUT/'fixture.json').read_text(encoding='utf8'))
    assets={str(a['id']):a for a in fixture['assets']};image_cache={}
    report={'live':live,'passed':False,'api_writes':[],'page_errors':[],'lectures':[],'images':set()}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1000})
        def api(route):
            req=route.request;u=urlparse(req.url);path=u.path
            if req.method!='GET':report['api_writes'].append({'method':req.method,'path':path});route.abort();return
            data={'/api/session':{'csrf_token':'isolated-lecture-ui'},'/api/theory':fixture['catalogue'],
                  '/api/theory/state':fixture['state'],'/api/theory/videos':fixture['videos']}.get(path)
            if path.startswith('/api/theory/sections/'):data=fixture['sections'][path.rsplit('/',1)[1]]
            elif path.startswith('/api/theory/videos/'):
                data=copy.deepcopy(fixture['details'][path.rsplit('/',1)[1]])
                params=parse_qs(u.query);data['start_seconds']=int(params.get('start',[0])[0]);data['end_seconds']=int(params['end'][0]) if 'end' in params else None
            elif path.startswith('/api/theory/illustrations/'):
                identity=path.rsplit('/',1)[1];report['images'].add(identity)
                if identity not in image_cache:image_cache[identity]=TheoryImageStore().read(assets[identity])
                body,kind=image_cache[identity];route.fulfill(status=200,content_type=kind,body=body);return
            if data is None:raise AssertionError('Unexpected API '+path)
            route.fulfill(status=200,content_type='application/json',body=json.dumps(data,ensure_ascii=False))
        context.route('http://127.0.0.1:5196/api/**',api)
        if not live:context.route('https://www.youtube-nocookie.com/embed/**',lambda r:r.fulfill(status=200,content_type='text/html',body=FAKE))
        page=context.new_page();page.on('pageerror',lambda e:report['page_errors'].append(str(e)))
        page.add_init_script("window.youtubeProbe=[];addEventListener('message',e=>{if(!e.origin.includes('youtube'))return;try{const d=JSON.parse(e.data);if(d.event==='onError')window.youtubeProbe.push(d)}catch{}})")
        videos=[fixture['details']['20']] if live else list(fixture['details'].values())
        for video in videos:
            page.goto(BASE+f'#theory/video/{video["id"]}',wait_until='domcontentloaded')
            expect(page.locator('.lecture-topic')).to_have_count(len(video['theory_topics']))
            assert page.locator('.lecture-topic[open]').count()==0
            page.evaluate('window.checkedFrame=document.querySelector("iframe")')
            for detail in page.locator('.lecture-topic').all():detail.locator('summary').click()
            expected=sum(len(t['block_ids']) for t in video['theory_topics'])
            expect(page.locator('.lecture-topic .rule-block')).to_have_count(expected)
            assert page.evaluate('window.checkedFrame===document.querySelector("iframe")')
            # Verify every displayed normative block against the original source.
            for topic in video['theory_topics']:
                source={b['id']:b for b in fixture['sections'][str(topic['section_number'])]['section']['blocks']}
                for bid in topic['block_ids']:
                    block=source[bid];actual=page.locator(f'[data-block-id="{bid}"]')
                    if block['kind']!='table':assert block['body'] in actual.text_content()
                    else:assert actual.locator('td').all_text_contents()==[cell['text'] for row in block['cells'] for cell in row]
            page.locator('.lecture-topic img').evaluate_all('(images)=>images.forEach(i=>i.loading="eager")')
            page.locator('.lecture-topic img').evaluate_all('(images)=>Promise.all(images.map(i=>i.decode()))')
            report['lectures'].append({'id':video['id'],'topics':len(video['theory_topics']),'blocks':expected,'images':page.locator('.lecture-topic img').count()})
        # Use lecture 7 for real playback and for layout checks with three topics.
        video=fixture['details']['20']
        if not live:
            page.goto(BASE+'#theory/video/20');expect(page.locator('.lecture-topic')).to_have_count(3)
            for d in page.locator('.lecture-topic').all():d.locator('summary').click()
            page.locator('iframe').content_frame.locator('#toggle').click()
            frame=next(f for f in page.frames if 'youtube-nocookie.com/embed' in f.url)
            page.wait_for_timeout(500);before=frame.evaluate('t');page.locator('.lecture-reading').evaluate('(el)=>el.scrollTop=2000')
            page.wait_for_timeout(600);assert frame.evaluate('t')>before and not frame.evaluate('paused')
            watch=page.locator('.lecture-topic-seek').first
            if watch.count():
                watch.click();page.wait_for_timeout(350);assert frame.evaluate('commands.some(c=>c.func==="seekTo")')
                assert page.locator('.lecture-topic[open]').count()==3
            report['synthetic_playback_while_reading']=True
        else:
            page.wait_for_timeout(7000)
            frame=next((f for f in page.frames if 'youtube-nocookie.com/embed/' in f.url),None)
            if frame is None:
                page.screenshot(path=str(OUT/'live-failure.png'))
                report.update(images=sorted(report['images']),youtube_errors=page.evaluate('window.youtubeProbe'))
                (OUT/'live-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
                raise AssertionError('YouTube embed unavailable: '+json.dumps(report['youtube_errors']))
            play=frame.locator('.ytp-large-play-button,.ytmCuedOverlayPlayButton').filter(visible=True)
            if play.count():play.first.click()
            else:
                box=page.locator('iframe').bounding_box();page.mouse.click(box['x']+box['width']/2,box['y']+box['height']/2)
            page.wait_for_timeout(5000)
            def media():return frame.evaluate('()=>{const v=document.querySelector("video");return v?{time:v.currentTime,paused:v.paused,ready:v.readyState}:null}')
            initial=media();assert initial and initial['ready']>=2 and not initial['paused'],initial
            page.locator('.lecture-reading').evaluate('(el)=>el.scrollTop=2000');page.wait_for_timeout(1500)
            after=media();assert after['time']>initial['time'] and not after['paused'],after
            summary=page.locator('.lecture-topic > summary').first
            summary.click();page.wait_for_timeout(400);summary.click();page.wait_for_timeout(400)
            assert not media()['paused'] and page.locator('.lecture-topic[open]').count()==len(video['theory_topics'])
            # A verified block link must seek within this iframe and keep all topics open.
            button=page.locator('.lecture-topic-seek').first
            assert button.count();target=next(t['start_seconds'] for t in video['theory_topics'] if t['start_seconds'] is not None)
            page.evaluate('window.checkedFrame=document.querySelector("iframe")');button.click();page.wait_for_timeout(2000)
            sought=media();assert abs(sought['time']-target)<5,sought
            assert page.evaluate('window.checkedFrame===document.querySelector("iframe")')
            report['live_playback']={'before':initial,'after_scroll':after,'after_seek':sought,'target':target}
            clip=page.locator('.lecture-topic .theory-segment button').first
            clip.click()
            deadline=time.monotonic()+12
            while time.monotonic()<deadline:
                page.wait_for_timeout(350)
                current=media()
                if current and current['ready']>=2 and not current['paused']:break
            assert current and current['ready']>=2 and not current['paused'],current
            # Check the actual bounded clip, then scrub near its end to avoid
            # waiting through a long lecture during the browser test.
            parts=page.evaluate('location.hash.split("/")');end=int(parts[4])
            page.locator('iframe').evaluate('(el,end)=>el.contentWindow.postMessage(JSON.stringify({event:"command",func:"seekTo",args:[end-1,true]}),"https://www.youtube-nocookie.com")',end)
            deadline=time.monotonic()+12
            while time.monotonic()<deadline:
                page.wait_for_timeout(350);stopped=media()
                if stopped and stopped['paused'] and stopped['time']>=end-.5:break
            assert stopped['paused'] and end-.5<=stopped['time']<end+1.5,stopped
            button.click();page.wait_for_timeout(800);paused_seek=media()
            assert paused_seek['paused'] and abs(paused_seek['time']-target)<2,paused_seek
            report['live_playback'].update(clip_end=end,stopped_at_end=stopped,paused_seek=paused_seek,accordion_state_preserved=True)
        for width in [1440,768,390,320]:
            page.set_viewport_size({'width':width,'height':1000 if width==1440 else 844})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            dock=page.locator('.lecture-player-dock').bounding_box();reader=page.locator('.lecture-reading').bounding_box()
            assert reader['y']>=dock['y']+dock['height']-1,(dock,reader)
            if width==1440:
                before=page.locator('iframe').bounding_box();page.locator('.lecture-reading').evaluate('(el)=>el.scrollTop+=1500')
                assert abs(page.locator('iframe').bounding_box()['y']-before['y'])<1
            else:assert page.locator('.lecture-reading').evaluate('(el)=>getComputedStyle(el).overflowY')=='visible'
            page.locator('.lecture-reading').evaluate('(el)=>el.scrollTop=0');page.evaluate('scrollTo(0,100)')
            page.screenshot(path=str(OUT/f'{"live" if live else "ui"}-{width}.png'))
        assert not report['api_writes'] and not report['page_errors'],report
        if live:
            page.set_viewport_size({'width':390,'height':1000})
            page.locator('.lecture-topic').evaluate_all('(items)=>items.forEach(d=>d.open=false)')
            page.evaluate('scrollTo(0,0)');page.screenshot(path=str(OUT/'live-mobile-collapsed.png'))
        report.update(passed=True,images=sorted(report['images']),widths=[1440,768,390,320])
        context.close();browser.close()
    (OUT/f'{"live" if live else "browser"}-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('images','lectures')},ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--live',action='store_true');main(parser.parse_args().live)
