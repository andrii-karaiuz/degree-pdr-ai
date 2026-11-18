"""Real local theory flow and independent browser-DOM comparison with Rada HTML."""
import json,re,sys
from urllib.parse import quote
from datetime import datetime,timezone
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
import psycopg
from psycopg.rows import dict_row
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from backend.app.config import Settings
from backend.tests.test_database_api import bank_snapshot
BASE='http://127.0.0.1:5173'

def run():
    out=ROOT/'database/generated/frontend-validation'/('theory-run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True)
    db=psycopg.connect(**Settings().connection_kwargs(),autocommit=True,row_factory=dict_row);before=bank_snapshot(db)
    errors=[];checks=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        context=browser.new_context(viewport={'width':390,'height':844});page=context.new_page()
        page.add_init_script("sessionStorage.setItem('pdr:splash:seen','1');localStorage.setItem('pdr:categories:v1','[\"B\"]')")
        page.on('pageerror',lambda e:errors.append(str(e)))
        def api(path):
            response=page.request.get(BASE+path);assert response.status==200,(path,response.status);return response.json()
        try:
            page.goto(BASE);page.get_by_role('navigation').get_by_role('button',name='Теорія',exact=True).click()
            expect(page.locator('[data-screen="theory-home"]')).to_be_visible()
            page.get_by_role('button',name=re.compile('^Читати ПДР')).click()
            expect(page.locator('.theory-section-row')).to_have_count(34)
            catalogue=api('/api/theory');assert catalogue['revision']['edition_date']=='2026-10-14'
            upper=api('/api/theory/search?q='+quote('ВОДІЇВ'));lower=api('/api/theory/search?q='+quote('водіїв'))
            assert upper['total']==lower['total'] and upper['total']>0
            all_blocks=[];sections={}
            for number in range(1,35):
                document=api(f'/api/theory/sections/{number}');sections[number]=document['section'];all_blocks.extend(document['section']['blocks'])
            # DOMParser is independent of Beautiful Soup used by the importer.
            evidence=page.evaluate('''({html,blocks})=>{
                const source=new DOMParser().parseFromString(html,'text/html');
                const norm=s=>(s||'').replace(/\\s/g,'');
                const first=[...source.querySelectorAll('#article p.rvps7')].find(p=>p.textContent.trim().startsWith('1. ЗАГАЛЬНІ ПОЛОЖЕННЯ'));
                let started=false;const original=[];let headings=0;
                for(const node of first.parentElement.querySelectorAll('p,table')){
                    if(node.parentElement.closest('table'))continue;
                    const text=node.textContent.replace(/\\s+/g,' ').trim();if(!text)continue;
                    if(started&&node.tagName==='TABLE'&&text.startsWith('Додаток 1'))break;
                    if(node.matches('p.rvps7')&&/^\\d{1,2}\\.\\s/.test(text)&&text===text.toUpperCase()){
                        if(!started&&!text.startsWith('1. '))continue;
                        started=true;headings++;continue;
                    }
                    if(started)original.push(norm(text));
                }
                const checked=[],missing=[],mismatches=[];
                for(const b of blocks){
                    if(!b.source_anchor){missing.push(b.locator);continue;}
                    const a=source.querySelector(`a[name="${b.source_anchor}"]`);
                    const node=b.kind==='table'?(a?.closest('table')||a?.parentElement?.querySelector('table')):a?.closest('p');
                    if(!node){missing.push(b.locator);continue;}
                    if(norm(node.textContent)!==norm(b.body))mismatches.push(b.locator);else checked.push(b.locator);
                }
                return {independently_compared:checked.length,source_main_sections:headings,source_main_blocks:original.length,
                    complete_source_order:original.length===blocks.length&&original.every((text,i)=>text===norm(blocks[i].body)),
                    missing_source_anchors:missing,mismatches};
            }''',{'html':(ROOT/'database/generated/theory/rules.html').read_text(encoding='utf8'),'blocks':all_blocks})
            assert not evidence['mismatches'],evidence
            assert not evidence['missing_source_anchors'],evidence
            assert evidence['independently_compared']==1578,evidence
            assert evidence['source_main_sections']==34 and evidence['complete_source_order'],evidence
            (out/'source-text-audit.json').write_text(json.dumps(evidence,indent=2),encoding='utf8')
            checks.append('34_sections_1578_blocks_independently_match_official_DOM_text_including_tables')
            page.locator('.theory-section-row').first.click();expect(page.locator('[data-screen="theory-section"]')).to_be_visible()
            first=sections[1]['blocks'][0]
            page.get_by_role('button',name='Зберегти пункт '+first['locator'],exact=True).click()
            expect(page.get_by_role('button',name='Прибрати закладку '+first['locator'],exact=True)).to_have_attribute('aria-pressed','true')
            page.get_by_role('combobox',name='Розмір шрифту').select_option('24')
            expect(page.locator('.theory-blocks')).to_have_css('font-size','24px')
            point=next(b for b in sections[12]['blocks'] if b['number']=='12.4')
            page.goto(BASE+f"/#theory/section/12/{point['locator']}")
            expect(page.locator(f'#rule-{point["locator"]}')).to_be_visible()
            page.wait_for_timeout(1700)
            state=api('/api/theory/state');assert state['progress']['section_number']==12
            assert len(state['bookmarks'])==1 and state['font_size']==24
            page.get_by_role('button',name='Назад',exact=True).click()
            page.get_by_role('button',name=re.compile('Продовжити читання')).click()
            expect(page.locator('[data-screen="theory-section"]')).to_be_visible()
            assert '#theory/section/12/' in page.url
            page.get_by_role('button',name='Назад',exact=True).click()
            page.get_by_role('textbox',name='Пошук у ПДР').fill('12.4')
            expect(page.locator('.theory-search-row').first).to_contain_text('12.4')
            page.locator('.theory-search-row').first.click();expect(page.locator('[data-screen="theory-section"]')).to_be_visible()
            checks.append('bookmarks_font_search_deep_point_links_and_reading_resume_persist_after_reload')
            for n,groups in [(33,7),(34,2)]:
                page.goto(BASE+f'/#theory/section/{n}');expect(page.locator('.theory-groups a').first).to_be_visible()
                expect(page.locator('nav.theory-groups a')).to_have_count(groups)
                for width in [320,390,1440]:
                    page.set_viewport_size({'width':width,'height':900})
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                page.screenshot(path=str(out/f'section-{n}.png'),full_page=False)
            page.goto(BASE+'/#theory/videos');expect(page.locator('.theory-video-row')).to_have_count(13)
            videos=api('/api/theory/videos');assert len(videos)==13
            # Each view uses only the whitelisted embed ID and server-validated start.
            for v in videos:
                page.goto(BASE+f'/#theory/video/{v["id"]}');expect(page.get_by_role('heading',name=v['title'],exact=True)).to_be_visible()
                expect(page.locator('iframe')).to_have_attribute('src',re.compile('/embed/'+re.escape(v['youtube_id'])+r'\?start=0&'))
                expect(page.get_by_role('link',name=re.compile('Відкрити на YouTube'))).to_have_attribute('href',re.compile(re.escape(v['youtube_id'])))
            first_video=videos[0];page.goto(BASE+f'/#theory/video/{first_video["id"]}/60')
            expect(page.locator('iframe')).to_have_attribute('src',re.compile(r'\?start=60&'))
            expect(page.get_by_role('link',name=re.compile('Відкрити на YouTube'))).to_have_attribute('href',re.compile('&t=60s$'))
            # 60s checks URL transport only. It is never stored as a thematic timestamp.
            assert db.execute('SELECT count(*) n FROM video_segment').fetchone()['n']==0
            page.screenshot(path=str(out/'video-desktop.png'),full_page=False)
            page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.screenshot(path=str(out/'video-mobile.png'),full_page=False)
            checks.append('all_13_video_views_safe_youtube_embeds_external_fallback_and_start_url_without_invented_fragments')
            storage=context.storage_state();reopened=browser.new_context(storage_state=storage);other=reopened.new_page()
            other.goto(BASE+'/#theory/read');expect(other.locator('.theory-section-row')).to_have_count(34)
            persistent=other.request.get(BASE+'/api/theory/state').json();assert persistent['font_size']==24 and len(persistent['bookmarks'])==1
            reopened.close()
            assert before==bank_snapshot(db),'Theory changed bank/source metadata'
            assert not errors,errors
            (out/'report.json').write_text(json.dumps({'checks':checks,'source_audit':evidence,'browser_errors':errors,'confirmed_timestamps':0,'bank_unchanged':True},indent=2),encoding='utf8')
            print(str(out/'report.json'))
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True);raise
        finally:browser.close();db.close()

if __name__=='__main__':run()
