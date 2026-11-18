"""Separate-screen navigation, real counts, retained controls and responsive layout."""
import json,re,sys
from datetime import datetime,timezone
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from backend.app.config import Settings
from backend.tests.test_database_api import snapshot
MUTABLE={'anonymous_profile','learning_run','learning_run_question','learning_attempt','learning_bookmark','exam_attempt','regulation_bookmark','regulation_progress','regulation_preference'}
def bank_snapshot(conn):return {k:v for k,v in snapshot(conn).items() if k not in MUTABLE}


def run():
    out=ROOT/'database/generated/frontend-validation'/('navigation-run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'));out.mkdir(parents=True,exist_ok=False)
    db=psycopg.connect(**Settings().connection_kwargs(),row_factory=dict_row,autocommit=True);before=bank_snapshot(db);checks=[];errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        page=browser.new_page(viewport={'width':390,'height':844});page.on('pageerror',lambda e:errors.append(str(e)))
        def screen(name):
            expect(page.locator('[data-screen]')).to_have_count(1)
            expect(page.locator(f'[data-screen="{name}"]')).to_be_visible()
            assert page.evaluate('scrollY')==0
        def row(code):return page.locator('.topic-row').filter(has=page.locator('.topic-code',has_text=re.compile('^'+re.escape(code)+r'\.$')))
        try:
            page.goto('http://127.0.0.1:5173/');expect(page.locator('.splash-screen')).to_have_count(0)
            page.get_by_role('button',name='За темами',exact=True).click();screen('category-required')
            expect(page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True)).to_have_count(0)
            page.get_by_role('button',name='Назад',exact=True).click();expect(page.locator('.format-list')).to_be_visible()
            page.get_by_role('button',name='За темами',exact=True).click();page.get_by_role('button',name='Перейти до вибору категорії',exact=True).click()
            expect(page.get_by_role('heading',name='Вибір категорії',exact=True)).to_be_visible()
            page.get_by_role('checkbox',name='Обрати всі категорії',exact=True).click();page.get_by_role('button',name='Зберегти вибір',exact=True).click()
            expect(page.locator('.topic-row')).to_have_count(72);screen('topics')
            expect(page.get_by_role('progressbar')).to_have_count(72);expect(page.get_by_text('100%',exact=True)).to_have_count(0)
            assert sum(int(t) for t in page.locator('.topic-count').all_text_contents() for t in [re.match(r'\d+',t)[0]])==2332
            checks.append('category_gate_and_all_65_topics_on_a_single_separate_screen')

            # Selecting a lower row after scrolling must reset the next screen.
            row('63').scroll_into_view_if_needed();assert page.evaluate('scrollY')>0;row('63').click();screen('settings')
            page.get_by_role('button',name='Назад',exact=True).click();screen('topics')
            row('29').click();screen('settings')
            expect(page.get_by_role('slider')).to_have_attribute('max','1')
            page.get_by_role('button',name='20',exact=True).click();expect(page.get_by_role('slider')).to_have_value('1')
            for label in ['Мої помилки','Нові (ще не пройдені)','Правильно пройдені']:
                expect(page.get_by_role('radio',name=re.compile(re.escape(label)))).to_be_enabled()
            expect(page.get_by_role('radio',name='Усі',exact=True)).to_be_checked()
            page.get_by_role('button',name='Назад',exact=True).click();row('29').click();expect(page.get_by_role('slider')).to_have_value('1')
            checks.append('scroll_reset_history_filters_enabled_and_short_topic_quantity_clamped')

            page.get_by_role('button',name='Назад',exact=True).click();row('1').click();screen('settings')
            for width in [320,390,768,1440]:
                page.set_viewport_size({'width':width,'height':900})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                expect(page.locator('.topic-list')).to_have_count(0)
                expect(page.locator('.start-panel')).to_have_count(0)
                page.screenshot(path=str(out/f'settings-{width}.png'),full_page=True)
            slider=page.get_by_role('slider');slider.fill('2');expect(slider).to_have_value('2')
            page.get_by_role('button',name='Назад',exact=True).click();screen('topics');row('1').click();expect(page.get_by_role('slider')).to_have_value('2')
            page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click();expect(page.locator('#question-title')).to_be_visible();screen('quiz')
            expect(page.get_by_role('progressbar')).to_have_attribute('aria-valuemax','2')
            expect(page.get_by_role('slider')).to_have_count(0);expect(page.locator('.topic-list')).to_have_count(0)
            page.wait_for_function("[...document.querySelectorAll('.question-images img')].every(i=>i.complete&&i.naturalWidth>0)")
            expect(page.locator('.question-images img').first).to_be_visible()
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as first:
                page.locator('.answer-option').first.click()
            first_answer=first.value.json();expect(page.locator('.answer-feedback')).to_be_visible()
            page.get_by_role('button',name='Далі',exact=True).click()
            page.wait_for_function("[...document.querySelectorAll('.question-images img')].every(i=>i.complete&&i.naturalWidth>0)")
            expect(page.locator('.answer-option').first).to_be_enabled()
            with page.expect_response(lambda r:'/api/answers' in r.url and r.request.method=='POST') as second:
                page.locator('.answer-option').first.click()
            second_answer=second.value.json();expect(page.locator('.answer-feedback')).to_be_visible()
            page.get_by_role('button',name='Далі',exact=True).click();screen('results')
            expected_percent=round((int(first_answer['is_correct'])+int(second_answer['is_correct']))/2*100)
            expect(page.locator('.result-ring strong')).to_have_text(str(expected_percent)+'%')
            page.get_by_role('button',name='Назад',exact=True).click();screen('settings');expect(page.get_by_role('slider')).to_have_value('2')
            checks.append('320_to_1440_separate_screens_custom_quantity_real_images_answers_results_and_back')

            page.get_by_role('button',name='Назад',exact=True).click();row('33').click();page.get_by_role('button',name='Усі',exact=True).click()
            expect(page.get_by_role('slider')).to_have_value('357');page.get_by_role('button',name='ПОЧАТИ ТЕСТ',exact=True).click()
            expect(page.get_by_role('progressbar')).to_have_attribute('aria-valuemax','357');screen('quiz')
            page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Продовжити тест',exact=True).click();screen('quiz')
            page.get_by_role('button',name='Назад',exact=True).click();page.get_by_role('button',name='Вийти',exact=True).click();screen('topics');row('33').click();screen('settings');expect(page.get_by_role('slider')).to_have_value('357')
            page.get_by_role('button',name='Назад',exact=True).click();screen('topics');page.set_viewport_size({'width':390,'height':844});page.screenshot(path=str(out/'topics-mobile.png'))
            checks.append('all_357_questions_page_loading_and_back_confirmation_preserve_settings')
            assert not errors,errors
        except Exception:
            page.screenshot(path=str(out/'failure.png'),full_page=True);raise
        finally:browser.close()
    after=bank_snapshot(db);db.close();assert before==after
    (out/'report.json').write_text(json.dumps({'checks':checks,'browser_errors':errors,'bank_unchanged':True,'viewports':[320,390,768,1440]},ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'report':str(out/'report.json'),'checks':checks},indent=2))


if __name__=='__main__':run()
