"""Read the real live ranking; never seed a public ranking for a browser test."""
import json
from datetime import datetime,timezone
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2]


def run():
    out=ROOT/'database/generated/frontend-validation'/('difficulty-run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True,exist_ok=False)
    errors=[];checks=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        page=browser.new_page(viewport={'width':390,'height':844})
        page.add_init_script("localStorage.setItem('pdr:categories:v1','[\"B\"]');sessionStorage.setItem('pdr:splash:seen','1')")
        page.on('pageerror',lambda e:errors.append(str(e)))
        try:
            page.goto('http://127.0.0.1:5173/');page.get_by_role('button',name='Найпоширеніші помилки',exact=True).click()
            expect(page.locator('[data-screen="difficult"]')).to_be_visible();expect(page.locator('.collection-heading')).to_be_visible()
            response=page.request.get('http://127.0.0.1:5173/api/difficult-questions?categories=B');assert response.status==200;data=response.json()
            assert data['source']=='local_learner_history' and data['method']=='first_answer_error_rate'
            assert 0<=data['total']<=100 and data['total']==len(data['items']);assert 'correct_ordinal' not in response.text() and 'profile_id' not in response.text()
            if not data['items']:
                expect(page.get_by_role('heading',name='Недостатньо даних для рейтингу',exact=True)).to_be_visible()
                expect(page.get_by_role('button',name='Пройти всі',exact=True)).to_be_disabled();assert data['status']=='insufficient_data'
            else:
                expect(page.locator('.collection-question')).to_have_count(data['total']);expect(page.get_by_role('button',name='Пройти всі',exact=True)).to_be_enabled()
                assert all(q['ranking']['learner_profiles']>=5 and q['ranking']['first_errors']>0 for q in data['items'])
            for width in [320,390,1440]:
                page.set_viewport_size({'width':width,'height':900});page.evaluate('scrollTo(0,0)');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                page.screenshot(path=str(out/f'ranking-{width}.png'))
            checks.append('own_ranking_real_api_minimum_sample_no_answer_leaks_and_responsive_empty_or_ready_state')
            page.get_by_role('button',name='Змінити категорії',exact=True).click();page.get_by_role('checkbox',name='Категорія A',exact=True).check();page.get_by_role('button',name='Зберегти вибір',exact=True).click()
            expect(page.locator('[data-screen="difficult"]')).to_be_visible();expect(page.locator('.collection-heading')).to_be_visible()
            expect(page.get_by_text('Категорії: A, B',exact=True)).to_be_visible()
            multi=page.request.get('http://127.0.0.1:5173/api/difficult-questions?categories=A&categories=B').json()
            assert len({q['id'] for q in multi['items']})==len(multi['items'])
            page.get_by_role('button',name='На головний екран «Тести»',exact=True).click();expect(page.locator('.format-list')).to_be_visible()
            checks.append('category_gate_union_and_header_navigation_preserve_the_existing_shell')
            assert not errors,errors
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True);raise
        finally:browser.close()
    report={'checks':checks,'browser_errors':errors,'live_B_ranking_count':data['total'],'live_A_B_ranking_count':multi['total'],'synthetic_data_seeded':False}
    (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps({'report':str(out/'report.json'),**report},indent=2))


if __name__=='__main__':run()
