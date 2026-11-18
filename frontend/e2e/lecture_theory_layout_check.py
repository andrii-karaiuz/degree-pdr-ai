"""Read-only content snapshots, isolated Chrome, no live application API calls.

Both current and actually running older lecture metadata are exercised. --live
streams the real lecture 2 YouTube embed for playback checks and screenshots.
"""
import argparse,copy,json,sys,time
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from backend.app.theory_illustrations import TheoryImageStore
OUT=ROOT/'database/generated/lecture-theory-layout-20261118'
BASE='http://127.0.0.1:5197/e2e/lecture-theory.html'
FAKE='''<!doctype html><meta charset="utf-8"><style>body{background:#25252a;color:white;font:18px system-ui;display:grid;place-content:center;height:90vh}button{font:inherit;padding:15px}</style><button id="toggle">Перевірка компонування плеєра</button><script>
let t=Number(new URL(location.href).searchParams.get('start')),paused=true,listening=false;window.commands=[];
function send(event,info){parent.postMessage(JSON.stringify({event,info}),'http://127.0.0.1:5197')}
onmessage=e=>{let d;try{d=JSON.parse(e.data)}catch{return}if(d.event==='listening'){listening=true;send('initialDelivery',{playerState:paused?2:1,currentTime:t})}if(d.event==='command'){commands.push(d);if(d.func==='seekTo')t=d.args[0];if(d.func==='pauseVideo')paused=true;send('onStateChange',paused?2:1)}};
toggle.onclick=()=>{paused=!paused;send('onStateChange',paused?2:1)};
setInterval(()=>{if(!paused)t+=.2;if(listening)send('infoDelivery',{currentTime:t,playerState:paused?2:1})},200);
</script>'''


