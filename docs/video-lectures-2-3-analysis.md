# Лекції №2 та №3: локальна транскрибація й відеопояснення

Завершено локальний ASR та часткову змістову перевірку. Обсяг: тільки `nzcp6-asEsE` та `1HfA9xoKsVE`.
Результати першої лекції й матеріали перевірки 468 запитань не змінюються.

## Контрольні точки

Точний поточний стан і команди відновлення:
`database/generated/video-transcripts/lectures-2-3/progress.json`.
Незмінність захищених даних: `protected-baseline.json` та `audit.json` у цьому самому каталозі.

Канонічний каталог кожної лекції записано в
`database/generated/video-transcripts/<youtube_id>/analysis-manifest.json`.
У каталозі запуску: `source.json`, `chunks/`, `transcript.txt`, `transcript-timed.txt`,
`transcript.json`, `subtitles.srt`, `subtitles.vtt`, `uncertain-segments.json`,
`quality-report.json`, `file-integrity.json`; після аналізу — `analysis/`.

Завершені частини визначаються за `chunks/NNNN.json`. Повторний запуск ASR
пропускає їх. Підпис запуску містить хеш MP4, локальної моделі, версії пакетів
і параметри ASR. Первинний вихід не редагується вручну.

```powershell
# Запускати послідовно, для потрібної незавершеної лекції:
.venv/Scripts/python -X utf8 database/scripts/video_lectures_2_3.py --lecture 2 --action prepare
database/local-media/asr-venv/Scripts/python -X utf8 database/scripts/video_lectures_2_3.py --lecture 2 --action transcribe

.venv/Scripts/python -X utf8 database/scripts/video_lectures_2_3.py --lecture 3 --action prepare
database/local-media/asr-venv/Scripts/python -X utf8 database/scripts/video_lectures_2_3.py --lecture 3 --action transcribe
```

Ручний змістовий план: `<youtube_id>/editorial-plan.json`.
Кадри з контрольними сумами й незалежне повторне локальне ASR уривків:
`<youtube_id>/review-evidence/`. Другий ASR є машинною акустичною звіркою,
не людським прослуховуванням і не незалежним експертним підтвердженням.

```powershell
.venv/Scripts/python -X utf8 database/scripts/assemble_video_lecture_review.py --lecture 3
.venv/Scripts/python -X utf8 database/scripts/video_lectures_2_3.py --lecture 3 --action build
# Перевіряє імпорт із повним rollback:
.venv/Scripts/python -X utf8 database/scripts/video_lectures_2_3.py --lecture 3 --action import-dry-run
```

`import-apply` дозволений завданням користувача, але тільки після фактичної перевірки
змісту, меж, джерел та конкретних варіантів запитань. Автоматичне отримання тексту
або збіг пункту ПДР не дає підстави підвищувати статус.

## Джерела й межі якості

Обидва MP4 отримуються лише з дозволених YouTube-посилань через вже встановлений
yt-dlp без cookies, авторизації, обходу DRM чи стороннього сервісу транскрибації.
FFmpeg об’єднує доступні доріжки без перекодування; модель faster-whisper large-v3
працює локально (`HF_HUB_OFFLINE=1`, `language=uk`, часові мітки слів).
Режим GPU — `cuda/int8_float16`, частини по 600 с із перекриттям 3 с.

Нормативна основа — локальна редакція ПДР 14.10.2026, точні ID і SHA-256 блоків.
Стан `verified` у цьому пакеті означає записану змістову перевірку Codex за кадрами,
транскриптом і окремим ASR реального короткого аудіо. Воно не означає незалежної
експертизи викладача або суцільного людського прослуховування.
WER і акустичну похибку кожного слова не вимірювали; практична роздільність
перевірки меж фрагментів близько 1–2 с. Показник імовірності ASR — не відсоток точності.

За виявлених пропусків повторний локальний ASR зберігається окремим доказом.
`transcript-with-recovery.json` і відповідні TXT можуть доповнювати первинний
текст лише в зафіксованих порожніх інтервалах із зазначеним походженням слів.
Первинні файли й контрольні суми зберігаються.

## Ізоляція перевірок

API перевіряється на синтетичному профілі в транзакції з повним rollback;
історія, іспит і відповіді цього профілю не залишаються в БД.
Браузерна перевірка використовує production UI, новий контекст Chrome,
окремий статичний сервер і реальні захоплені payload без доступу до live backend.
Усі API-запити браузера, включно з оновленням позиції читання, перехоплюються
у пам’яті. Порти 5173 та 8000 блокуються.

Реальне відтворення YouTube перевіряється окремим iframe без коду застосунку
або підключення до БД, у тимчасовому браузерному профілі. Автозапуск не вмикається;
відтворення починається лише після синтетичного натискання у тесті.

```powershell
.venv/Scripts/python -X utf8 database/scripts/check_video_lecture_api.py
.venv/Scripts/python -X utf8 database/scripts/check_video_lecture_browser.py
.venv/Scripts/python -X utf8 database/scripts/audit_video_lectures_2_3.py
```

## Завершені результати

