"""System Chrome QA: only a disposable API and fresh file:// contexts."""
import argparse,json,sys
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from review_publication import OUT,EXPORT
from review_publication_isolated import isolation,DATABASE
UI=ROOT/'database/review-ui'
BASE='http://127.0.0.1:5187'
CATEGORIES=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']

def manual():
    output=OUT/'browser-manual';output.mkdir(parents=True,exist_ok=True)
    data=json.loads((UI/'manual-review-remaining.json').read_text(encoding='utf8'))
    report={'passed':False,'profile':'fresh isolated Chrome context','cards':[],'widths':[],'http_requests':[],'errors':[]}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True)
        context.route('http://**',lambda r:(report['http_requests'].append(r.request.url),r.abort()))
        context.route('https://**',lambda r:(report['http_requests'].append(r.request.url),r.abort()))
        page=context.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
        page.on('dialog',lambda d:d.accept() if d.type=='beforeunload' else d.dismiss())
        page.goto((UI/'manual-review-remaining.html').as_uri());page.wait_for_function('!!window.PDRReview')
        assert page.locator('#questionSelect option').count()==94
        for i,q in enumerate(data['questions']):
            page.select_option('#questionSelect',str(q['id']))
            assert page.locator('#questionText').inner_text()==q['body']
            assert page.locator('#proposalText').inner_text()==q['proposal']['text']
            assert page.locator('#finalText').input_value()==data['initial_decisions'][str(q['id'])]['final_explanation']
            assert page.locator('#options li').count()==len(q['options'])
            assert page.locator('#approve').is_disabled()==q['approval_blocked']
            if q['approval_blocked']:
                assert page.locator('#publicationConflict').is_visible()
                assert page.locator('#publicationConflictText').inner_text()==(q.get('publication_conflict_text') or q.get('editorial_notes') or q['reason'])
            for im in page.locator('#images img').all():assert im.evaluate('(im)=>{im.loading="eager";return im.decode().then(()=>im.naturalWidth>0)}')
            report['cards'].append({'key':q['source_key'],'text_length':len(q['proposal']['text']),'blocked':q['approval_blocked']})
            if i in (0,45,93):page.screenshot(path=str(output/f'card-{i:02}.png'),full_page=True)
        conflict=next(q for q in data['questions'] if q['source_key']=='53:37')
        page.select_option('#questionSelect',str(conflict['id']))
        page.click('#recordPersonal');assert 'обґрунтування' in page.locator('#message').inner_text()
        assert page.evaluate('(id)=>window.PDRReview.getState().decisions[id].personal_recorded_at',conflict['id']) is None
        page.select_option('#personalAnswer','3');page.fill('#personalRationale','Моя тестова аргументована позиція: конструкція камерної та безкамерної шини відповідає варіанту 3.')
        page.click('#recordPersonal');page.reload()
        assert page.locator('#approve').is_disabled()
        assert page.locator('#personalAnswer').input_value()=='3'
        assert page.locator('#personalRationale').input_value().startswith('Моя тестова')
        assert page.evaluate('(id)=>window.PDRReview.export().payload.publication_blocks.some(b=>b.question_id===id)',conflict['id'])
        ready=next(q for q in data['questions'] if not q['approval_blocked'])
        page.select_option('#questionSelect',str(ready['id']));page.click('#approve');page.reload()
        assert page.evaluate('(id)=>window.PDRReview.getState().decisions[id].status',ready['id'])=='approved'
        page.click('#rework');page.reload()
        assert page.evaluate('(id)=>window.PDRReview.getState().decisions[id].status',ready['id'])=='rework'
        for control,ext in [('exportJSON','json'),('exportCSV','csv')]:
            with page.expect_download() as dl:page.click('#'+control)
            dl.value.save_as(output/('synthetic-decisions.'+ext))
        envelope=json.loads((output/'synthetic-decisions.json').read_text(encoding='utf8'))
        assert len(envelope['payload']['decisions'])==94
        saved=next(x for x in envelope['payload']['decisions'] if x['question_id']==conflict['id'])
        assert saved['personal_answer_ordinal']==3 and len(saved['personal_rationale'])>25
        page.set_input_files('#importFile',str(output/'synthetic-decisions.json'));page.locator('#importDialog').wait_for(state='visible');page.click('#mergeImport')
        rework=next(q for q in data['questions'] if q['source_key']=='51:41')
        page.select_option('#questionSelect',str(rework['id']))
        assert page.locator('#finalText').input_value()==data['initial_decisions'][str(rework['id'])]['final_explanation']
        assert page.evaluate('(id)=>window.PDRReview.getState().decisions[id].status',rework['id'])=='rework'
        picture=next(q for q in data['questions'] if q['images'])
        page.select_option('#questionSelect',str(picture['id']))
        for width in (320,390,768,1440):
            page.set_viewport_size({'width':width,'height':900})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width
            page.locator('.image-button').first.click();page.locator('#largeImage').evaluate('(im)=>im.decode()')
            page.locator('#zoom').evaluate('(el)=>{el.value="400";el.dispatchEvent(new Event("input",{bubbles:true}))}')
            assert page.locator('#zoomLabel').inner_text()=='400%'
            page.click('#closeImage');report['widths'].append(width)
        assert not report['http_requests'] and not report['errors']
        report.update(passed=True,personal_reason_required=True,personal_position_survives_reload=True,publication_block_retained=True,
            approve_reject_reload=True,json_csv_export_import=True,previous_rejection_preserved=True,empty_cards=0,chrome=browser.version)
        context.close();browser.close()
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('Manual Chrome passed: 94 cards, personal rationale, retained blocks, exports and reload',flush=True)