def main(live=False):
    fixture=json.loads((ROOT/'database/generated/lecture-theory/fixture.json').read_text(encoding='utf8'))
    legacy=json.loads((OUT/'legacy-live-metadata.json').read_text(encoding='utf8'))
    assets={str(a['id']):a for a in fixture['assets']};image_cache={}
    report={'live_youtube':live,'passed':False,'api_writes':[],'page_errors':[],
            'lectures':[],'images':set(),'api_schema':'legacy','widths':[320,390,768,1440]}
    schema=['legacy']
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1300})
        def api(route):
            req=route.request;u=urlparse(req.url);path=u.path
            if req.method!='GET':report['api_writes'].append({'method':req.method,'path':path});route.abort();return
            data={'/api/session':{'csrf_token':'isolated-layout-check'},'/api/theory':fixture['catalogue'],
                  '/api/theory/state':fixture['state'],'/api/theory/videos':fixture['videos']}.get(path)
            if path.startswith('/api/theory/sections/'):data=fixture['sections'][path.rsplit('/',1)[1]]
            elif path.startswith('/api/theory/videos/'):
                source=legacy if schema[0]=='legacy' else fixture['details']
                data=copy.deepcopy(source[path.rsplit('/',1)[1]])
                params=parse_qs(u.query);data['start_seconds']=int(params.get('start',[0])[0]);data['end_seconds']=int(params['end'][0]) if 'end' in params else None
            elif path.startswith('/api/theory/illustrations/'):
                identity=path.rsplit('/',1)[1];report['images'].add(identity)
                if identity not in image_cache:image_cache[identity]=TheoryImageStore().read(assets[identity])
                body,kind=image_cache[identity];route.fulfill(status=200,content_type=kind,body=body);return
            if data is None:raise AssertionError('Unexpected API '+path)
            route.fulfill(status=200,content_type='application/json',body=json.dumps(data,ensure_ascii=False))
        context.route('http://127.0.0.1:5197/api/**',api)
        if not live:context.route('https://www.youtube-nocookie.com/embed/**',lambda r:r.fulfill(status=200,content_type='text/html',body=FAKE))
        page=context.new_page();page.on('pageerror',lambda e:report['page_errors'].append(str(e)))
        def frame():return next(f for f in page.frames if 'youtube-nocookie.com/embed/' in f.url)
        def media():return frame().evaluate('()=>{const v=document.querySelector("video");return v?{time:v.currentTime,paused:v.paused,ready:v.readyState}:null}') if live else frame().evaluate('()=>({time:t,paused,ready:4})')
        def top():
            page.evaluate('scrollTo(0,0)');page.locator('.lecture-reading').evaluate('(el)=>el.scrollTop=0')
            page.wait_for_timeout(200)
        def capture(name):page.screenshot(path=str(OUT/f'{"live" if live else "ui"}-{name}.png'))
        def no_overlap():
            a=page.locator('.lecture-player-dock').bounding_box();b=page.locator('.lecture-reading').bounding_box()
            assert b['y']>=a['y']+a['height']-1,(a,b)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        def verify_content(video):
            expected=sum(len(t['block_ids']) for t in video['theory_topics'])
            expect(page.locator('.lecture-topic .rule-block')).to_have_count(expected)
            for topic in video['theory_topics']:
                section=fixture['sections'][str(topic['section_number'])]['section']
                source={b['id']:b for b in section['blocks']}
                for bid in topic['block_ids']:
                    b=source[bid];actual=page.locator(f'.lecture-topic [data-block-id="{bid}"]')
                    if b['kind']=='table':assert actual.locator('td').all_text_contents()==[c['text'] for row in b['cells'] for c in row]
                    else:assert b['body'] in actual.text_content(),(video['id'],bid)
            page.locator('.lecture-topic img').evaluate_all('(images)=>images.forEach(i=>i.loading="eager")')
            page.locator('.lecture-topic img').evaluate_all('(images)=>Promise.all(images.map(i=>i.decode()))')
            return expected
        # All 45 full topics must exist both with the older live API metadata
        # and with the latest API, which has explicit theory_topics.
        if not live:
            for version in ['legacy','current']:
                schema[0]=version
                for video in fixture['details'].values():
                    page.goto(BASE+f'#theory/video/{video["id"]}',wait_until='domcontentloaded')
                    expect(page.locator('.lecture-topic')).to_have_count(len(video['theory_topics']))
                    assert page.locator('.lecture-topic[open]').count()==0
                    initial=page.locator('iframe').bounding_box();assert 990<=initial['width']<=1000
                    assert abs(initial['width']/initial['height']-16/9)<.02
                    expect(page.get_by_text('Розділи лекції',exact=True)).to_have_count(0)
                    expect(page.get_by_text('Перевірені фрагменти',exact=True)).to_have_count(0)
                    page.evaluate('window.checkedFrame=document.querySelector("iframe")')
                    # Programmatic summaries avoid the browser scrolling ahead
                    # while opening a later long topic; onToggle still loads it.
                    page.locator('.lecture-topic > summary').evaluate_all('(items)=>items.forEach(s=>s.click())')
                    expected=verify_content(video)
                    assert page.evaluate('window.checkedFrame===document.querySelector("iframe")')
                    assert page.locator('.lecture-topic[open]').count()==len(video['theory_topics'])
                    # Every lecture is also checked on a narrow phone and a
                    # shorter desktop, not only the requested lecture 2.
                    for width,height in [(390,844),(1440,900)]:
                        page.set_viewport_size({'width':width,'height':height});top();no_overlap()
                        if width==390:assert page.locator('.lecture-reading').evaluate('(el)=>getComputedStyle(el).overflowY')=='visible'
                    page.set_viewport_size({'width':1440,'height':1300});top()
                    report['lectures'].append({'schema':version,'id':video['id'],'topics':len(video['theory_topics']),
                       'full_text_blocks':expected,'images_loaded':page.locator('.lecture-topic img').count()})
        schema[0]='legacy'
        page.goto(BASE+'#theory/video/15',wait_until='domcontentloaded')
        expect(page.locator('.lecture-topic')).to_have_count(2);top()
        initial=page.locator('iframe').bounding_box();assert initial['width']>=990
        assert not page.locator('.lecture-study').evaluate('(el)=>el.classList.contains("is-compact")')
        if not live:capture('01-large-topics')
        page.evaluate('window.checkedFrame=document.querySelector("iframe")')
        page.locator('.lecture-topic > summary').first.click()
        expect(page.locator('.lecture-topic').first.locator('.rule-block')).to_have_count(145)
        top()
        if not live:capture('02-expanded-full-text')
        assert page.locator('.lecture-topic').first.locator('[data-rule-locator]').count()==145
        # Start by a deliberate click; never autoplay. The real playback probe
        # uses the actual YouTube media element in a clean browser profile.
        if live:
            page.wait_for_timeout(5500)
            play=frame().locator('.ytp-large-play-button,.ytmCuedOverlayPlayButton').filter(visible=True)
            if play.count():play.first.click()
            else:
                box=page.locator('iframe').bounding_box();page.mouse.click(box['x']+box['width']/2,box['y']+box['height']/2)
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                page.wait_for_timeout(500);playing=media()
                if playing and playing['ready']>=2 and not playing['paused']:break
            assert playing and playing['ready']>=2 and not playing['paused'],playing
        else:frame().locator('#toggle').click()
        if live:
            page.wait_for_timeout(800)
            page.locator('.lecture-topic > summary').first.click();top()
            capture('01-large-topics')
            page.locator('.lecture-topic > summary').first.click();top()
            expect(page.locator('.lecture-topic').first.locator('.rule-block')).to_have_count(145)
            capture('02-expanded-full-text')
        before=media();page.locator('.lecture-reading').evaluate('(el)=>el.scrollTop=800')
        page.wait_for_timeout(700)
        expect(page.locator('.lecture-study')).to_have_class('lecture-study is-compact')
        compact_box=page.locator('iframe').bounding_box()
        if not (400<=compact_box['width']<=420 and compact_box['y']>=-1):
            capture('failure-compact')
            print(page.evaluate('()=>({scroll:scrollY,elements:[".lecture-page",".lecture-study",".lecture-scroll-anchor",".main-content"].map(s=>{const el=document.querySelector(s),c=getComputedStyle(el),b=el.getBoundingClientRect();return {s,y:b.y,height:b.height,position:c.position,paddingBottom:c.paddingBottom,marginTop:c.marginTop}})})'),flush=True)
        assert 400<=compact_box['width']<=420 and compact_box['y']>=-1,compact_box
        assert page.evaluate('window.checkedFrame===document.querySelector("iframe")')
        page.wait_for_timeout(800);after=media();assert after['time']>before['time'] and not after['paused'],(before,after)
        no_overlap();capture('03-compact-reading')
        # Opening the other full section leaves the existing topic and video.
        page.locator('.lecture-topic > summary').nth(1).evaluate('(el)=>el.click()')
        expect(page.locator('.lecture-topic').nth(1).locator('.rule-block')).to_have_count(49)
        verify_content(fixture['details']['15'])
        assert page.locator('.lecture-topic[open]').count()==2
        top();page.wait_for_timeout(300)
        assert page.locator('iframe').bounding_box()['width']>=990
        assert page.evaluate('window.checkedFrame===document.querySelector("iframe")')
        returned=media();assert returned['time']>=after['time'] and not returned['paused']
        # A topic timestamp seeks within the same iframe and keeps both open.
        page.locator('.lecture-topic-seek').first.click()
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            page.wait_for_timeout(350);sought=media()
            if sought and abs(sought['time']-818)<4 and sought['ready']>=2:break
        assert abs(sought['time']-818)<4,sought
        assert page.locator('.lecture-topic[open]').count()==2
        assert page.evaluate('window.checkedFrame===document.querySelector("iframe")')
        report['playback']={'before_scroll':before,'compact':after,'back_to_large':returned,'sought':sought,'same_iframe':True}
        # Illustrations retain their existing modal and 400% magnification.
        image=page.locator('.lecture-topic .rule-illustration-open').first
        image.click();expect(page.locator('dialog[open]')).to_be_visible()
        for _ in range(6):page.get_by_role('button',name='Збільшити ілюстрацію',exact=True).click()
        expect(page.get_by_role('button',name='Скинути масштаб',exact=True)).to_have_text('400%')
        page.get_by_role('button',name='Закрити ілюстрацію',exact=True).click()
        assert page.evaluate('window.checkedFrame===document.querySelector("iframe")')
        for width in [768,390,320]:
            page.set_viewport_size({'width':width,'height':1000 if width==390 else 844});top()
            assert page.locator('.lecture-reading').evaluate('(el)=>getComputedStyle(el).overflowY')=='visible'
            assert not page.locator('.lecture-study').evaluate('(el)=>el.classList.contains("is-compact")')
            no_overlap();capture('04-mobile-expanded' if width==390 else f'width-{width}')
            if width==390:
                page.locator('.lecture-topic > summary').evaluate_all('(items)=>items.forEach(s=>s.closest("details").open=false)')
                capture('04-mobile-topics')
                page.locator('.lecture-topic > summary').first.click();expect(page.locator('.lecture-topic').first.locator('.rule-block')).to_have_count(145)
        assert not report['api_writes'] and not report['page_errors'],report
        report.update(passed=True,images=sorted(report['images']),initial_player_width=initial['width'],compact_player_width=compact_box['width'],
            lecture_two={'sections':[2,4],'full_blocks':[145,49],'approved_illustrations':[77,45]},chrome=browser.version)
        context.close();browser.close()
    (OUT/f'{"live" if live else "browser"}-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('images','lectures')},ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--live',action='store_true');main(p.parse_args().live)
