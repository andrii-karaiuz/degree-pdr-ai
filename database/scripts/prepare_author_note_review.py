"""Build the offline author-note review from an existing READ ONLY snapshot.

No database connection, publication, key correction or runtime code changes.
Existing decisions live in a separate browser namespace and exported envelopes.
"""
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'database/generated/author-note-review/20261121'
UI = ROOT / 'database/review-ui/author-notes'
SOURCES = WORK / 'sources'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


URLS = {
    'pdr': ('ПДР України, редакція від 14.10.2026', 'https://zakon.rada.gov.ua/laws/show/1306-2001-%D0%BF/print', 'pdr.html'),
    'hours': ('Положення №340, редакція від 26.07.2026', 'https://zakon.rada.gov.ua/laws/show/z0811-10/print', 'hours.html'),
    'transport': ('Закон «Про автомобільний транспорт», редакція від 19.04.2026', 'https://zakon.rada.gov.ua/laws/show/2344-14/print', 'transport.html'),
    'bus': ('Правила №176, редакція від 15.07.2026', 'https://zakon.rada.gov.ua/laws/show/176-97-%D0%BF/print', 'bus.html'),
    'amendment': ('Закон №1231-IX: зміни до статей 122-4 і 266 КУпАП', 'https://zakon.rada.gov.ua/laws/show/1231-20/print', 'amendment1231.html'),
    'control': ('Порядок №137, редакція від 01.05.2026', 'https://zakon.rada.gov.ua/laws/show/137-2012-%D0%BF/print', 'technical-control.html'),
    'bleeding': ('МОЗ №441, порядок при масивній зовнішній кровотечі', 'https://moz.gov.ua/uploads/8/40962-dn_441_09032022_dod4.pdf', None),
    'cardiac': ('МОЗ №441, порядок при підозрі на гострий інфаркт міокарда', 'https://moz.gov.ua/uploads/8/40957-dn_441_09032022_dod6.pdf', 'cardiac.pdf'),
    'cardiac_guidance': ('МОЗ: як розпізнати інфаркт і що робити до приїзду екстреної допомоги', 'https://moz.gov.ua/uk/yak-rozpiznati-infarkt-i-sho-robiti-do-priyizdu-ekstrenoyi-dopomogi', None),
    'poison': ('Poison Control: First aid guidelines — swallowed poisons', 'https://www.poison.org/first-aid-for-poisonings', None),
    'lubrication': ('ВНТУ: двигун, системи охолодження і мащення', 'https://web.posibnyky.vntu.edu.ua/fmbt/avto3_zelinskij_metodvkaz_labrob_avtomob1/p2.html', 'lubrication.html'),
    'sidecar': ('Motorcycle Safety Foundation, Motorcycle Operator Manual, фізичні с. 50–51', 'https://msf-usa.org/wp-content/uploads/2023/02/motorcycle-operator-manual.pdf#page=50', None),
    'coolant': ('Ford Owner’s Manual: Engine Coolant Check', 'https://www.fordservicecontent.com/Ford_Content/vdirsnet/OwnerManual/Home/Content?ProcUid=G1873566&Uid=G1873565&buildtype=web&countryCode=USA&div=f&languageCode=en&moidRef=G539654&userMarket=USA&vFilteringEnabled=False&variantid=6152', None),
}

