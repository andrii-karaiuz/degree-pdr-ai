"""Build a portable, offline review workspace. PostgreSQL is strictly read-only."""
from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import sys
import zipfile
from collections import Counter
from pathlib import Path

from PIL import Image
from psycopg import sql

from local_postgres import ProjectPostgres, ROOT
from expert_review import current_state, file_sha, readonly_cells, serial, EDITABLE
from backend.app.explanations import question_snapshot, reference_code

BASE = ROOT / 'database/generated/expert-review/20261114'
SOURCE = BASE / 'teacher'
OUTPUT = BASE / 'interactive-review'
UI = ROOT / 'database/review-ui'
DISCUSSED = {'2:23', '10:18', '12:4', '15:3', '15:49', '33:149'}
ISSUES = {
    'normative_ambiguity': 'Неоднозначне застосування ПДР',
    'source_incomplete': 'Джерело не підтверджує весь ключ',
    'source_conflict': 'Суперечність із джерелом',
    'no_source': 'Немає достатнього джерела',
    'image_context': 'Потребує перевірки дорожньої ситуації',
    'medical': 'Потрібна медична експертиза',
    'risk': 'Один із 19 ризикових випадків',
    'discussed': 'Раніше обговорене запитання',
}
QUEUES = {'pdr_candidate': 'Нормативна прив’язка не підтверджена',
          'external_candidate': 'Неповне зовнішнє обґрунтування',
          'external_source_conflict': 'Конфлікт із зовнішнім джерелом',
          'external_no_source': 'Надійного джерела бракує'}


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def fingerprints(c):
    """Only counts and digests leave the database; no personal rows are exported."""
    result = {}
    tables = c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").fetchall()
    for row in tables:
        name = row['tablename']
        result[name] = dict(c.execute(sql.SQL("""SELECT count(*) AS count,
            md5(coalesce(string_agg(h,'' ORDER BY h),'')) AS digest
            FROM (SELECT md5(row_to_json(t)::text) AS h FROM public.{} t) a""").format(sql.Identifier(name))).fetchone())
    return result


def proposed(row, sources):
    """Partial working drafts expose limitations; they never certify a saved key."""
    q = row['question']
    correct = '; '.join(f"{o['ordinal']}. {o['body']}" for o in q['options'] if o['is_correct'])
    if row['queue'] == 'external_no_source':
        return {'text': '', 'note': 'Достатнього джерела немає. Пояснення навмисно не вигадане.', 'complete': False}
    if row['queue'] == 'pdr_candidate':
        rule = '\n\n'.join(f"{s['label']}:\n{s['body']}" for s in sources)
        application = row['reason']
        exceptions = ('Цитати наведено повністю в межах прив’язаних блоків. Не всі винятки та передумови застосування '
                      'підтверджено для цієї ситуації. Перевірте контекст сусідніх пунктів за першоджерелом.')
    else:
        rule = '\n'.join(f"{s.get('source_title')}: {s.get('source_section') or 'Точний фрагмент не визначено'}" for s in sources)
        application = row['proposed_explanation'] + '\n\nМежа наявного обґрунтування: ' + row['reason']
        exceptions = ('Наявний матеріал не підтверджує всі умови або межі твердження. '
                      'Непідтверджені винятки не додано. Потрібна перевірка точного фрагмента джерела й редакції.')
    conflict = row['queue'] == 'external_source_conflict' or bool(row['risk'] and row['risk']['classification'] == 'confirmed_local_source_mismatch')
    conclusion = ('Збережений ключ суперечить або може суперечити наведеному джерелу. '
                  'Підтвердити його як правильне пояснення за цими матеріалами не можна.' if conflict else
                  'Це збережений ключ банку. Наявні матеріали ще не дають достатнього обґрунтування, '
                  'щоб підтвердити його щодо всіх наведених варіантів. Остаточний висновок потребує ручної перевірки.')
    return {'text': f'1. Правило або джерело\n{rule}\n\n2. Застосування до запитання\n{application}\n\n'
                   f'3. Винятки й межі застосування\n{exceptions}\n\n4. Перевірка збереженої відповіді\n'
                   f'У банку обрано: {correct}\n{conclusion}',
            'note': 'Робоча редакція для перевірки: містить непідтверджені висновки або прогалини, прямо зазначені в тексті. Не опубліковано.',
            'complete': False}


