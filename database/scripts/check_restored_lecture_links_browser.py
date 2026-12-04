"""Real Chrome, verified lecture links, disposable learner profile/database."""
import sys,json
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from author_notes_isolated import connect,DATABASE
from author_note_publication import write
OUT=ROOT/'database/generated/restore-lecture-explanations/20261121'
BASE='http://127.0.0.1:5191'


def main():
    with connect() as c:
        cases=[{'source_key':'26:10','youtube_id':'i4uReojV6OM'}]
        for identity in ('jiN_gq0SJmY','S6PG8fLn7lM'):
            row=c.execute('''SELECT p.source_key,v.youtube_id FROM question_video q
                JOIN practice_question p ON p.id=q.question_id JOIN video_segment s ON s.id=q.segment_id
                JOIN video_lecture v ON v.id=s.video_id WHERE q.review_status='verified'
                AND s.review_status='verified' AND v.youtube_id=%s ORDER BY q.question_id LIMIT 1''',(identity,)).fetchone()
            assert row;cases.append(row)
    report={'passed':False,'database':DATABASE,'cases':[],'widths':[320,390,768,1440],'errors':[],'production_requests':[]}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1000})
        context.add_init_script("if(window===window.top)sessionStorage.setItem('pdr:splash:seen','1')")
        def route(r):
            if ':5191/api/' not in r.request.url:report['production_requests'].append(r.request.url);r.abort()
            else:r.continue_()
        context.route('**/api/**',route)
        csrf=context.request.get(BASE+'/api/session').json()['csrf_token']
        result=context.request.patch(BASE+'/api/me/preferences',headers={'X-CSRF-Token':csrf},data={
            'categories':['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T'],'auto_advance':False})
        assert result.ok
        page=context.new_page();expect.set_options(timeout=15000)
        page.on('pageerror',lambda e:report['errors'].append(str(e)))
        for case in cases:
            page.goto(BASE+'/#question/'+case['source_key'])
            expect(page.locator('[data-screen="quiz"]')).to_be_visible()
            toggle=page.get_by_role('button',name='Пояснення',exact=True);expect(toggle).to_be_disabled()
            assert page.get_by_label('Відеопояснення',exact=True).count()==0
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST'):
                page.locator('.answer-option').first.click()
            expect(toggle).to_be_enabled()
            with page.expect_response(lambda r:r.url.endswith('/explanation')) as response:toggle.click()
            payload=response.value.json();assert 'video_sources' not in payload
            video=next(v for v in payload['videos'] if v['youtube_id']==case['youtube_id'])
            if case['source_key']=='26:10':
                assert video['start_seconds']==3904 and video['title']=='Пішоходи в житловій та пішохідній зоні'
            panel=page.locator('.question-explanation');expect(panel.get_by_label('Відеопояснення',exact=True)).to_be_visible()
            assert panel.get_by_text('Запитання у відеодобірці',exact=True).count()==0
            for identity in ('-CiGBr0obCI','ALSfH0pr2dI','PgW2PEgoUnA'):
                assert identity not in json.dumps(payload) and panel.locator(f'a[href*="{identity}"]').count()==0
            href=f"#theory/video/{video['video_id']}/{video['start_seconds']}/{video['end_seconds']}"
            link=panel.locator(f'a[href="{href}"]')
            expect(link).to_be_visible()
            for width in report['widths']:
                page.set_viewport_size({'width':width,'height':1000});link.scroll_into_view_if_needed()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                folder=OUT/'browser';folder.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(folder/(case['source_key'].replace(':','-')+'-'+str(width)+'.png')))
            with context.expect_page() as new_tab:link.click()
            lecture=new_tab.value;lecture.wait_for_load_state('domcontentloaded')
            expect(lecture.locator('iframe')).to_be_visible()
            src=lecture.locator('iframe').get_attribute('src')
            assert case['youtube_id'] in src and f"start={video['start_seconds']}" in src and 'autoplay=1' not in src
            assert lecture.evaluate('location.hash')==href
            lecture.close()
            report['cases'].append({'source_key':case['source_key'],'youtube_id':case['youtube_id'],'href':href,'actual_tab_and_player_checked':True})
        assert not report['errors'] and not report['production_requests']
        report['passed']=True;context.close();browser.close()
    write(OUT/'browser-results.json',report);print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