# Summaries are our own words. Source excerpts are verified separately and kept
# small; no third-party explanation or normative wording is invented.
BASES = {
    'pedestrian': ('test_inaccuracy', 'Пункти 4.13, 4.16 і 18.1', 'Пішоходи мають загальну перевагу на позначеному переході, але повинні виконати спеціальну вимогу п. 4.13 при наближенні транспортного засобу з визначеними сигналами.', ['pdr']),
    'speed': ('test_inaccuracy', 'Пункт 12.6 «ґ»; знак 5.3', '110 км/год пов’язані з окремими проїзними частинами, відокремленими розділювальною смугою. Сам знак 5.3 не встановлює цю будову дороги; для іншої позаміської дороги в наведеному випадку загальна межа — 90 км/год.', ['pdr']),
    'intersection': ('test_inaccuracy', 'Пункт 16.1', 'Регулювальник може визначати черговість проїзду незалежно від стану світлофора. Умова про вимкнений або миготливий світлофор потребує відсутності регулювальника.', ['pdr']),
    'lights': ('outdated_rule', 'Пункт 9.8, зокрема позаміський рух і підпункт «в»', 'Позаміська вимога ДХВ, а за їх конструктивної відсутності — ближнього світла, діє цілий рік. Окремо ближнє світло потрібне під час перевезення організованих груп дітей.', ['pdr']),
    'cargo_experience': ('test_inaccuracy', 'Пункт 21.5', 'Для перевезення до восьми пасажирів у пристосованій вантажівці пункт вимагає стаж більше трьох років і належну категорію, а не просто досягнення рівно трьох років.', ['pdr']),
    'children_experience': ('test_inaccuracy', 'Пункт 21.3, абзац про стаж водія', 'Водій автобуса з організованою групою дітей повинен мати стаж не менше 5 років і посвідчення категорії D.', ['pdr']),
    'width': ('test_inaccuracy', 'Пункти 22.4–22.5', 'Гранична загальна ширина та виступ вантажу відносно автомобіля — різні величини. Позначення бокового виступу понад установлену межу не замінює перевірки загального габариту.', ['pdr']),
    'length': ('outdated_rule', 'Пункт 22.5, таблиця зовнішніх габаритів', 'Довжина: вантажний автомобіль — 12 м, автопоїзд — 22 м, тягач із напівпричепом — 18,75 м, маршрутний транспортний засіб — 18,75 м.', ['pdr']),
    'children': ('outdated_rule', 'Пункт 21.11 «б»', 'Чинна норма використовує зріст менше 150 см, утримуючі системи та визначені винятки, у тому числі для зазначених автобусних перевезень. Старий самостійний критерій віку до 12 років не відтворює цієї норми.', ['pdr']),
    'chocks': ('test_inaccuracy', 'Пункт 31.4.7 «є»', 'Щонайменше два противідкотні упори обов’язкові для автобусів понад 5 т і вантажних автомобілів понад 3,5 т.', ['pdr']),
    'tires_chocks': ('test_inaccuracy', 'Пункти 31.4.5 «д», «е» та 31.4.7 «є»', 'Для відновлених шин мають значення вісь, клас ремонту та міжміське перевезення; обов’язкові упори для автобусів мають поріг понад 5 т.', ['pdr']),
    'technical_control': ('outdated_rule', 'Порядок №137, визначення протоколу перевірки технічного стану; п. 31.3 ПДР', 'Позитивний результат обов’язкового технічного контролю підтверджується протоколом, зокрема електронним, за чинною процедурою.', ['control', 'pdr']),
    'leaving_crash': ('outdated_rule', 'Стаття 122-4 КУпАП у змінах Законом №1231-IX', 'Зміни передбачають штраф, позбавлення права керування або адміністративний арешт. Громадські роботи зі старого варіанта не входять до цього переліку.', ['amendment']),
    'intoxication': ('outdated_rule', 'Закон №1231-IX, зміна частини другої ст. 266 КУпАП', 'Поліцейський застосовує відеозапис огляду; двоє свідків передбачені при неможливості застосувати його. Правила поліцейського та медичного огляду не тотожні.', ['amendment']),
    'weekly': ('outdated_rule', 'Розділ III, п. 2 Положення №340', 'Звичайний щотижневий час керування — до 56 годин; вимоги робочого часу та відпочинку виконуються окремо.', ['hours']),
    'daily': ('outdated_rule', 'Розділ III, п. 1 Положення №340', 'Звичайне щоденне керування — до 9 годин; до 10 годин допускається двічі на тиждень. Окремо перевіряються спеціальні умови конкретного перевезення.', ['hours']),
    'daily_rest': ('outdated_rule', 'Визначення щоденного відпочинку та розділ V Положення №340', 'Звичайний щоденний відпочинок — не менше 11 годин; дозволений скорочений — не менше 9 годин, за встановлених умов та обмежень.', ['hours']),
    'crew_rest': ('outdated_rule', 'Розділ V, п. 5 Положення №340', 'Кожен водій екіпажу отримує щонайменше 9 годин нового щоденного відпочинку протягом 30 годин після попереднього щоденного або щотижневого відпочинку.', ['hours']),
    'break': ('outdated_rule', 'Розділ IV, п. 1 Положення №340', 'Загальний режим: після 4 годин 30 хвилин керування — безперервна перерва не менше 45 хвилин, якщо не починається щоденний або щотижневий відпочинок; спеціальні режими мають додаткові правила.', ['hours']),
    'two_weeks': ('test_inaccuracy', 'Розділ III, п. 5 Положення №340; застосовні міжнародні правила', '90 годин за будь-які два послідовні тижні — межа керування, а не загального робочого часу.', ['hours']),
    'weekly_work': ('test_inaccuracy', 'Розділи II та III Положення №340', '56 годин — звичайна тижнева межа керування. Інша робота та загальний робочий час регулюються окремо.', ['hours']),
    'international': ('outdated_rule', 'Стаття 53 Закону «Про автомобільний транспорт»', 'Колишню частину другу статті 53 з вимогою попереднього трирічного досвіду перевізника виключено Законом №4337-IX.', ['transport']),
    'route': ('test_inaccuracy', 'Стаття 35 Закону «Про автомобільний транспорт»', 'На автобусний маршрут протяжністю понад 500 км у рейс направляють двох водіїв. Рівно 500 км не перевищує цього порога.', ['transport']),
    'unaccompanied_children': ('outdated_rule', 'Пункт 43 Правил №176', 'Загальна межа міжміського перевезення дітей без дорослого супроводу — до 14 років; пункт містить визначені винятки для сільських шкільних і регулярних спеціальних перевезень.', ['bus']),
    'bleeding': ('test_inaccuracy', 'МОЗ №441, порядок при масивній зовнішній кровотечі, п. 4', 'Алгоритм розрізняє розташування й видимість рани та ефективність прямого тиску. Накладання джгута має визначені показання; короткий тестовий перелік не є інструкцією для будь-якої рани.', ['bleeding']),
    'poisoning': ('test_inaccuracy', 'Poison Control, First aid guidelines, Swallowed poisons', 'Самостійно викликати блювання при отруєнні не рекомендується; потрібні рекомендації фахівця відповідно до речовини й стану людини.', ['poison']),
    'cardiac': ('test_inaccuracy', 'МОЗ №441, порядок при підозрі на гострий інфаркт міокарда, п. 4; роз’яснення МОЗ про допомогу при болю у грудях', 'Новий або тривалий біль у грудях потребує оцінки як можливої невідкладної ситуації, виклику екстреної допомоги та нагляду. Нітрогліцерин при відомій стенокардії — лише власний, раніше призначений лікарем, відповідно до призначення; інші ліки «від серця» не дають на власний розсуд.', ['cardiac', 'cardiac_guidance']),
    'lubrication': ('test_inaccuracy', 'ВНТУ, лабораторна робота №2: призначення системи мащення', 'Система мащення зменшує тертя, відводить тепло та продукти зношення. Слово «тільки» перед охолодженням не узгоджується з сукупністю названих функцій.', ['lubrication']),
    'brakes': ('test_inaccuracy', 'Пункт 31.6 ПДР; буквальна умова тестового запитання', 'Відсутність справних робочих гальм не є дозволеним режимом подальшого руху. Саме зчленування без інших даних не визначає гальмівного шляху.', ['pdr']),
    'sidecar': ('test_inaccuracy', 'MSF Motorcycle Operator Manual, фізичні с. 50–51', 'Для правої коляски підняття її колеса характерне для правого повороту; під час уповільнення склад може тягнути вліво. Це вимоги безпечного керування, не цитата з ПДР України.', ['sidecar']),
    'coolant': ('test_inaccuracy', 'Ford Owner’s Manual, Engine Coolant Check: попередження', 'Перед послабленням кришки системи охолодження потрібно дочекатися охолодження. Гаряча рідина й пара під тиском створюють ризик опіку.', ['coolant']),
}


