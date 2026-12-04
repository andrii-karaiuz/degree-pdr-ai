"""Exercise grouped explanations in real Chrome against the isolated API only."""
import json
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'database/scripts'))
from author_notes_isolated import DATABASE, connect
from author_note_publication import write

OUT = ROOT / 'database/generated/explanation-layout/20261121'
BASE = 'http://127.0.0.1:5191'
CATEGORIES = ['A', 'A1', 'B', 'B1', 'BE', 'C', 'C1', 'CE', 'C1E', 'D', 'D1', 'DE', 'D1E', 'T']


def expected_groups(payload):
    return len({(r['section_number'], r['edition_date'], r['point_code'] or ('block', r['block_id'])) for r in payload['rules']})


def verify_panel(panel, payload):
    assert 'video_sources' not in payload
    expect(panel.get_by_text('Завантажуємо пояснення…', exact=True)).not_to_be_visible()
    groups = panel.locator('.explanation-rule-group')
    expect(groups).to_have_count(expected_groups(payload))
    assert panel.locator('a[href*="youtube"]').count() == 0
    assert panel.get_by_text('Запитання у відеодобірці', exact=True).count() == 0
    assert all(v['youtube_id'] not in ('-CiGBr0obCI','ALSfH0pr2dI','PgW2PEgoUnA') for v in payload.get('videos',[]))
    assert Counter(panel.locator('blockquote').all_text_contents()) == Counter(r['body'] for r in payload['rules'])
    learner = [paragraph for r in payload['rules'] for paragraph in re.split(r'\n\s*\n', r['application_text']) if paragraph.strip()]
    assert panel.locator('.explanation-rule-fragment p').all_text_contents() == learner
    for group in groups.all():
        assert group.locator(':scope > h3').count() == 1
        footer = group.locator('.explanation-rule-footer')
        assert footer.locator('small').count() == 1
        assert footer.get_by_role('button', name='Перейти до теорії').count() + footer.get_by_role('link', name='Перейти до теорії').count() == 1
    images = payload.get('illustrations', [])
    assert panel.locator('.rule-illustration').count() == len(images)
    assert panel.get_by_role('link', name='Оригінал', exact=True).count() == len(images)
    for img in panel.locator('.rule-illustration img').all():
        img.scroll_into_view_if_needed();img.evaluate('(img)=>img.decode()')
    titles = panel.locator('figcaption strong').all_text_contents()
    assert len(titles) == len(set(titles))
    assert 'Приклад застосування наведеного правила.' not in titles
    if payload.get('author_note'):
        note = panel.get_by_role('complementary', name='Примітка автошколи')
        assert '\n\n'.join(note.locator('p').all_text_contents()) == payload['author_note']['text']
        assert note.locator('a').get_attribute('href') == payload['author_note']['source_url']
    if payload.get('external'):
        paragraphs = [p for p in re.split(r'\n\s*\n', payload['external']['explanation_text']) if p.strip()]
        assert panel.locator(':scope > article').first.locator(':scope > p').all_text_contents()[:len(paragraphs)] == paragraphs


