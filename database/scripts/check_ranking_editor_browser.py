"""Chrome file:// editorial review, using clearly synthetic candidate files only."""
import json,sys
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]
FOLDER=ROOT/'database/generated/ranking-editor-tests'
HTML=ROOT/'database/review-ui/ranking-selection/index.html'


def main():
    FOLDER.mkdir(parents=True,exist_ok=True)
    bank=json.loads((HTML.parent/'bank.json').read_text(encoding='utf8'))
    eligible=[q for q in bank['questions'] if not q['existing_main']]
    # The fixture remains under generated/ and is never the real editor input.
    candidates=eligible[:bank['required_main']+2]
    picture=next(q for q in eligible if q['images'])
    if picture not in candidates:candidates.append(picture)
    keys=[q['source_key'] for q in candidates]
    seed=next(q for q in bank['questions'] if q['existing_main'])
    fixture=FOLDER/'synthetic-candidates.json'
    fixture.write_text(json.dumps([{'source_key':key} for key in keys]+[{'source_key':keys[0]},
        {'source_key':seed['source_key']},{'source_key':'999:999'},{'body':'Incomplete synthetic record'}]),encoding='utf8')
    report={'passed':False,'network_requests':[],'errors':[],'widths':[320,390,768,1440]}
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        c=b.new_context(accept_downloads=True);c.route('http://**',lambda r:(report['network_requests'].append(r.request.url),r.abort()))
        c.route('https://**',lambda r:(report['network_requests'].append(r.request.url),r.abort()))
        page=c.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
        page.on('dialog',lambda d:d.accept())
        page.goto(HTML.as_uri())
        preload=HTML.parent/'screenshot-candidates.json'
        if preload.is_file():
            expect(page.locator('#questionSelect option')).to_have_count(106)
            assert page.evaluate('Object.values(RankingEditor.getState().decisions).every(d=>d.decision==="unreviewed")')
        else:
            expect(page.locator('#empty')).to_contain_text('ще не надано')
            assert page.evaluate('RankingEditor.getState().candidates.length')==0
        page.set_input_files('#candidateFile',str(fixture))
        expect(page.locator('#questionSelect option')).to_have_count(len(candidates))
        assert page.evaluate('RankingEditor.getState().issues.length')==2
        assert page.evaluate('RankingEditor.getState().excluded.length')==1
        for q in candidates:
            page.select_option('#questionSelect',str(q['id']))
            expect(page.locator('#body')).to_have_text(q['body'])
            assert page.locator('#options li').count()==len(q['options'])
            assert page.locator('#explanation').inner_text().strip()
            for im in page.locator('#images img').all():im.evaluate('(im)=>im.decode()')
        for q in candidates[:bank['required_main']]:
            page.select_option('#questionSelect',str(q['id']));page.locator('[data-decision=main]').click()
        page.select_option('#questionSelect',str(candidates[bank['required_main']]['id']))
        expect(page.locator('[data-decision=main]')).to_be_disabled()
        page.locator('[data-decision=author]').click()
        page.select_option('#questionSelect',str(candidates[bank['required_main']+1]['id']))
        page.locator('[data-decision=rejected]').click()
        page.reload();expect(page.locator('#counts')).to_contain_text(f"До основних: {bank['required_main']} / {bank['required_main']}")
        expect(page.locator('#counts')).to_contain_text('За версією автошколи: 1 / 100')
        page.fill('#search',candidates[0]['source_key'].replace(':','. '));expect(page.locator('#questionSelect option')).to_have_count(1)
        page.fill('#search','');page.select_option('#filter','author');expect(page.locator('#questionSelect option')).to_have_count(1)
        page.select_option('#filter','all')
        for button,name in [('draft','decisions.json'),('approved','approved.json')]:
            with page.expect_download() as d:page.click('#'+button)
            d.value.save_as(FOLDER/('synthetic-'+name))
        approved=json.loads((FOLDER/'synthetic-approved.json').read_text(encoding='utf8'))
        assert len(approved['payload']['candidates'])==bank['required_main']+1
        assert all(d['decision'] in ('main','author') for d in approved['payload']['decisions'])
        page.set_input_files('#decisionFile',str(FOLDER/'synthetic-decisions.json'))
        # Imported copy is identical; accept the explicit replacement confirmation.
        page.select_option('#questionSelect',str(picture['id']))
        for width in report['widths']:
            page.set_viewport_size({'width':width,'height':900})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            page.locator('#images img').first.click();expect(page.locator('#imageDialog')).to_be_visible()
            page.locator('#zoom').evaluate('(el)=>{el.value=400;el.dispatchEvent(new Event("input",{bubbles:true}))}')
            expect(page.locator('#zoomLabel')).to_have_text('400%')
            page.locator('.zoom-view').evaluate('(el)=>{el.scrollLeft=80;el.scrollTop=30}')
            assert page.locator('.zoom-view').evaluate('el=>el.scrollLeft')>0
            page.click('#closeImage');page.screenshot(path=str(FOLDER/f'editor-{width}.png'),full_page=True)
        report.update(passed=True,candidate_fixture_count=len(candidates),main_cap=bank['required_main'],autopersist=True,
            image_zoom=400,original_key_display=True,approved_export_excludes_rejected=True,chrome=b.version)
        assert not report['errors'] and not report['network_requests']
        c.close();b.close()
    (FOLDER/'browser-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