| Лекція | Фактична тривалість | ASR | Сегменти / слова | Розділи YouTube | Перевірені / кандидатні фрагменти | Запитання з відео | Прив’язки до теорії: перевірені / кандидатні | Зауваження |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| №2 · `nzcp6-asEsE` | 02:03:43 (7423.628 с) | 100% | 1077 / 14607 | 25 | 5 / 68 | 11 | 7 / 123 | 26 |
| №3 · `1HfA9xoKsVE` | 02:15:06 (8106.597 с) | 100% | 1164 / 14399 | 29 | 10 / 105 | 23 | 12 / 181 | 27 |

### №2. Заняття 2 Розділ  2, 4

YouTube: `nzcp6-asEsE`; ID у БД: `15`. SHA-256 MP4: `06d6db78cfcd3db06ba36bce2b7c1cc1e37ac4e04fb327b2a88f7a42614a4b75`.
Первинні сумнівні сегменти ASR: **165**. Зауваження й можливі конфлікти: **26**; це не така сама кількість доведених застарілих правил.

- [Повний текст](../database/generated/video-transcripts/nzcp6-asEsE/06d6db78cfcd3db06ba36bce2b7c1cc1e37ac4e04fb327b2a88f7a42614a4b75/ead30f091f5cf208/transcript.txt).
- [Текст із часом](../database/generated/video-transcripts/nzcp6-asEsE/06d6db78cfcd3db06ba36bce2b7c1cc1e37ac4e04fb327b2a88f7a42614a4b75/ead30f091f5cf208/transcript-timed.txt).
- [JSON сегментів і слів](../database/generated/video-transcripts/nzcp6-asEsE/06d6db78cfcd3db06ba36bce2b7c1cc1e37ac4e04fb327b2a88f7a42614a4b75/ead30f091f5cf208/transcript.json).
- [youtube-chapters.txt](../database/generated/video-transcripts/nzcp6-asEsE/06d6db78cfcd3db06ba36bce2b7c1cc1e37ac4e04fb327b2a88f7a42614a4b75/ead30f091f5cf208/analysis/youtube-chapters.txt).
- [Якість і прогалини](../database/generated/video-transcripts/nzcp6-asEsE/06d6db78cfcd3db06ba36bce2b7c1cc1e37ac4e04fb327b2a88f7a42614a4b75/ead30f091f5cf208/quality-report.json).
- [Сумнівні сегменти ASR](../database/generated/video-transcripts/nzcp6-asEsE/06d6db78cfcd3db06ba36bce2b7c1cc1e37ac4e04fb327b2a88f7a42614a4b75/ead30f091f5cf208/uncertain-segments.json).
- [Фрагменти й докази](../database/generated/video-transcripts/nzcp6-asEsE/06d6db78cfcd3db06ba36bce2b7c1cc1e37ac4e04fb327b2a88f7a42614a4b75/ead30f091f5cf208/analysis/fragments.json).
- [Конфлікти та сумнівні місця](../database/generated/video-transcripts/nzcp6-asEsE/06d6db78cfcd3db06ba36bce2b7c1cc1e37ac4e04fb327b2a88f7a42614a4b75/ead30f091f5cf208/analysis/conflicts.json).

| Перевірений фрагмент | Секунди | theory_block_id | ID запитань |
| --- | --- | --- | --- |
| Що перевірити перед виїздом | 2187–2205 | 1736, 1737 | 115, 117, 1809 |
| Мотошолом має бути застебнутий | 2731–2751 | 1741 | 1801, 1803, 1804, 1805 |
| Телефон у руці під час руху: заборона та вузький виняток | 4461–4477 | 1796 | 128 |
| Напрямок руху пішоходів поза населеним пунктом | 6088–6110 | 1878, 1879 | 172 |
| Організовані групи дітей: тільки вдень із дорослими | 6312–6341 | 1884 | 167, 168 |

Окреме доповнення: 2 сегменти, 54 слів із повторного локального medium у порожніх інтервалах первинного ASR. Походження позначено в JSON, первинний текст незмінний.
[Текст із доповненням](../database/generated/video-transcripts/nzcp6-asEsE/06d6db78cfcd3db06ba36bce2b7c1cc1e37ac4e04fb327b2a88f7a42614a4b75/ead30f091f5cf208/transcript-with-recovery.txt).

### №3. Заняття 3 Розділи 5, 6, 7, 24, 30, 34

YouTube: `1HfA9xoKsVE`; ID у БД: `16`. SHA-256 MP4: `f6633c89d730d3c54e7a58af5038c31528e707da869328d100520d73c6da1750`.
Первинні сумнівні сегменти ASR: **152**. Зауваження й можливі конфлікти: **27**; це не така сама кількість доведених застарілих правил.