def build():
    registry_file = SOURCE / 'registry.json'
    assert file_sha(registry_file) == (SOURCE / 'registry.sha256').read_text().strip(), 'Changed registry'
    registry = json.loads(registry_file.read_text(encoding='utf8'))
    records = registry['records']
    assert len(records) == 468 and len({r['question']['id'] for r in records}) == 468
    assert sum(bool(r['risk']) for r in records) == 19
    assert DISCUSSED <= {r['question']['source_key'] for r in records}
    csv.field_size_limit(8 * 1024 * 1024)
    with (SOURCE / 'decisions.csv').open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f, delimiter=';'))
    lookup = {int(r['question_id']): r for r in rows}
    assert len(rows) == len(lookup) == 468
    markdown = (SOURCE / 'register.md').read_text(encoding='utf8')
    for r in records:
        assert f'id="q-{r["question"]["id"]}"' in markdown
        assert all(lookup[r['question']['id']][k] == v for k, v in readonly_cells(r).items())
        assert not any(lookup[r['question']['id']][k] for k in EDITABLE), 'Existing manual CSV decisions must be preserved separately'
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / 'images').mkdir(exist_ok=True)
    questions, images_report = [], []
    with ProjectPostgres().connect() as c, c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        assert c.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'] == 'on'
        protected = fingerprints(c)
        revision = registry['revision']['id']
        actual_revision = serial(c.execute('SELECT * FROM regulation_revision WHERE is_current').fetchone())
        assert actual_revision == registry['revision'], 'Edition changed'
        topics = {x['id']: {'code': str(x['code']), 'title': x['title']} for x in c.execute('SELECT * FROM topic')}
        topic_ids = {x['id']: x['topic_id'] for x in c.execute('SELECT id,topic_id FROM practice_question')}
        blocks, inherited, last_section = {}, '', None
        for b in c.execute('''SELECT b.*,s.number AS section_number FROM regulation_block b
                JOIN regulation_section s ON s.id=b.section_id WHERE s.revision_id=%s
                ORDER BY s.number,b.position,b.id''', (revision,)):
            if b['section_number'] != last_section:
                inherited, last_section = '', b['section_number']
            if b['number'] and re.match(r'^[0-9]+[.][0-9]+', b['number']):
                inherited = b['number']
            b['point_label'] = reference_code(b['section_number'], b['number'], b['body'], inherited)
            blocks[b['locator']] = b
        for row in records:
            q = row['question']
            assert serial(question_snapshot(c, q['id'])) == q, 'Changed question/key: ' + q['source_key']
            assert current_state(c, q['id'], revision) == row['state'], 'Changed explanation/links: ' + q['source_key']
            sources = []
            for original in row['sources']:
                s = dict(original)
                if s['kind'] == 'pdr_rule':
                    b = blocks[s['locator']]
                    assert b['body'] == s['body'] and hashlib.sha256(b['body'].encode()).hexdigest() == s['block_sha256']
                    s['block_id'] = b['id']
                    s['label'] = 'ПДР ' + (b['point_label'] or f"розділ {b['section_number']}, блок {b['locator']}")
                    s['support_note'] = 'Точний текст джерела збережено. Відповідність збереженому ключу не підтверджено.'
                elif not s.get('source_url') and not s.get('source_title'):
                    continue
                elif s.get('source_local_path'):
                    original_source = (ROOT / s['source_local_path']).resolve()
                    assert original_source.is_relative_to((ROOT / 'database/generated').resolve())
                    assert file_sha(original_source) == s['source_sha256'], 'Changed external evidence'
                sources.append(s)
            images = []
            for img in row['images']:
                src = (SOURCE / img['package_path']).resolve()
                assert src.is_relative_to((SOURCE / 'images').resolve())
                assert src.is_file() and file_sha(src) == img['sha256']
                with Image.open(src) as im:
                    im.verify()
                with Image.open(src) as im:
                    im.load()
                    width, height = im.size
                    fmt = im.format
                target = OUTPUT / img['package_path']
                if not target.exists() or file_sha(target) != img['sha256']:
                    shutil.copyfile(src, target)
                assert file_sha(target) == img['sha256']
                item = {'path': img['package_path'], 'width': width, 'height': height, 'format': fmt,
                        'sha256': img['sha256'], 'bytes': src.stat().st_size}
                images.append(item)
                images_report.append({'question_id': q['id'], 'source_key': q['source_key'], **item})
            external = row['state']['external']
            current_text = external['explanation_text'] if external else ''
            if row['queue'] == 'pdr_candidate':
                current_text = '\n\n'.join(x['application_text'] for x in row['state']['links'] if x['application_text'])
            assert current_text == row['proposed_explanation']
            issues = [({'pdr_candidate': 'normative_ambiguity', 'external_candidate': 'source_incomplete',
                        'external_no_source': 'no_source', 'external_source_conflict': 'source_conflict'})[row['queue']]]
            if images:
                issues.append('image_context')
            if external and external['explanation_type'] == 'medical':
                issues.append('medical')
            if row['risk']:
                issues.append('risk')
            discussed = q['source_key'] in DISCUSSED
            if discussed:
                issues.append('discussed')
            questions.append({
                'id': q['id'], 'source_key': q['source_key'], 'body': q['body'], 'options': q['options'],
                'question_sha256': q['sha256'], 'state_sha256': row['state_sha256'],
                'topic': topics[topic_ids[q['id']]], 'images': images,
                'current': {'text': current_text, 'published': False}, 'proposal': proposed(row, sources),
                'queue': row['queue'], 'queue_label': QUEUES[row['queue']], 'issues': issues,
                'reason': row['reason'], 'risk': row['risk'], 'needs_expert': True,
                'discussed': discussed,
                'discussion_note': ('Раніше обговорене запитання. Файл uzgodzheni_pdr_6_pytan_istorija_rishen(1).md '
                                    'локально не знайдено. Попередні погоджені формулювання не відтворювалися; '
                                    'наявні застереження збережено.') if discussed else '', 'sources': sources,
            })
    assert len(images_report) == len({i['sha256'] for i in images_report}) == 83
    questions.sort(key=lambda q: (not bool(q['risk']), q['id']))
    used_topics = {q['topic']['code']: q['topic'] for q in questions}
    source_paths = [registry_file, SOURCE / 'register.md', SOURCE / 'decisions.csv', SOURCE / 'risk-cases.md',
                    ROOT / 'database/generated/pdr-candidate-review/20261114/teacher-review.md']
    data = {'format': 'degree-pdr-review-dataset/1', 'edition': str(registry['revision']['edition_date']),
            'history': {'available': False, 'discussed_keys': sorted(DISCUSSED)},
            'issue_labels': ISSUES, 'topics': sorted(used_topics.values(), key=lambda t: tuple(map(int, t['code'].split('.')))),
            'provenance': [{'path': p.relative_to(ROOT).as_posix(), 'sha256': file_sha(p)} for p in source_paths],
            'questions': questions}
    data['dataset_id'] = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    write_json(OUTPUT / 'questions.json', data)
    encoded = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    template = (UI / 'index.html').read_text(encoding='utf8')
    for name, value in [('STYLE', (UI / 'review.css').read_text(encoding='utf8')), ('DATA', encoded),
                        ('MODEL', (UI / 'model.js').read_text(encoding='utf8')), ('APP', (UI / 'app.js').read_text(encoding='utf8'))]:
        assert template.count('/*__' + name + '__*/') == 1
        template = template.replace('/*__' + name + '__*/', value)
    (OUTPUT / 'index.html').write_text(template, encoding='utf8')
    counts = {'questions': len(questions), 'current_explanations': sum(bool(q['current']['text']) for q in questions),
              'published_explanations': 0, 'proposed_review_drafts': sum(bool(q['proposal']['text']) for q in questions),
              'complete_verified_proposals': 0, 'without_sufficient_source': sum(q['queue'] == 'external_no_source' for q in questions),
              'images': len(images_report), 'risk_first': sum(bool(q['risk']) for q in questions[:19]),
              'queues': dict(Counter(q['queue'] for q in questions))}
    write_json(OUTPUT / 'provenance.json', {'dataset_id': data['dataset_id'], 'counts': counts, 'sources': data['provenance'], 'images': images_report})
    (OUTPUT / 'README.md').write_text('''# Ручна перевірка 468 запитань ПДР

Відкрийте **index.html** подвійним натисканням у Chrome або Edge. Сервер та інтернет не потрібні.
Якщо отримали ZIP, спочатку повністю розпакуйте його: index.html і папка images мають бути поруч.

## Як перевіряти

Спочатку показано 19 ризикових запитань. Одна картка містить повне запитання, його оригінальну
ілюстрацію, всі варіанти та зелений збережений ключ, чинну чернетку, окрему робочу пропозицію,
причину сумніву та джерела. Зелений ключ не означає незалежного підтвердження.
Редагуйте «Моє остаточне пояснення», додайте зауваження та оберіть рішення. Після редагування
вже погодженого тексту статус повертається на перевірку. Порожнє пояснення погодити неможливо.
Ілюстрація відкривається натисканням: масштаб 100–400%, перетягування, повноекранний режим.
Фільтр «Не переглянуті» означає, що рішення ще не обрано; кількість відкритих карток показано окремо.

## Збереження без втрати правок

Автозбереження належить цьому браузеру та місцю файлу. Перенесення папки, інший браузер,
приватний режим або очищення даних можуть зробити цю копію недоступною.
Регулярно натискайте **Завантажити JSON** або **Зберегти JSON у вибраний файл** та перевіряйте
файл у своїх завантаженнях. Збережений JSON містить усі 468 рішень, тексти, зауваження та останнє
запитання. Зберігайте кілька датованих копій. Закриття зі змінами без JSON викликає нагадування.
На іншому комп’ютері відкрийте цей комплект, натисніть **Імпорт JSON** і виберіть копію.
Перед імпортом перевіряються SHA-256, набір, кількість, унікальність стабільних ID,
знімки запитань/джерел, статуси та поля. Неправильний файл не змінює поточну роботу.
За розбіжностей можна зберегти локальні правки або явно взяти значення з файлу.
Пошкоджений локальний кеш не перезаписується автоматично: експортуйте роботу або імпортуйте справну копію.
SHA-256 виявляє пошкодження, але не засвідчує автора й не захищає від навмисного перепідписування.
CSV призначений для перегляду, містить усі рішення з багаторядковими полями, кодування UTF-8,
роздільник «;». Потенційні формули захищено початковим апострофом. Для точного відновлення використовуйте JSON.
Сторінка не з’єднується з PostgreSQL, не публікує пояснень і не змінює банк або історію користувачів.

## Чесні межі матеріалів

468 запитань; 95 мають текст чинної неопублікованої чернетки; опублікованих пояснень немає.
210 карток мають окрему структуровану робочу редакцію: 115 із нормативним контекстом та
95 із наявним зовнішнім текстом. Усі вони залишаються непідтвердженими та явно описують
прогалини обґрунтування. Це не 210 готових достовірних пояснень. Для 258 карток достатнього
джерела немає, тому пропозицію не вигадано. Всі 468 потребують ручного рішення.
83 оригінальні ілюстрації збережено без зміни якості, пропорцій або позначень авторства.
Для 385 запитань зображення в банку немає. Відсутніх очікуваних файлів — 0.
Шість раніше обговорених запитань позначено: 2:23, 10:18, 12:4, 15:3, 15:49, 33:149.
Файл попередніх домовленостей локально не знайдено; домовленості не вигадувалися.
Нормативні цитати — локальна редакція 14.10.2026. Зовнішні джерела мають попередні
застереження аудиту; це не нова перевірка актуального законодавства чи медичних рекомендацій.

Початкові дані — questions.json; контроль походження та зображень — provenance.json.
Рішення з браузера зберігаються лише у вашому JSON/CSV, не в цих початкових файлах.
''', encoding='utf8')
    archive = BASE / 'interactive-review.zip'
    files = [OUTPUT / x for x in ['index.html', 'questions.json', 'provenance.json', 'README.md']]
    files += [OUTPUT / i['path'] for i in images_report]
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(BASE).as_posix())
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for p in files:
            assert hashlib.sha256(z.read(p.relative_to(BASE).as_posix())).hexdigest() == file_sha(p)
    qa = BASE / 'interactive-validation'
    qa.mkdir(exist_ok=True)
    write_json(qa / 'database-before.json', protected)
    with ProjectPostgres().connect() as c, c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        after = fingerprints(c)
    assert after == protected, 'Database changed during read-only package build'
    write_json(qa / 'build-checks.json', {'counts': counts, 'database_tables_unchanged': len(protected),
               'all_questions_options_keys_match_database': True, 'all_registry_states_match_database': True,
               'all_images_hashes_and_decodes_valid': True, 'zip_crc_and_all_file_hashes_valid': True,
               'zip_bytes': archive.stat().st_size})
    print(json.dumps(counts, ensure_ascii=False))
    print(str(OUTPUT / 'index.html'))
    return data


if __name__ == '__main__':
    build()