def main():
    folder = OUT / 'browser';folder.mkdir(parents=True, exist_ok=True)
    corpus = json.loads((OUT / 'runtime-explanations.json').read_text(encoding='utf8'))
    by_id = {r['id']: r for r in corpus}
    report = {'passed': False, 'database': DATABASE, 'isolated_profile': True, 'questions': [],
              'widths': [320, 390, 768, 1440], 'production_requests': [], 'errors': []}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe', headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1000})
        context.add_init_script("if(window===window.top)sessionStorage.setItem('pdr:splash:seen','1')")
        def isolate(route):
            target = urlsplit(route.request.url)
            if target.hostname != '127.0.0.1' or target.port != 5191:
                report['production_requests'].append(route.request.url);route.abort()
            else:route.continue_()
        context.route('**/api/**', isolate)
        headers = {'X-CSRF-Token': context.request.get(BASE + '/api/session').json()['csrf_token']}
        changed = context.request.patch(BASE + '/api/me/preferences', headers=headers,
                                        data={'categories': CATEGORIES, 'auto_advance': False, 'color_scheme': 'light'})
        assert changed.ok, changed.text()
        page = context.new_page();expect.set_options(timeout=15000)
        page.on('pageerror', lambda error: report['errors'].append(str(error)))
        last_practice = None
        for key in ['26:10', '4:14', '1:17', '2:20', '8.1:50', '31:4', '12:4', '33:149']:
            page.goto(BASE + '/#question/' + key)
            expect(page.locator('[data-screen="quiz"]')).to_be_visible()
            toggle = page.get_by_role('button', name='Пояснення', exact=True)
            expect(toggle).to_be_disabled();assert page.locator('.question-explanation').count() == 0
            with page.expect_response(lambda response: '/api/answers' in response.url and response.request.method == 'POST'):
                page.locator('.answer-option').first.click()
            expect(toggle).to_be_enabled()
            with page.expect_response(lambda response: response.url.endswith('/explanation')) as returned:toggle.click()
            payload = returned.value.json();last_practice = returned.value.url
            panel = page.locator('.question-explanation');expect(panel).to_be_visible()
            verify_panel(panel, payload)
            if key == '4:14':
                assert panel.get_by_role('heading', name='Відповідно до пункту 4.16 ПДР України', exact=True).count() == 1
                assert panel.locator('.explanation-rule-group').count() == 3
                assert panel.locator('blockquote').count() == 6
                # The shared action must open the true parent block, not the
                # last subpoint. Returning keeps the same answered question.
                first = panel.locator('.explanation-rule-group').first
                first.get_by_role('button', name='Перейти до теорії').click()
                expect(page.get_by_role('button', name='Повернутися до тесту')).to_be_visible()
                assert page.evaluate('location.hash') == '#theory/section/4/n267'
                page.get_by_role('button', name='Повернутися до тесту').click()
                expect(page.locator('[data-screen="quiz"]')).to_be_visible()
                toggle = page.get_by_role('button', name='Пояснення', exact=True)
                if page.locator('.question-explanation').count() == 0:toggle.click()
                expect(panel).to_be_visible();verify_panel(panel, payload)
            for width in report['widths']:
                page.set_viewport_size({'width': width, 'height': 1000})
                panel.scroll_into_view_if_needed()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'), (key, width)
                page.screenshot(path=str(folder / (key.replace(':', '-') + '-' + str(width) + '.png')), full_page=True)
            if key == '4:14':
                page.set_viewport_size({'width': 390, 'height': 900})
                panel.get_by_role('button', name=re.compile('Збільшити:')).first.click()
                dialog = page.get_by_role('dialog');expect(dialog).to_be_visible()
                for _ in range(6):dialog.get_by_role('button', name='Збільшити ілюстрацію', exact=True).click()
                expect(dialog.get_by_role('button', name='Скинути масштаб')).to_have_text('400%')
                frame = dialog.locator('.illustration-viewport');box = frame.bounding_box();assert box
                page.mouse.move(box['x'] + box['width'] * .7, box['y'] + box['height'] * .5)
                page.mouse.down();page.mouse.move(box['x'] + box['width'] * .3, box['y'] + box['height'] * .5, steps=8);page.mouse.up()
                assert frame.evaluate('(el)=>el.scrollLeft') > 0
                page.screenshot(path=str(folder / '4-14-zoom-400.png'))
                dialog.get_by_role('button', name='Закрити ілюстрацію').click()
                assert panel.locator('.rule-illustration').count() == len(payload['illustrations'])
                report['zoom_400_pan_and_modal'] = True
            report['questions'].append({'source_key': key, 'quotes': len(payload['rules']),
                                        'groups': expected_groups(payload), 'images': len(payload.get('illustrations', [])),
                                        'note_retained': bool(payload.get('author_note'))})

        # Real completed-exam review uses the same panel. Select a question
        # already present in a genuine isolated exam, never alter its bank key.
        exam = context.request.post(BASE + '/api/exams', headers=headers,
                                    data={'request_id': str(uuid4()), 'category': 'B'})
        assert exam.ok, exam.text();exam_data = exam.json()
        choices = [q for q in exam_data['questions'] if len(by_id[q['id']]['payload']['rules']) > expected_groups(by_id[q['id']]['payload'])]
        assert choices, 'Isolated exam sample has no multi-fragment point'
        selected = max(choices, key=lambda q: len(by_id[q['id']]['payload']['rules']))
        assert context.request.get(last_practice).status == 403
        assert context.request.get(BASE + f"/api/runs/{exam_data['id']}/questions/{selected['id']}/explanation").status == 403
        with connect() as c:
            correct = c.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct', (selected['id'],)).fetchone()['ordinal']
        wrong = next(o['ordinal'] for o in selected['options'] if o['ordinal'] != correct)
        answer = context.request.post(BASE + '/api/answers?mode=exam&categories=B', headers=headers, data={
            'run_id': exam_data['id'], 'attempt_id': str(uuid4()), 'question_id': selected['id'], 'selected_ordinal': wrong})
        assert answer.ok, answer.text()
        assert answer.json().get('correct_ordinal') is None, 'Active exam revealed its key'
        ended = context.request.post(BASE + '/api/exams/' + exam_data['id'] + '/finish', headers=headers)
        assert ended.ok, ended.text()
        assert next(a for a in ended.json()['answers'] if a['question_id'] == selected['id'])['is_correct'] is False
        page.goto(BASE);page.get_by_role('button', name='Іспит', exact=True).click()
        expect(page.locator('.exam-history .topic-row').first).to_be_visible()
        page.locator('.exam-history .topic-row').first.click()
        expect(page.locator('[data-screen="exam-results"]')).to_be_visible()
        page.locator('.exam-review summary').first.click()
        with page.expect_response(lambda response: response.url.endswith('/explanation')) as returned:
            page.get_by_role('button', name='Пояснення', exact=True).click()
        panel = page.locator('.question-explanation');expect(panel).to_be_visible();verify_panel(panel, returned.value.json())
        report['completed_exam'] = {'source_key': selected['source_key'], 'grouped': True, 'active_exam_gates': True}
        lectures=context.request.get(BASE+'/api/theory/videos').json()
        assert len(lectures)==13
        for lecture in lectures[:11]:
            detail=context.request.get(BASE+f"/api/theory/videos/{lecture['id']}")
            assert detail.ok,detail.text()
            assert detail.json()['chapters'] and detail.json()['theory_topics']
        report['theory_lectures_1_11_intact']=True
        assert not report['errors'] and not report['production_requests'], report
        report.update(passed=True, chrome=browser.version, parent_theory_link=True)
        context.close();browser.close()
    write(folder / 'results.json', report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':main()
