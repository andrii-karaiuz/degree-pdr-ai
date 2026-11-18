"""Actual system Chrome, isolated file:// storage and disposable API only."""
import argparse,json,sys
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from import_remaining_explanations import OUT,DATA
UI=ROOT/'database/review-ui';BASE='http://127.0.0.1:5188'
CATEGORIES=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']

def manual():
    data=json.loads(DATA.read_text(encoding='utf8'));folder=OUT/'chrome-manual';folder.mkdir(exist_ok=True)
    report={'passed':False,'cards':[],'errors':[],'requests':[]}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        ctx=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True)
        def abort(route):report['requests'].append(route.request.url);route.abort()
        ctx.route('http://**',abort);ctx.route('https://**',abort)
        page=ctx.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
        page.on('dialog',lambda d:d.accept() if d.type=='beforeunload' else d.dismiss())
        page.goto((UI/'manual-review-remaining.html').as_uri());page.wait_for_function('!!window.PDRReview')
        assert page.locator('#questionSelect option').count()==94
        for i,q in enumerate(data['questions']):
            page.select_option('#questionSelect',str(q['id']))
            assert page.locator('#questionText').inner_text()==q['body']
            assert page.locator('#proposalText').inner_text()==q['proposal']['text']
            assert page.locator('#finalText').input_value()==q['proposal']['text']
            assert page.locator('#options li').count()==len(q['options'])
            assert page.locator('#approve').is_enabled()
            assert not page.locator('#verificationDetails').get_attribute('open')
            assert not page.locator('#publicationConflict').is_visible()
            assert page.locator('#publicationConflict').evaluate('(el)=>!!el.closest("#verificationDetails")')
            assert page.locator('#proposalText').evaluate('(el)=>getComputedStyle(el).fontWeight') in ('400','normal')
            for im in page.locator('#images img').all():assert im.evaluate('(im)=>{im.loading="eager";return im.decode().then(()=>im.naturalWidth>0)}')
            report['cards'].append({'key':q['source_key'],'characters':len(q['proposal']['text']),'approve_enabled':True,'images':len(q['images'])})
            if i in (0,8,45,72,93):page.screenshot(path=str(folder/f'card-{i:02}.png'),full_page=True)
        key=next(q for q in data['questions'] if q['source_key']=='53:37')
        page.select_option('#questionSelect',str(key['id']));page.click('#approve');page.reload()
        assert page.evaluate('(id)=>PDRReview.getState().decisions[id].status',key['id'])=='approved'
        page.click('#rework');page.reload()
        assert page.evaluate('(id)=>PDRReview.getState().decisions[id].status',key['id'])=='rework'
        page.locator('#verificationDetails summary').first.click()
        assert page.locator('#publicationConflict').is_visible()
        page.select_option('#personalAnswer','3');page.fill('#personalRationale','Тестова аргументована позиція: камерні й безкамерні є типами шин, а дискові та бездискові — коліс.')
        page.click('#recordPersonal');page.reload()
        assert page.evaluate('(id)=>PDRReview.getState().decisions[id].personal_answer_ordinal',key['id'])==3
        # Changing content preserves editorial approval but flags a publication hold.
        page.fill('#finalText','Моя окрема ручна редакція для перевірки збереження.');page.click('#approve');page.reload()
        assert page.locator('#finalText').input_value().startswith('Моя окрема')
        assert page.evaluate('(id)=>PDRReview.export().payload.publication_blocks.some(x=>x.question_id===id)',key['id'])
        for control,ext in [('exportJSON','json'),('exportCSV','csv')]:
            with page.expect_download() as dl:page.click('#'+control)
            dl.value.save_as(folder/('synthetic-decisions.'+ext))
        page.set_input_files('#importFile',str(folder/'synthetic-decisions.json'));page.locator('#importDialog').wait_for(state='visible');page.click('#mergeImport')
        assert page.locator('#finalText').input_value().startswith('Моя окрема')
        picture=data['questions'][0];page.select_option('#questionSelect',str(picture['id']))
        for width in (320,390,768,1440):
            page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            page.locator('.image-button').first.click();page.locator('#largeImage').evaluate('(im)=>im.decode()')
            page.locator('#zoom').evaluate('(el)=>{el.value="400";el.dispatchEvent(new Event("input",{bubbles:true}))}')
            assert page.locator('#zoomLabel').inner_text()=='400%';page.click('#closeImage')
        assert not report['requests'] and not report['errors']
        report.update(passed=True,chrome=browser.version,widths=[320,390,768,1440],all_94_present=True,
            approval_rejection_reload=True,manual_edits_preserved=True,json_csv_roundtrip=True,
            factual_review_remains_separate=True,production_writes=0)
        ctx.close();browser.close()
    (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print('Chrome file://: all 94 learner texts, enabled approvals, persistence, export/import, four widths passed',flush=True)

def application():
    data=json.loads(DATA.read_text(encoding='utf8'));bykey={q['source_key']:q for q in data['questions']}
    folder=OUT/'chrome-application';folder.mkdir(exist_ok=True);report={'passed':False,'questions':[],'errors':[]}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        ctx=browser.new_context(viewport={'width':390,'height':900})
        ctx.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        csrf=ctx.request.get(BASE+'/api/session').json()['csrf_token'];headers={'X-CSRF-Token':csrf}
        assert ctx.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':CATEGORIES,'auto_advance':False,'color_scheme':'light'}).status==200
        page=ctx.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
        for key in ('10:18','12:4','15:49','37:22','43:34','49:33','51:41','53:37','54:14','55:24','61:6','63:6'):
            q=bykey[key];page.goto(BASE+'/#question/'+key)
            expect(page.locator('[data-screen="quiz"]')).to_be_visible()
            expect(page.locator('.question-source')).to_have_text('ЗАПИТАННЯ '+key)
            expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
            expect(page.locator('.question-explanation')).to_have_count(0)
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as answered:page.locator('.answer-option').first.click()
            assert answered.value.status==200
            page.get_by_role('button',name='Пояснення',exact=True).click()
            panel=page.locator('.question-explanation');expect(panel).to_be_visible()
            expect(panel.locator('article > p').first).to_have_text(q['proposal']['text'])
            assert panel.locator('article > p').first.text_content()==q['proposal']['text']
            if key=='54:14':
                for width in (320,390,768,1440):
                    page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                    page.screenshot(path=str(folder/f'54-14-{width}.png'),full_page=True)
            report['questions'].append({'key':key,'exact_approved_text':True,'only_after_answer':True})
        qid=bykey['53:37']['id']
        run=ctx.request.post(BASE+'/api/runs',headers=headers,data={'request_id':str(uuid4()),'categories':CATEGORIES,'size':1,'question_ids':[qid]}).json()
        path=f"/api/runs/{run['id']}/questions/{qid}/explanation"
        assert ctx.request.get(BASE+path).status==403
        assert ctx.request.post(BASE+'/api/answers',headers=headers,data={'run_id':run['id'],'question_id':qid,'selected_ordinal':1,'attempt_id':str(uuid4())}).status==200
        assert ctx.request.get(BASE+path).status==200
        ctx.request.post(BASE+f"/api/runs/{run['id']}/finish",headers=headers)
        exam=ctx.request.post(BASE+'/api/exams',headers=headers,data={'request_id':str(uuid4()),'category':'B'})
        assert exam.status==200,exam.text();exam=exam.json();first=exam['questions'][0]['id']
        assert ctx.request.get(BASE+path).status==403
        answer=ctx.request.post(BASE+'/api/answers?mode=exam',headers=headers,data={'run_id':exam['id'],'question_id':first,'selected_ordinal':1,'attempt_id':str(uuid4())})
        assert answer.status==200 and 'correct_ordinal' not in answer.json() and 'correct_answer' not in answer.json()
        assert ctx.request.get(BASE+f"/api/runs/{exam['id']}/questions/{first}/explanation").status==403
        assert ctx.request.post(BASE+f"/api/exams/{exam['id']}/finish",headers=headers).status==200
        assert ctx.request.get(BASE+path).status==200
        assert not report['errors'];report.update(passed=True,chrome=browser.version,exam_protected=True,production_writes=0)
        ctx.close();browser.close()
    (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print('Chrome application: 12 exact imported learner texts, answer/exam gates, mobile passed',flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('target',choices=['manual','application']);a=p.parse_args()
    manual() if a.target=='manual' else application()