def application():
    output=OUT/'browser-app';output.mkdir(parents=True,exist_ok=True)
    plan=json.loads((OUT/'publication-plan.json').read_text(encoding='utf8'))
    records={r['source_key']:r for r in plan['records']}
    report={'passed':False,'base':BASE,'database':DATABASE,'production_writes':0,'questions':[],'errors':[]}
    with isolation.connect() as db,sync_playwright() as p:
        assert db.info.dbname==DATABASE
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':390,'height':900})
        context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1')")
        csrf=context.request.get(BASE+'/api/session').json()['csrf_token'];headers={'X-CSRF-Token':csrf}
        assert context.request.patch(BASE+'/api/me/preferences',headers=headers,data={'categories':CATEGORIES,'auto_advance':False,'color_scheme':'light'}).status==200
        page=context.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
        page.goto(BASE)
        def open_question(key,expected):
            page.goto(BASE+'/#question/'+key)
            expect(page.locator('[data-screen="quiz"]')).to_be_visible()
            expect(page.locator('.question-source')).to_have_text('ЗАПИТАННЯ '+key)
            expect(page.get_by_role('button',name='Пояснення',exact=True)).to_be_disabled()
            expect(page.locator('.question-explanation')).to_have_count(0)
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as answered:
                page.locator('.answer-option').first.click()
            assert answered.value.status==200
            page.get_by_role('button',name='Пояснення',exact=True).click()
            panel=page.locator('.question-explanation');expect(panel).to_be_visible()
            if expected:
                expect(panel.locator('article > p').first).to_have_text(expected)
                assert panel.locator('article > p').first.text_content()==expected
            else:expect(panel.get_by_role('status')).to_contain_text('Пояснення готується')
            return panel
        for key in ('33:293','51:1','1:18','10:3','15:53','35:96','52:8','37:8','49:37'):
            if key not in records:continue
            panel=open_question(key,records[key]['explanation_text'])
            for im in page.locator('.question-images img').all():assert im.evaluate('(i)=>i.decode().then(()=>i.naturalWidth>0)')
            if key in ('51:1','37:8','49:37'):
                for width in (320,390,768,1440):
                    page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                    page.screenshot(path=str(output/f'{key.replace(":","-")}-{width}.png'),full_page=True)
            report['questions'].append({'key':key,'exact_final_text':True,'after_answer_only':True,'kind':records[key]['evidence']['approval_kind']})
        open_question('53:37',None)
        # Separate exam gates at HTTP level on this synthetic profile.
        qid=records['37:8']['question_id']
        r=context.request.post(BASE+'/api/runs',headers=headers,data={'request_id':str(uuid4()),'categories':CATEGORIES,'size':1,'question_ids':[qid]})
        assert r.status==200;run=r.json();path=f"/api/runs/{run['id']}/questions/{qid}/explanation"
        assert context.request.get(BASE+path).status==403
        assert context.request.post(BASE+'/api/answers',headers=headers,data={'run_id':run['id'],'question_id':qid,'selected_ordinal':1,'attempt_id':str(uuid4())}).status==200
        assert context.request.get(BASE+path).status==200
        context.request.post(BASE+f"/api/runs/{run['id']}/finish",headers=headers)
        exam=context.request.post(BASE+'/api/exams',headers=headers,data={'request_id':str(uuid4()),'category':'B'})
        assert exam.status==200,exam.text();exam=exam.json();first=exam['questions'][0]['id']
        assert context.request.get(BASE+path).status==403
        answer=context.request.post(BASE+'/api/answers?mode=exam',headers=headers,data={'run_id':exam['id'],'question_id':first,'selected_ordinal':1,'attempt_id':str(uuid4())})
        assert answer.status==200
        assert 'correct_ordinal' not in answer.json() and 'correct_answer' not in answer.json()
        assert context.request.get(BASE+f"/api/runs/{exam['id']}/questions/{first}/explanation").status==403
        assert context.request.post(BASE+f"/api/exams/{exam['id']}/finish",headers=headers).status==200
        assert context.request.get(BASE+path).status==200
        assert not report['errors']
        report.update(passed=True,exam_gates=True,blocked_question_hidden=True,widths=[320,390,768,1440],chrome=browser.version)
        context.close();browser.close()
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('Application Chrome passed: exact final texts, before-answer and exam gates',flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('target',choices=['manual','application']);a=parser.parse_args()
    manual() if a.target=='manual' else application()