- [Повний текст](../database/generated/video-transcripts/1HfA9xoKsVE/f6633c89d730d3c54e7a58af5038c31528e707da869328d100520d73c6da1750/d822f94682331ad5/transcript.txt).
- [Текст із часом](../database/generated/video-transcripts/1HfA9xoKsVE/f6633c89d730d3c54e7a58af5038c31528e707da869328d100520d73c6da1750/d822f94682331ad5/transcript-timed.txt).
- [JSON сегментів і слів](../database/generated/video-transcripts/1HfA9xoKsVE/f6633c89d730d3c54e7a58af5038c31528e707da869328d100520d73c6da1750/d822f94682331ad5/transcript.json).
- [youtube-chapters.txt](../database/generated/video-transcripts/1HfA9xoKsVE/f6633c89d730d3c54e7a58af5038c31528e707da869328d100520d73c6da1750/d822f94682331ad5/analysis/youtube-chapters.txt).
- [Якість і прогалини](../database/generated/video-transcripts/1HfA9xoKsVE/f6633c89d730d3c54e7a58af5038c31528e707da869328d100520d73c6da1750/d822f94682331ad5/quality-report.json).
- [Сумнівні сегменти ASR](../database/generated/video-transcripts/1HfA9xoKsVE/f6633c89d730d3c54e7a58af5038c31528e707da869328d100520d73c6da1750/d822f94682331ad5/uncertain-segments.json).
- [Фрагменти й докази](../database/generated/video-transcripts/1HfA9xoKsVE/f6633c89d730d3c54e7a58af5038c31528e707da869328d100520d73c6da1750/d822f94682331ad5/analysis/fragments.json).
- [Конфлікти та сумнівні місця](../database/generated/video-transcripts/1HfA9xoKsVE/f6633c89d730d3c54e7a58af5038c31528e707da869328d100520d73c6da1750/d822f94682331ad5/analysis/conflicts.json).

| Перевірений фрагмент | Секунди | theory_block_id | ID запитань |
| --- | --- | --- | --- |
| Безпечна посадка й висадка пасажирів | 702–755 | 1922 | 179, 189, 190, 191, 192, 1580 |
| Пасажиру заборонено відволікати водія | 1072–1081 | 1935, 1936 | 184 |
| Оснащення велосипеда: сигнал, світлоповертачі й фара | 1492–1513 | 1947 | 204, 205 |
| Який вантаж дозволено перевозити велосипедом | 1669–1680 | 1950 | 201 |
| Гужовий віз: світлоповертачі й ліхтарі з лівого боку | 2116–2187 | 1968, 1969 | 218, 219, 220 |
| Вік для навчання автомобілю, мотоциклу та мопеду | 2592–2605 | 2471 | 984, 1748, 1769, 1770 |
| Де проводять початкове навчання водінню | 2726–2760 | 2474 | 978, 982 |
| На дорозі навчає спеціаліст, а не просто досвідчений водій | 2872–2936 | 2475 | 981 |
| Реєстрація механічного транспортного засобу й причепа: 10 діб | 3381–3407 | 2527 | 1768, 2282 |
| Жовта суцільна 1.4: зупинка й стоянка заборонені | 5684–5731 | 3086 | 1451 |

[Перевірка довгих пауз другим локальним ASR](../database/generated/video-transcripts/1HfA9xoKsVE/gap-review.json). Надійного додаткового змістовного тексту не відновлено. Чотири перевірки залишено для людського прослуховування; перекриття 0,66 с на межі 7200 с і 32 слова нульової тривалості позначені у звіті якості.

### Сумарно за лекціями 1–3

Повністю оброблено ASR **3 із 13** лекцій. У первинних транскриптах — сегментів: **3342**, слів: **44320**; розділів YouTube: **70**. Усього 23254.087 с записів.
Перевірені фрагменти: **19**, кандидатні: **256**. Відеопояснення є у **43 різних запитань**. Перевірених прив’язок до теорії: **23**, кандидатних: **398**.

### Перевірки й збереження даних

Точні журнали: [audit.json](../database/generated/video-transcripts/lectures-2-3/audit.json), [API](../database/generated/video-transcripts/lectures-2-3/validation/api-checks.json), [браузер](../database/generated/video-transcripts/lectures-2-3/validation/browser/report.json).
Оригінали обох лекцій повністю декодовано FFmpeg без помилок. Перевірено часові межі, контрольні суми частин і модель/джерело запусків. Відновлення пропускає готові частини.
Цільові frontend/backend-тести, захист до відповіді та під час активного іспиту, production build і чотири ширини браузера перевірено; результати запусків наведені в completion-report.json і progress.json.
Незмінні від початкового знімка: 50 захищених таблиць поза відеоданими. Від окремого знімка після відновлення — 51 таблиця. Усі попередні відеозаписи та 429 захищених файлів першої лекції/експертної перевірки збережені. Нові відеозаписи стосуються тільки №2 і №3.
Окрема розбіжність до відновлення: змінився контрольний відбиток `regulation_progress`, залишилося 502 рядки; остання дата оновлення на момент нового знімка — 15.11.2026 17:39:10,668 (Київ). Причину за доступними знімками не встановлено. Чужий прогрес не відновлювався й не переписувався. Усі подальші браузерні API-запити перехоплені в ізольованому контексті; тести БД повністю відкочені.
Код застосунку, банк, ключі, текст ПДР, чинні пояснення, ілюстрації та персональна історія не редагувалися. Commit і push не виконувалися. Лекції №4–13 не оброблялися.