def check_sources():
    # Guard against silently publishing a draft against a different edition.
    required = {
        'pdr.html': ['Редакція від 14.10.2026', 'не менше 5 років', '18,75', 'противідкотні'],
        'hours.html': ['Редакція від 26.07.2026', '56 годин', '4 годин 30 хвилин', '30 годин'],
        'transport.html': ['Редакція від 19.04.2026', 'Частину другу статті 53 виключено', 'понад 500 км'],
        'bus.html': ['Редакція від 15.07.2026', 'до 14 років'],
        'technical-control.html': ['Редакція від 01.05.2026', 'протокол перевірки технічного стану'],
        'amendment1231.html': ['1231', 'відеозапису', 'двох свідків'],
    }
    for name, terms in required.items():
        text = BeautifulSoup((SOURCES / name).read_text(encoding='utf8'), 'html.parser').get_text(' ', strip=True)
        assert all(term in text for term in terms), name


def main():
    check_sources()
    source_data = json.loads((WORK / 'question-input.json').read_text(encoding='utf8'))
    questions = {q['source_key']: q for q in source_data['questions']}
    draft_rows = json.loads((UI / 'note-drafts.json').read_text(encoding='utf8'))
    exclusions = json.loads((UI / 'exclusions.json').read_text(encoding='utf8'))
    draft_keys = [q['source_key'] for q in draft_rows]
    excluded_keys = [q['source_key'] for q in exclusions]
    assert len(draft_keys) == len(set(draft_keys)) == 54
    assert len(excluded_keys) == len(set(excluded_keys)) == 12
    assert set(draft_keys).isdisjoint(excluded_keys)
    assert set(draft_keys + excluded_keys) == set(questions) and len(questions) == 66
    official = {x['source_key']: x for x in json.loads((ROOT / 'database/generated/official-key-comparison/20261116/official-comparison.json').read_text(encoding='utf8'))['rows']}
    sources = {}
    for key, (title, url, file) in URLS.items():
        entry = {'id': key, 'title': title, 'url': url, 'checked_at': '2026-11-21', 'primary_source': True}
        if file:
            entry.update(local_sha256=sha((SOURCES / file).read_bytes()), retrieval='direct_primary_file',
                         local_path='../../../' + (SOURCES / file).relative_to(ROOT).as_posix())
        elif key == 'sidecar':
            path = ROOT / 'database/generated/external-explanations/20261114/sources/msf.pdf'
            entry.update(local_sha256=sha(path.read_bytes()), retrieval='publisher_pdf_archived_and_rechecked', pages=[50, 51],
                         local_path='../../../' + path.relative_to(ROOT).as_posix() + '#page=50')
        else:
            entry['retrieval'] = 'primary_text_read_in_web_tool'
        sources[key] = entry
    records = []
    for draft in draft_rows:
        q = questions[draft['source_key']]
        correct = [o for o in q['options'] if o['is_correct']]
        assert len(correct) == 1 and official[q['source_key']]['official_ordinal'] == correct[0]['ordinal']
        assert 180 <= len(draft['note_text']) <= 1100
        assert not re.search(r'\*\*|<[^>]+>', draft['note_text'])
        kind, ref, summary, ids = BASES[draft['basis']]
        evidence = {'kind': kind, 'reference': ref, 'current_rule': summary,
                    'source_ids': ids, 'checked_at': '2026-11-21',
                    'sources_sha256': {key: sha(canonical(sources[key]).encode()) for key in ids},
                    'independent_expert_confirmation': False}
        images = []
        for image in q['images']:
            path = ROOT / image['local_path']
            assert sha(path.read_bytes()) == image['sha256']
            images.append({'path': '../../../' + image['local_path'], 'sha256': image['sha256']})
        records.append({**q, 'images': images,
                        'official_answer': {'ordinal': correct[0]['ordinal'], 'body': correct[0]['body'], 'pdf_page': official[q['source_key']]['pdf_page']},
                        'kind': kind, 'reference': ref, 'current_rule': summary,
                        'source_ids': ids, 'basis_sha256': sha(canonical(evidence).encode()),
                        'proposed_note': draft['note_text'], 'proposed_note_sha256': sha(draft['note_text'].encode()),
                        'verification': evidence, 'approval_required': True, 'published': False})
    records.sort(key=lambda q: tuple(int(n) for x in q['source_key'].split(':') for n in x.split('.')))
    for excluded in exclusions:
        q = questions[excluded['source_key']]
        excluded.update(question_id=q['id'], body=q['body'], bank_ordinal=next(o['ordinal'] for o in q['options'] if o['is_correct']))
    identity = {'version': '20261121-1', 'records': [{k: row[k] for k in ('id', 'source_key', 'question_sha256', 'explanation_sha256', 'basis_sha256', 'proposed_note_sha256')} for row in records]}
    dataset = {'format': 'degree-pdr-author-note-preview/1', 'dataset_id': sha(canonical(identity).encode()),
               'created_at': '2026-11-21', 'scope': 66, 'confirmed': len(records), 'excluded_count': len(exclusions),
               'edition': '2025-10-29-225-qa1', 'regulation_revision': source_data['revision'],
               'published': False, 'database_writes': 0, 'sources': sources, 'records': records, 'exclusions': exclusions}
    write(UI / 'data.json', dataset)
    write(UI / 'audit-53-37.json', {
        'source_key': '53:37', 'checked_at': '2026-11-21', 'postgres_key_unchanged': 3,
        'owner_reports_official_key': 3, 'archived_pdf_visual_read': 2,
        'archived_pdf_sha256': '40d2db5467af027c3e806db51bba9517be2e8487a8ad2d22a2bebf8c3830ccc6',
        'answer_page': 11, 'number_page': 10,
        'status': 'disputed_original_awaiting_owner_copy',
        'interpretation': 'Нове твердження про №3 поки не підтверджено наявним примірником. Попередній висновок не використовується як підстава для примітки. Виправлення номера офіційного ключа в журналі допускається лише після візуального підтвердження іншим або уточненим оригіналом.',
        'evidence': ['database/generated/author-note-review/20261121/section53-question-numbers-original.png', 'database/generated/author-note-review/20261121/section53-answer-row-original.png'],
        'database_writes': 0, 'author_note_prepared': False})
    template = (UI / 'template.html').read_text(encoding='utf8')
    embedded = json.dumps(dataset, ensure_ascii=False).replace('<', '\\u003c').replace('&', '\\u0026')
    (UI / 'index.html').write_text(template.replace('@@DATA@@', embedded), encoding='utf8')
    report = {
        'checked_at': dataset['created_at'], 'scope': dataset['scope'],
        'confirmed_for_editorial_preview': len(records), 'excluded_or_pending': len(exclusions),
        'publication_count': 0, 'database_writes': 0, 'dataset_id': dataset['dataset_id'],
        'confirmed_source_keys': [q['source_key'] for q in records],
        'by_kind': {kind: sum(q['kind'] == kind for q in records) for kind in sorted({q['kind'] for q in records})},
        'excluded': exclusions,
        'source_checks': [
            'Чинні редакції ПДР, Положення №340, Закону про автомобільний транспорт, Правил №176 і Порядку №137 перевірені за текстами першоджерел.',
            'Вимога до стажу водія організованої групи дітей міститься у п. 21.3 ПДР; вимога двох водіїв для маршруту понад 500 км — у ст. 35 Закону про автомобільний транспорт.',
            'Сторінки КУпАП, позначені попередньою редакцією 2017 року, не використані як чинна підстава; зміни до статей 122-4 і 266 перевірені за Законом №1231-IX.',
            'Технічні та медичні рекомендації явно відділені від норм ПДР; це джерельна перевірка, не незалежна експертна атестація.',
        ],
        'official_key_53_37': {
            'database_key_kept': 3, 'owner_reports': 3, 'archived_original_visual_read': 2,
            'status': 'awaiting_owner_original_for_visual_confirmation',
            'included_in_author_note_queue': False,
            'previous_official_key_value_not_rewritten_without_confirmation': True,
        },
        'verification': {
            'targeted_tests': 'database/tests/author_note_review.test.cjs',
            'chrome_script': 'database/scripts/check_author_note_review_browser.py',
            'chrome_results': 'database/generated/author-note-review/20261121/browser/results.json',
            'protected_table_comparison': 'database/generated/author-note-review/20261121/protected-comparison.json',
        },
        'review_file': 'database/review-ui/author-notes/index.html',
    }
    comparison = WORK / 'protected-comparison.json'
    if comparison.exists():
        report['verification']['protected_table_observation'] = json.loads(comparison.read_text(encoding='utf8'))
    observation = WORK / 'learning-run-change-observation.json'
    if observation.exists():
        report['verification']['concurrent_change_observation'] = json.loads(observation.read_text(encoding='utf8'))
    write(UI / 'audit-report.json', report)
    print(json.dumps({'confirmed': len(records), 'excluded': len(exclusions), 'records': [x['source_key'] for x in records], 'dataset_id': dataset['dataset_id'], 'database_writes': 0}))


if __name__ == '__main__':
    main()
