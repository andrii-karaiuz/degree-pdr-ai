"""Exercise the real offline file in a fresh, isolated Chrome context; no app APIs."""
import csv
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

from playwright.sync_api import sync_playwright
from build_interactive_expert_review import BASE, OUTPUT, DISCUSSED, fingerprints, write_json
from local_postgres import ProjectPostgres

QA = BASE / 'interactive-validation'
DATA = json.loads((OUTPUT / 'questions.json').read_text(encoding='utf8'))


def check():
    checks = {}
    errors, requests = [], []
    with sync_playwright() as w:
        browser = w.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe', headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1000}, offline=True, accept_downloads=True)
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('request', lambda req: requests.append(req.url) if req.url.startswith(('http:', 'https:')) else None)
        page.on('dialog', lambda dialog: dialog.accept())
        page.goto((OUTPUT / 'index.html').as_uri())
        page.wait_for_function('()=>window.PDRReview')
        for start in range(0, len(DATA['questions']), 30):
            result = page.evaluate('''([start,end])=>{
                const qs=PDRReview.dataset.questions, failures=[];
                for(let i=start;i<Math.min(qs.length,end);i++){
                    const q=qs[i],list=document.getElementById('questionSelect');list.value=String(q.id);list.dispatchEvent(new Event('change'));
                    const get=id=>document.getElementById(id);
                    if(get('questionText').textContent!==q.body)failures.push([q.id,'question']);
                    if(get('questionTitle').textContent!=='Запитання № '+q.source_key)failures.push([q.id,'title']);
                    const rows=[...get('options').children];
                    if(rows.length!==q.options.length)failures.push([q.id,'option count']);
                    q.options.forEach((o,j)=>{const r=rows[j];if(r.dataset.correct!==String(o.is_correct)||r.dataset.ordinal!==String(o.ordinal)||r.children[1].firstChild.textContent!==o.body||r.classList.contains('correct')!==o.is_correct)failures.push([q.id,'option/key',j]);});
                    if(q.current.text&&get('currentText').textContent!==q.current.text)failures.push([q.id,'current text']);
                    if(q.current.text&&get('currentStatus').textContent!==(q.current.published?'Опубліковано':'Не опубліковано'))failures.push([q.id,'publication label']);
                    if(q.proposal.text&&get('proposalText').textContent!==q.proposal.text)failures.push([q.id,'proposal text']);
                    if(get('currentText')===get('proposalText'))failures.push([q.id,'separation']);
                    if(get('reason').textContent!==q.reason)failures.push([q.id,'reason']);
                    if(get('images').querySelectorAll('img').length!==q.images.length)failures.push([q.id,'images']);
                    if(q.discussed&&(get('discussed').hidden||!get('discussed').textContent.includes('не знайдено')))failures.push([q.id,'history warning']);
                    if(q.risk&&get('riskDetail').textContent!==q.risk.detail)failures.push([q.id,'risk']);
                }return failures;
            }''', [start, start + 30])
            assert not result, result
            print(f'Cards checked: {min(start+30,468)}/468', flush=True)
        checks['all_468_card_texts_options_keys_drafts_proposals_reasons'] = True
        checks['six_discussed_warnings'] = len(DISCUSSED)
        img_results = page.evaluate('''async()=>Promise.all(PDRReview.dataset.questions.flatMap(q=>q.images.map(async meta=>{const img=new Image();img.src=meta.path;await img.decode();return {path:meta.path,width:img.naturalWidth,height:img.naturalHeight,expectedWidth:meta.width,expectedHeight:meta.height};})))''')
        assert len(img_results) == 83 and all(i['width'] == i['expectedWidth'] and i['height'] == i['expectedHeight'] for i in img_results)
        checks['images_decoded_by_chrome_offline'] = 83
        image_q = next(q for q in DATA['questions'] if q['images'])
        page.select_option('#questionSelect', str(image_q['id']))
        page.locator('.image-button').click()
        page.wait_for_function("()=>document.getElementById('largeImage').naturalWidth>0")
        assert page.locator('#imageDialog').evaluate('(e)=>e.open')
        page.locator('#zoom').evaluate("e=>{e.value='400';e.dispatchEvent(new Event('input'));}")
        assert page.locator('#zoomLabel').inner_text() == '400%'
        dims = page.locator('#largeImage').evaluate('(e)=>({w:e.width,h:e.height,nw:e.naturalWidth,nh:e.naturalHeight})')
        assert abs(dims['w']/dims['h'] - dims['nw']/dims['nh']) < .02
        viewport = page.locator('#imageViewport')
        viewport.evaluate('e=>{e.scrollLeft=0;e.scrollTop=0;}')
        box = viewport.bounding_box()
        page.mouse.move(box['x'] + box['width']*.7, box['y'] + box['height']*.7)
        page.mouse.down()
        page.mouse.move(box['x'] + box['width']*.3, box['y'] + box['height']*.3, steps=10)
        page.mouse.up()
        assert viewport.evaluate('e=>e.scrollLeft>0||e.scrollTop>0')
        page.locator('#fullscreen').click()
        page.wait_for_function('()=>document.fullscreenElement!==null')
        page.screenshot(path=str(QA / 'zoom-400-fullscreen.png'))
        page.locator('#closeImage').click()
        checks['zoom_100_400_fullscreen_pointer_pan_aspect_ratio'] = True
        # Real editable fields, decisions and file downloads.
        final = 'Моє пояснення; "лапки"\nДругий рядок — українською 🛑\n<script>window.injected=true</script>'
        notes = '=SUM(A1:A2)\nМої зауваження; збереження без втрат'
        page.locator('#finalText').fill(final)
        page.locator('#notes').fill(notes)
        page.locator('#approve').click()
        assert page.locator('#approve').get_attribute('aria-pressed') == 'true'
        page.wait_for_timeout(350)
        page.reload()
        assert page.locator('#finalText').input_value() == final and page.locator('#notes').input_value() == notes
        assert page.locator('#questionTitle').inner_text().endswith(image_q['source_key'])
        assert page.locator('#approve').get_attribute('aria-pressed') == 'true'
        assert page.evaluate('window.injected') is None
        checks['autosave_reload_last_question_no_markup_execution'] = True
        with page.expect_download() as download:
            page.locator('#exportJSON').click()
        json_path = QA / 'browser-decisions.json'
        download.value.save_as(json_path)
        exported = json.loads(json_path.read_text(encoding='utf8'))
        encoded = json.dumps(exported['payload'], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        assert hashlib.sha256(encoded.encode()).hexdigest() == exported['sha256']
        assert len(exported['payload']['decisions']) == 468
        with page.expect_download() as download:
            page.locator('#exportCSV').click()
        csv_path = QA / 'browser-decisions.csv'
        download.value.save_as(csv_path)
        csv_rows = list(csv.DictReader(io.StringIO(csv_path.read_text(encoding='utf-8-sig')), delimiter=';'))
        assert len(csv_rows) == 468
        csv_q = next(r for r in csv_rows if int(r['question_id']) == image_q['id'])
        assert csv_q['final_explanation'] == final and csv_q['notes'] == "'" + notes
        checks['json_and_csv_download_468_multiline_formula_protection'] = True
        # Start a separate empty context at the same offline file, then import all decisions.
        target_context = browser.new_context(viewport={'width': 1440, 'height': 1000}, offline=True)
        target = target_context.new_page()
        target.on('dialog', lambda d: d.accept())
        target.goto((OUTPUT / 'index.html').as_uri())
        target.locator('#importFile').set_input_files(json_path)
        target.locator('#mergeImport').click()
        assert target.locator('#finalText').input_value() == final and target.locator('#notes').input_value() == notes
        restored = target.evaluate('PDRReview.export().payload.decisions')
        for old, new in zip(exported['payload']['decisions'], restored):
            assert old == new, old['source_key']
        checks['json_import_exact_all_468_decisions_in_fresh_context'] = True
        # Corruption does not affect the current state.
        damaged = json.loads(json_path.read_text(encoding='utf8'))
        damaged['payload']['decisions'][0]['notes'] += 'пошкодження'
        write_json(QA / 'damaged.json', damaged)
        before = target.evaluate('PDRReview.getState()')
        target.locator('#importFile').set_input_files(QA / 'damaged.json')
        target.wait_for_function("()=>document.getElementById('message').textContent.includes('сума')")
        assert target.evaluate('PDRReview.getState()') == before
        checks['corrupt_json_rejected_without_changing_current_work'] = True
        # Check both explicit conflict choices using an actual edited card.
        target.locator('#notes').fill('Нові локальні зауваження')
        target.locator('#importFile').set_input_files(json_path)
        target.locator('#mergeImport').click()
        assert target.locator('#notes').input_value() == 'Нові локальні зауваження'
        target.locator('#importFile').set_input_files(json_path)
        target.locator('#replaceImport').click()
        assert target.locator('#notes').input_value() == notes
        checks['import_conflicts_preserve_or_explicitly_use_file'] = True
        # Editing a previously approved text removes stale approval.
        target.locator('#finalText').fill(final + '\nПравка')
        assert target.locator('#pending').get_attribute('aria-pressed') == 'true'
        target.locator('#finalText').fill('')
        target.locator('#approve').click()
        assert target.locator('#approve').get_attribute('aria-pressed') != 'true'
        checks['edited_approval_returns_pending_empty_approval_rejected'] = True
        # Filters use actual form controls; no search result silently hides incomplete data.
        target.locator('#search').fill('15:49')
        assert target.locator('#questionTitle').inner_text().endswith('15:49')
        target.locator('#clearFilters').click()
        target.select_option('#issue', 'risk')
        assert target.locator('#questionSelect option').count() == 19
        target.locator('#clearFilters').click()
        target.select_option('#status', 'expert')
        assert target.locator('#questionSelect option').count() >= 467
        target.locator('#clearFilters').click()
        checks['search_and_risk_expert_filters'] = True
        # Responsive layouts and image viewer at all required widths.
        for width in [320, 390, 768, 1440]:
            target.set_viewport_size({'width': width, 'height': 900})
            target.select_option('#questionSelect', str(image_q['id']))
            assert target.evaluate('document.documentElement.scrollWidth<=innerWidth'), width
            target.screenshot(path=str(QA / f'layout-{width}.png'), full_page=True)
            target.locator('.image-button').click()
            target.locator('#zoom').evaluate("e=>{e.value='400';e.dispatchEvent(new Event('input'));}")
            assert target.locator('#zoomLabel').inner_text() == '400%'
            assert target.locator('#closeImage').is_visible()
            target.locator('#closeImage').click()
        checks['responsive_widths_without_page_overflow'] = [320, 390, 768, 1440]
        # Storage blocked on file://: explicit JSON still works.
        blocked_context = browser.new_context(offline=True, accept_downloads=True)
        blocked_context.add_init_script("Storage.prototype.setItem=function(){throw new DOMException('blocked','SecurityError')}")
        blocked = blocked_context.new_page()
        blocked.goto((OUTPUT / 'index.html').as_uri())
        blocked.wait_for_function("()=>document.getElementById('storageStatus').textContent.includes('недоступне')")
        with blocked.expect_download() as d:
            blocked.locator('#exportJSON').click()
        assert d.value.suggested_filename.endswith('.json')
        checks['unavailable_localstorage_explicit_json_works'] = True
        # A damaged previous cache must never be overwritten by viewing or editing.
        broken_context = browser.new_context(offline=True)
        storage_key = 'degree-pdr-offline-review:' + DATA['dataset_id']
        broken_context.add_init_script(f"localStorage.setItem({json.dumps(storage_key)},'BROKEN-CACHE')")
        broken = broken_context.new_page()
        broken.goto((OUTPUT / 'index.html').as_uri())
        broken.locator('#notes').fill('Локальна правка')
        broken.wait_for_timeout(400)
        assert broken.evaluate('(key)=>localStorage.getItem(key)', storage_key) == 'BROKEN-CACHE'
        checks['damaged_existing_browser_cache_preserved'] = True
        # ZIP is portable, not dependent on the source directory or a backend.
        portable = QA / 'portable-copy'
        portable.mkdir(exist_ok=True)
        with zipfile.ZipFile(BASE / 'interactive-review.zip') as z:
            assert z.testzip() is None
            for name in z.namelist():
                assert (portable / name).resolve().is_relative_to(portable.resolve())
            z.extractall(portable)
        portable_page = blocked_context.new_page()
        portable_page.goto((portable / 'interactive-review/index.html').resolve().as_uri())
        assert portable_page.evaluate('PDRReview.dataset.dataset_id') == DATA['dataset_id']
        portable_page.locator('#importFile').set_input_files(json_path)
        portable_page.locator('#mergeImport').click()
        assert portable_page.locator('#notes').input_value() == notes
        portable_page.wait_for_function("()=>[...document.querySelectorAll('#images img')].every(i=>i.complete&&i.naturalWidth>0)")
        checks['portable_zip_extract_open_images_and_import'] = True
        assert not requests, requests
        assert not errors, errors
        checks['http_requests'] = len(requests)
        checks['page_errors'] = len(errors)
        checks['browser_version'] = browser.version
        browser.close()
    # Independent CSV check for every model-test decision, not just the displayed card.
    source = json.loads((QA / 'model-roundtrip.json').read_text(encoding='utf8'))
    rows = list(csv.DictReader(io.StringIO((QA / 'model-roundtrip.csv').read_text(encoding='utf-8-sig')), delimiter=';'))
    assert len(rows) == 468
    for expected, actual in zip(source['payload']['decisions'], rows):
        for key in ['source_key', 'final_explanation', 'notes', 'status']:
            value = expected[key]
            if re.match(r'^[\s]*[=+\-@\t\r]', value):
                value = "'" + value
            assert actual[key] == value, (expected['source_key'], key)
    checks['all_468_csv_values_independently_parsed'] = True
    with ProjectPostgres().connect() as c, c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        after = fingerprints(c)
    before = json.loads((QA / 'database-before.json').read_text(encoding='utf8'))
    assert before == after, 'Protected database data changed'
    checks['database_tables_unchanged'] = len(after)
    write_json(QA / 'browser-checks.json', checks)
    print(json.dumps(checks, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    check()
