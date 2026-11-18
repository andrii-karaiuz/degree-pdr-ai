"""Offline Chrome verification, isolated browser decisions only; no DB access."""
import json,subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2];UI=ROOT/'database/review-ui/ranking-selection'
OUT=ROOT/'database/generated/hardest-questions/PgW2PEgoUnA'


def main():
    fixture=OUT/'synthetic-old-editor-decisions.json'
    node=ROOT/'database/generated/frontend-tools/node-v24.22.3-win-x64/node.exe'
    code="""const fs=require('fs'),M=require('./database/review-ui/ranking-model.js'),H=require('./database/review-ui/model.js');
    const bank=JSON.parse(fs.readFileSync(process.argv[1],'utf8')),text=fs.readFileSync(process.argv[2],'utf8');
    const state=M.resolve(bank,M.parse(text,'screenshot-candidates.json'),{name:'screenshot-candidates.json',sha256:H.sha256(text)});
    M.decide(bank,state,state.candidates[0].id,'author');fs.writeFileSync(process.argv[3],JSON.stringify(M.envelope(bank,state)));"""
    subprocess.run([str(node),'-e',code,str(UI/'bank.json'),str(UI/'screenshot-candidates.json'),str(fixture)],cwd=ROOT,check=True)
    report={'passed':False,'network_requests':[],'errors':[],'widths':[320,390,768,1440]}
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        c=b.new_context(accept_downloads=True)
        c.route('http://**',lambda r:(report['network_requests'].append(r.request.url),r.abort()))
        c.route('https://**',lambda r:(report['network_requests'].append(r.request.url),r.abort()))
        page=c.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
        page.on('dialog',lambda d:d.accept())
        page.goto((UI/'index.html').as_uri());expect(page.locator('#questionSelect option')).to_have_count(172)
        assert page.evaluate('Object.values(RankingEditor.getState().decisions).every(d=>d.decision==="unreviewed")')
        ids=page.evaluate('RankingEditor.getState().candidates.map(c=>c.question_id)');assert len(ids)==len(set(ids))==172
        assert page.evaluate('RankingEditor.getState().candidates.every(c=>!RankingEditor.bank.questions.find(q=>q.id===c.question_id).existing_main)')
        # A prior 106-candidate export must not replace the expanded queue.
        page.set_input_files('#decisionFile',str(fixture));expect(page.locator('#questionSelect option')).to_have_count(172)
        expect(page.locator('#counts')).to_contain_text('За версією автошколи: 1 / 100')
        page.reload();expect(page.locator('#counts')).to_contain_text('За версією автошколи: 1 / 100')
        page.goto((UI/'index.html').as_uri()+'#video/PgW2PEgoUnA')
        expect(page.locator('#questionSelect option')).to_have_count(76)
        bank=json.loads((UI/'bank.json').read_text(encoding='utf8'));by={q['id']:q for q in bank['questions']}
        for cid in page.locator('#questionSelect option').evaluate_all('(opts)=>opts.map(o=>o.value)'):
            q=by[int(cid)];page.select_option('#questionSelect',cid)
            expect(page.locator('#body')).to_have_text(q['body']);expect(page.locator('#options li')).to_have_count(len(q['options']))
            correct=next(o for o in q['options'] if o['is_correct']);expect(page.locator('#key')).to_contain_text(f'№{correct["ordinal"]}')
            assert page.locator('#explanation').inner_text().strip()==q['explanation'].strip()
            for image in page.locator('#images img').all():image.evaluate('(im)=>im.decode()')
        page.select_option('#questionSelect','1042');expect(page.locator('#mappingNote')).to_contain_text('30:13, 56:21')
        page.locator('#sources').evaluate('(el)=>el.closest("details").open=true')
        expect(page.locator('#sources a[href*="PgW2PEgoUnA"]')).to_have_count(2)
        for width in report['widths']:
            page.set_viewport_size({'width':width,'height':900});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            page.screenshot(path=str(OUT/f'editor-{width}.png'))
        image_id=next(cid for cid in ids if by[cid]['images'] and page.evaluate('(id)=>RankingEditor.getState().candidates.find(q=>q.question_id===id).sources.some(s=>s.youtube_id==="PgW2PEgoUnA")',cid))
        page.select_option('#questionSelect',str(image_id))
        page.locator('#card').scroll_into_view_if_needed()
        page.screenshot(path=str(OUT/'question-mobile.png'))
        page.locator('#images img').first.click();expect(page.locator('#imageDialog')).to_be_visible()
        page.locator('#zoom').fill('400');expect(page.locator('#zoomLabel')).to_have_text('400%')
        page.locator('#closeImage').click();expect(page.locator('#imageDialog')).not_to_be_visible()
        page.goto((UI/'video-PgW2PEgoUnA-report.html').as_uri());expect(page.locator('article')).to_have_count(100)
        report.update(passed=True,queue_unique_ids=172,video_candidates_including_two_alternatives=76,
            old_json_preserved=True,image_zoom_400=True,approved_automatically=0,chrome=b.version)
        assert not report['errors'] and not report['network_requests'],report
        c.close();b.close()
    (OUT/'browser-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
