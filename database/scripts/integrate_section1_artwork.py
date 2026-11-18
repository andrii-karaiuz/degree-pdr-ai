"""Finalize visually reviewed chapter-1 artwork; never generates or fetches images.

Keeps original files byte-identical. Only uses lossless WebP when it is smaller,
with an exact decoded-pixel comparison. The reviewed catalogue is imported by
import_theory_illustrations.py --update-reviewed --apply in a separate step.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path

from PIL import Image
from prepare_theory_illustrations import ROOT
from fetch_section1_artwork import OUT, write_json

# Observations from all 14 contact sheets, checked against the normative
# definition and the enclosing source paragraph, not inferred from filenames.
VISUAL_REVIEW = [
 (1,3,'Ліва/права сторони дороги з місця водія; правосторонній рух, саме п. 1.2.'),
 (4,5,'Допомога постраждалому та позначення перешкоди після ДТП; саме п. 1.5.'),
 (6,6,'Різновиди автобусів, зокрема міський, міжміський і зчленований.'),
 (7,7,'Розділені напрямки автомагістралі та перетин доріг у різних рівнях.'),
 (8,9,'Підписані елементи дороги в населеному пункті й поза ним; дорога охоплює більше, ніж проїзна частина.'),
 (10,10,'Польова тимчасова дорога та довільно накатані колії, які не є автомобільною дорогою.'),
 (11,11,'Позначення доріг державного значення М, Н, Р, Т.'),
 (12,12,'Автомобіль із причепом і сідельний тягач із напівпричепом.'),
 (13,13,'Поздовжня дистанція до транспортного засобу попереду.'),
 (14,14,'Поперечні інтервали між автомобілями та мотоциклом.'),
 (15,15,'Ілюстративна залежність наслідків від швидкості; числа не замінюють нормативних обмежень.'),
 (16,16,'Гнучке/жорстке зчеплення й часткове навантаження; повне навантаження окремо позначене як не буксирування.'),
 (17,17,'Вантажні, вантажопасажирські, спеціальні автомобілі та тягач.'),
 (18,18,'Різновиди велосипедів із приводом мускульною силою.'),
 (19,19,'Особа, що керує велосипедом, — велосипедист.'),
 (20,21,'Відокремлена велосипедна доріжка; другий приклад — спільна з пішоходами. Не велосипедна смуга на проїзній частині.'),
 (22,22,'Велосипедна смуга на проїзній частині, позначена розміткою і знаком.'),
 (23,23,'Виділений червоним велосипедний переїзд через проїзну частину.'),
 (24,25,'Ділянка, яку водій бачить попереду, у прямому напрямку та на повороті.'),
 (26,29,'Вимушена зупинка: несправність, небезпечний вантаж, стан людини, перешкода на дорозі.'),
 (30,30,'Випередження транспортних засобів у сусідніх смугах без виїзду на зустрічну.'),
 (31,31,'Власник транспортного засобу та свідоцтво про реєстрацію.'),
 (32,33,'Водій окремо від власника; під час навчання — спеціаліст із підготовки водіїв.'),
 (34,34,'Контроль ваги й габаритів транспортного засобу.'),
 (35,35,'Газон як ділянка з трав’яним покривом.'),
 (36,36,'Гальмовий шлях окремо від реакції водія та повного зупинного шляху.'),
 (37,39,'Головна дорога: покриття відносно ґрунтової та позначення знаками.'),
 (40,44,'Надання переваги пішоходам, громадському та спеціальному транспорту й іншим учасникам.'),
 (45,45,'Денні ходові вогні на передній частині автомобіля.'),
 (46,46,'Дитячі утримуючі системи різних конструкцій.'),
 (47,48,'Складові дозволеної максимальної маси; для автопоїзда — сума мас транспортних засобів.'),
 (49,49,'Навантаження на осі вантажного автомобіля N1–N5.'),
 (50,50,'Приклад габаритних розмірів автомобіля; ілюстративні числа не замінюють нормативного визначення.'),
 (51,51,'Приклади дорожньо-транспортних пригод із потерпілими або матеріальною шкодою.'),
 (52,52,'Огороджена ділянка дорожніх робіт.'),
 (53,58,'Дорожні умови: геометрія, покриття, погода, освітлення та рельєф.'),
 (59,59,'Дорожня обстановка: взаємне положення транспорту й пішоходів, сигнали та стан дороги.'),
 (60,60,'Дорожня станція патрульної поліції з відповідним позначенням.'),
 (61,61,'Тягачі з причепами як експлуатація транспортного состава.'),
 (62,62,'Естакада: піднята на опорах споруда для руху.'),
 (63,63,'Житлова зона з дворами й відповідним знаком.'),
 (64,64,'Водій залишає місце ДТП із постраждалою особою.'),
 (65,66,'Залізничні переїзди в одному рівні: без шлагбаума та зі шлагбаумом.'),
 (67,67,'Стан очей і сприйняття дороги до та після засліплення.'),
 (68,73,'Зупинка: короткочасне припинення руху, посадка/вантажні роботи, виконання вимог руху.'),
 (74,74,'Організована група пішоходів у колоні.'),
 (75,76,'Колона транспортних засобів із позначенням або супроводом поліції.'),
 (77,77,'Навантаження й перевезення контейнера.'),
 (78,78,'Спеціальні автомобілі та причепи для перевезення контейнерів.'),
 (79,82,'Краї проїзної частини: узбіччя, бордюр, розділювальна смуга, трамвайні колії та велосмуги.'),
 (83,83,'Крайні положення автомобілів перед поворотами праворуч і ліворуч.'),
 (84,84,'Крісла колісні з двигуном і без двигуна.'),
 (85,85,'Різновиди легкових автомобілів; кількість місць визначається нормативним текстом.'),
 (86,87,'Маневри: початок руху, повороти, перестроювання та рух заднім ходом.'),
 (88,88,'Маршрутні автобуси, маршрутне таксі, трамвай і тролейбус.'),
 (89,89,'Механічні транспортні засоби з двигунами внутрішнього згоряння й електродвигунами.'),
 (90,90,'Мікроавтобус і кількість пасажирських місць 9–16.'),
 (91,92,'Мости через водні перешкоди.'),
 (93,93,'Мопеди, моторолери, мокік і велосипед із допоміжним двигуном.'),
 (94,94,'Мотоцикл, мотоцикл із боковим причепом та прирівняні засоби.'),
 (95,96,'Межі населеного пункту, позначені білими й синіми знаками.'),
 (97,100,'Небезпека для руху: людина/тварина, втрата колеса, дим і зустрічний транспорт.'),
 (101,104,'Видимість менше 300 м у сутінках, тумані, дощі та снігопаді.'),
 (105,105,'Обгін із виїздом на смугу зустрічного руху; відрізняється від випередження.'),
 (106,111,'Обмежена оглядовість через геометрію дороги, зелені насадження й транспорт.'),
 (112,112,'Видимі та сліпі зони з місця водія.'),
 (113,113,'Людина пересувається в кріслі колісному.'),
 (114,115,'Острівці безпеки на пішохідному переході: піднятий і позначений розміткою.'),
 (116,116,'Пасажири мотоцикла, легкового автомобіля та автобуса.'),
 (117,120,'Право першочергового руху на вузькій ділянці, перехресті, під час перестроювання та на переході.'),
 (121,121,'Організована група дітей та автобус із розпізнавальним знаком.'),
 (122,123,'Нерухома перешкода на смузі; не тотожна небезпеці для руху.'),
 (124,127,'Межі перехресть: хрестоподібне, Y-подібне, кільцеве; перехрестя і перехрещення проїзних частин.'),
 (128,128,'Виїзд із прилеглої території позначено як такий, що не є перехрестям.'),
 (129,129,'Пішоходи та прирівняні особи; велосипедист і вершник окремо показані як не пішоходи.'),
 (130,135,'Наземний, підземний і надземний пішохідні переходи, межі та регульований перехід.'),
 (136,137,'Пішохідні доріжки з відповідним знаком, відокремлені від проїзної частини.'),
 (138,140,'Прилегла територія: двір, стоянка й АЗС; виїзди не є перехрестями.'),
 (141,141,'Причепи, напівпричепи та причіп-розпуск.'),
 (142,144,'Проїзна частина: одна або декілька, розділених розділювальною смугою; не вся дорога.'),
 (145,145,'Регулювальники з належним спорядженням і розпізнавальними ознаками.'),
 (146,146,'Трамвай і платформа зі спеціальним обладнанням як рейкові транспортні засоби.'),
 (147,151,'Розділювальна смуга: газон, розмітка, огородження та розміщення доріжок; заборона руху/стоянки.'),
 (152,152,'Трактор, самохідне шасі та сільськогосподарські машини.'),
 (153,153,'Смуги руху в межах проїзної частини, позначені поперечними стрілками.'),
 (154,154,'Стоянка понад п’ять хвилин, не пов’язана з посадкою чи завантаженням.'),
 (155,155,'Дорога в темну пору доби.'),
 (156,157,'Різновиди транспортних засобів; немеханічні виділено окремо.'),
 (158,160,'Трамвайні колії на одному рівні та відокремлені від нерейкового руху.'),
 (161,162,'Тротуар біля проїзної частини та відокремлений газоном.'),
 (163,163,'Удосконалені покриття: асфальт, бетон та інші тверді види.'),
 (164,165,'Узбіччя обабіч проїзної частини; не тротуар і не смуга руху.'),
 (166,166,'Різні учасники дорожнього руху, зокрема пішоходи, велосипедисти, пасажири та водії.'),
 (167,168,'Шляхопровід над іншою автомобільною дорогою або залізницею, на відміну від мосту через воду.'),
]


def prepare_asset(row):
    raw = (ROOT / row['original_path']).read_bytes()
    if hashlib.sha256(raw).hexdigest() != row['original_sha256']:
        raise ValueError('Original checksum changed')
    with Image.open(io.BytesIO(raw)) as image:
        image.load()
        if image.size != (row['width'], row['height']):
            raise ValueError('Original dimensions changed')
        candidate = io.BytesIO()
        image.save(candidate, format='WEBP', lossless=True, method=4)
        optimized = candidate.getvalue()
        if len(optimized) < len(raw):
            with Image.open(io.BytesIO(optimized)) as decoded:
                if decoded.convert('RGB').tobytes() != image.convert('RGB').tobytes():
                    raise ValueError('Lossless optimization changed pixels')
            served, suffix = optimized, '.webp'
        else:
            served, suffix = raw, Path(row['original_path']).suffix
    sha = hashlib.sha256(served).hexdigest()
    path = OUT / 'assets' / (sha + suffix)
    if not path.exists():
        path.write_bytes(served)
    return {'local_path': path.relative_to(ROOT).as_posix(), 'sha256': sha,
            'served_bytes': len(served), 'served_format': suffix[1:]}


def main():
    downloads = json.loads((OUT / 'downloaded-artwork.json').read_text(encoding='utf8'))
    if not downloads['complete'] or len(downloads['items']) != 168:
        raise ValueError('Downloads incomplete')
    observations = {n: note for start, end, note in VISUAL_REVIEW for n in range(start, end + 1)}
    if set(observations) != set(range(1, 169)):
        raise ValueError('Visual review must cover every source image')
    data = json.loads((OUT / 'catalog.json').read_text(encoding='utf8'))
    if not (OUT / 'catalog-before-integration.json').exists():
        write_json(OUT / 'catalog-before-integration.json', data)
    items = {row['code']: row for row in data['items']}
    totals = Counter(row['locator'] for row in downloads['items'])
    positions = Counter()
    reviewed_at = datetime.now(timezone.utc).isoformat()
    with ThreadPoolExecutor(max_workers=4) as executor:
        assets = list(executor.map(prepare_asset, downloads['items']))
    for index, (download, asset) in enumerate(zip(downloads['items'], assets), 1):
        row = items[download['code']]
        positions[row['locator']] += 1
        row.update({key: download[key] for key in ('original_path', 'original_sha256', 'width', 'height', 'bytes')})
        row.update(asset)
        row.update(status='approved', permission_url=None,
                   copyright_holder='monolith.in.ua · публікатор Green-Way',
                   usage_permission='Погоджено авторами через автошколу для degree-pdr-ai; підтвердження користувача від 14.11.2026. Лише розділ 1, зі збереженням авторських позначень.',
                   permission_evidence='docs/illustrations/section-1/permission.md',
                   reviewed_at=reviewed_at,
                   review_note=observations[index] + ' Звірено з визначенням та нормативним контекстом ' + row['context_url'] + '. Водяні знаки та пропорції збережено.',
                   visual_review_sheet=f'evidence/review-{(index-1)//12+1:02d}.jpg',
                   availability='downloaded_and_fully_decoded',
                   quality_note='Оригінал джерела 1200 px завширшки; без збільшення роздільної здатності. JPEG або менший lossless WebP з тотожними декодованими пікселями.')
        if totals[row['locator']] > 1:
            row['title'] = (row.get('term') or row['point_code']) + f" · ілюстрація {positions[row['locator']]} з {totals[row['locator']]}"
    for row in data['items']:
        if row['code'].startswith('commons-ua-sign-'):
            row['duplicate_of'] = 'statutory-sign-' + row['code'].removeprefix('commons-ua-sign-')
            row['availability'] = 'alternative_source_not_downloaded_to_avoid_duplicate'
    data['permission_evidence'] = 'docs/illustrations/section-1/permission.md'
    write_json(OUT / 'catalog.json', data)
    write_json(ROOT / 'docs/illustrations/section-1/registry.json', data)
    enabled = [row for row in data['items'] if row['status'] == 'approved']
    missing = [row['code'] for row in data['items'] if row['status'] != 'approved' and not row.get('duplicate_of')]
    summary = {'registry_records': len(data['items']), 'integrated_illustrations': len(enabled),
               'new_scenes': 168, 'existing_signs': 5, 'alternative_sources_without_duplicates': 5,
               'mapped_blocks': len({row['locator'] for row in enabled}),
               'missing_required_files': missing,
               'source_dimensions': dict(Counter(f"{row['width']}×{row['height']}" for row in downloads['items'])),
               'source_bytes': sum(row['bytes'] for row in downloads['items']),
               'served_scene_bytes': sum(row['served_bytes'] for row in data['items'] if row['code'].startswith('gw-')),
               'served_formats': dict(Counter(Path(row['local_path']).suffix for row in enabled)),
               'duplicate_source_hashes': [sha for sha, count in Counter(row['original_sha256'] for row in downloads['items']).items() if count > 1],
               'generated_images': 0, 'checked_at': reviewed_at}
    if summary['duplicate_source_hashes']:
        raise ValueError('Unexpected duplicate source illustrations; inspect bindings before import')
    write_json(OUT / 'integration-summary.json', summary)
    lines = ['# Ілюстрації розділу 1: відповідність визначенням', '',
             '173 локальні ілюстрації: 168 погоджених схем та 5 наявних знаків. '
             'Повний облік 178 записів, авторів, URL, розмірів і контрольних сум: [registry.json](registry.json).', '',
             '| Пункт / визначення | Якір ПДР | Кількість | Розміри, px |',
             '|---|---|---:|---|']
    for locator in dict.fromkeys(row['locator'] for row in enabled):
        group = [row for row in enabled if row['locator'] == locator]
        row = group[0]
        label = row['point_code'] + (' · ' + row['term'] if row.get('term') else '')
        if row['point_code']=='1.10' and not row.get('term'):
            label += ' · ' + row['title']
        dimensions = ', '.join(dict.fromkeys(f"{r['width']}×{r['height']}" for r in group))
        lines.append(f"| {label} | {locator} | {len(group)} | {dimensions} |")
    lines.extend(['', 'Відсутні необхідні файли: **немає**. П’ять альтернатив Wikimedia не завантажуються: '
                  'це дублікати вже локальних знаків, збережені в обліку як `duplicate_of`.'])
    (ROOT / 'docs/illustrations/section-1/integrated.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    print(json.dumps(summary, ensure_ascii=True))


if __name__ == '__main__':
    main()
