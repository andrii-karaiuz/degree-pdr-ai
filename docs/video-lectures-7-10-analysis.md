# Лекції №7–10: локальна обробка

Обсяг: лише №7, №8, №9, №10. Попередні матеріали та персональні дані захищені контрольними сумами.

Використовується наявний локальний large-v3, українська мова, слова й сегменти, контрольні точки по 600 с. Перевірка Codex з кадрами й повторним локальним ASR не є людським прослуховуванням або незалежною експертизою; WER не виміряно.

Тестова БД: `degree_pdr_video_7_10_test`, без реальних профілів, відповідей чи прогресу. У браузері новий профіль, API перехоплено в пам’яті.

## Поточні результати

| № | Тривалість | ASR | Сегменти / слова | Розділи YouTube | Перевірені / кандидатні фрагменти | Запитання | Перевірені / кандидатні прив’язки до теорії |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 7 | 7341.974 с | 100.0% | 925 / 13513 | 52 | 5 / 77 | 14 | 7 / 117 |
| 8 | 6571.834 с | 100.0% | 858 / 12205 | 49 | 5 / 88 | 17 | 6 / 139 |
| 9 | 7128.314 с | 100.0% | 923 / 12996 | 67 | 6 / 83 | 10 | 6 / 115 |
| 10 | 6711.354 с | 100.0% | 889 / 12440 | 84 | 10 / 79 | 14 | 11 / 101 |

### №7. Заняття 7 Розділи 10, 11, 16

YouTube ID: `AuScGp-de0A`. Стан: `complete_asr_partial_review_integrated`.
SHA-256 MP4: `78b5cb22119941f18e5670c01f138fdde60e7fb359c284351f9635cd90afa795`.
- [transcript](../database/generated/video-transcripts/AuScGp-de0A/78b5cb22119941f18e5670c01f138fdde60e7fb359c284351f9635cd90afa795/5d6adf869f1d2fa9/transcript.txt).
- [timed_text](../database/generated/video-transcripts/AuScGp-de0A/78b5cb22119941f18e5670c01f138fdde60e7fb359c284351f9635cd90afa795/5d6adf869f1d2fa9/transcript-timed.txt).
- [segments_and_words](../database/generated/video-transcripts/AuScGp-de0A/78b5cb22119941f18e5670c01f138fdde60e7fb359c284351f9635cd90afa795/5d6adf869f1d2fa9/transcript.json).
- [uncertainties](../database/generated/video-transcripts/AuScGp-de0A/78b5cb22119941f18e5670c01f138fdde60e7fb359c284351f9635cd90afa795/5d6adf869f1d2fa9/uncertain-segments.json).
- [quality](../database/generated/video-transcripts/AuScGp-de0A/78b5cb22119941f18e5670c01f138fdde60e7fb359c284351f9635cd90afa795/5d6adf869f1d2fa9/quality-report.json).
- [youtube_chapters](../database/generated/video-transcripts/AuScGp-de0A/78b5cb22119941f18e5670c01f138fdde60e7fb359c284351f9635cd90afa795/5d6adf869f1d2fa9/analysis/youtube-chapters.txt).
- [fragments](../database/generated/video-transcripts/AuScGp-de0A/78b5cb22119941f18e5670c01f138fdde60e7fb359c284351f9635cd90afa795/5d6adf869f1d2fa9/analysis/fragments.json).
- [question_links](../database/generated/video-transcripts/AuScGp-de0A/78b5cb22119941f18e5670c01f138fdde60e7fb359c284351f9635cd90afa795/5d6adf869f1d2fa9/analysis/question-mappings.json).
- [theory_links](../database/generated/video-transcripts/AuScGp-de0A/78b5cb22119941f18e5670c01f138fdde60e7fb359c284351f9635cd90afa795/5d6adf869f1d2fa9/analysis/theory-mappings.json).
- [conflicts](../database/generated/video-transcripts/AuScGp-de0A/78b5cb22119941f18e5670c01f138fdde60e7fb359c284351f9635cd90afa795/5d6adf869f1d2fa9/analysis/conflicts.json).

Сумнівних сегментів ASR: **188**. Зауважень і можливих конфліктів: **23**; це не кількість доведених застарілих правил.

Перші 204.53 с — початкова пауза відеозустрічі (RMS 3.145), далі привітання й організаційна частина. Файл завершується посеред заключної репліки; відсутні слова не реконструювалися.

Різниця тривалості виділеного аудіо та MP4: -1.0 мс; сегментів/слів поза межами: 0/0; повторів сусідніх сегментів: 1; слів із нульовою тривалістю: 18. Це технічні показники, вони не вимірюють точність розпізнавання або похибку кожного слова. 100% означає оброблення всієї тривалості; сумнівні місця збережено окремо. Практична роздільність перевірених меж близько 1–2 с; суцільне людське прослуховування й еталонне вимірювання WER не проводилися.

Цільових тестів: 44, успіх: True. Браузер: 14 запитань, 7 точних блоків; ширини [320, 390, 768, 1440]. Реальний YouTube: True; автозапуск не вмикався.
[API](../database/generated/video-transcripts/lectures-7-10/validation/AuScGp-de0A/api-checks.json), [браузер](../database/generated/video-transcripts/lectures-7-10/validation/AuScGp-de0A/browser.json), [контроль публікації](../database/generated/video-transcripts/lectures-7-10/validation/AuScGp-de0A-publication-gate.json).

| Перевірений фрагмент | Початок–кінець, с | theory_block_id | Запитання (source_key) |
| --- | --- | --- | --- |
| Перед маневром переконатися в безпеці | 799–812 | 2132 | 10:55, 40:17 |
| Виїзд із прилеглої території: пропуск пішоходів і транспорту | 899–962 | 2133 | 10:9, 40:18, 40:19 |
| Перестроювання та одночасна зміна смуг | 1356–1385 | 2134, 2135 | 10:11, 10:12, 10:13, 10:14 |
| Смуга гальмування та смуга розгону | 2732–2778 | 2152, 2153 | 10:2, 56:1 |
| Затор за перехрестям: не вїжджати навіть на зелене | 5167–5184 | 2292 | 16.1:21, 16.1:28, 16.2:72 |

### №8. Заняття 8 Розділи 12, 13, 14, 15

YouTube ID: `iWli9Iwd9SQ`. Стан: `complete_asr_partial_review_integrated`.
SHA-256 MP4: `042ee489b7df8ffdc1b24848587873452c5bde31bdd26df52c9e09a5c2de2ad6`.
- [transcript](../database/generated/video-transcripts/iWli9Iwd9SQ/042ee489b7df8ffdc1b24848587873452c5bde31bdd26df52c9e09a5c2de2ad6/00f55d9963ef6a90/transcript.txt).
- [timed_text](../database/generated/video-transcripts/iWli9Iwd9SQ/042ee489b7df8ffdc1b24848587873452c5bde31bdd26df52c9e09a5c2de2ad6/00f55d9963ef6a90/transcript-timed.txt).
- [segments_and_words](../database/generated/video-transcripts/iWli9Iwd9SQ/042ee489b7df8ffdc1b24848587873452c5bde31bdd26df52c9e09a5c2de2ad6/00f55d9963ef6a90/transcript.json).
- [uncertainties](../database/generated/video-transcripts/iWli9Iwd9SQ/042ee489b7df8ffdc1b24848587873452c5bde31bdd26df52c9e09a5c2de2ad6/00f55d9963ef6a90/uncertain-segments.json).
- [quality](../database/generated/video-transcripts/iWli9Iwd9SQ/042ee489b7df8ffdc1b24848587873452c5bde31bdd26df52c9e09a5c2de2ad6/00f55d9963ef6a90/quality-report.json).
- [youtube_chapters](../database/generated/video-transcripts/iWli9Iwd9SQ/042ee489b7df8ffdc1b24848587873452c5bde31bdd26df52c9e09a5c2de2ad6/00f55d9963ef6a90/analysis/youtube-chapters.txt).
- [fragments](../database/generated/video-transcripts/iWli9Iwd9SQ/042ee489b7df8ffdc1b24848587873452c5bde31bdd26df52c9e09a5c2de2ad6/00f55d9963ef6a90/analysis/fragments.json).
- [question_links](../database/generated/video-transcripts/iWli9Iwd9SQ/042ee489b7df8ffdc1b24848587873452c5bde31bdd26df52c9e09a5c2de2ad6/00f55d9963ef6a90/analysis/question-mappings.json).
- [theory_links](../database/generated/video-transcripts/iWli9Iwd9SQ/042ee489b7df8ffdc1b24848587873452c5bde31bdd26df52c9e09a5c2de2ad6/00f55d9963ef6a90/analysis/theory-mappings.json).
- [conflicts](../database/generated/video-transcripts/iWli9Iwd9SQ/042ee489b7df8ffdc1b24848587873452c5bde31bdd26df52c9e09a5c2de2ad6/00f55d9963ef6a90/analysis/conflicts.json).

Сумнівних сегментів ASR: **154**. Зауважень і можливих конфліктів: **30**; це не кількість доведених застарілих правил.

Різниця тривалості виділеного аудіо та MP4: -1.0 мс; сегментів/слів поза межами: 0/0; повторів сусідніх сегментів: 1; слів із нульовою тривалістю: 22. Це технічні показники, вони не вимірюють точність розпізнавання або похибку кожного слова. 100% означає оброблення всієї тривалості; сумнівні місця збережено окремо. Практична роздільність перевірених меж близько 1–2 с; суцільне людське прослуховування й еталонне вимірювання WER не проводилися.

Цільових тестів: 44, успіх: True. Браузер: 17 запитань, 6 точних блоків; ширини [320, 390, 768, 1440]. Реальний YouTube: True; автозапуск не вмикався.
[API](../database/generated/video-transcripts/lectures-7-10/validation/iWli9Iwd9SQ/api-checks.json), [браузер](../database/generated/video-transcripts/lectures-7-10/validation/iWli9Iwd9SQ/browser.json), [контроль публікації](../database/generated/video-transcripts/lectures-7-10/validation/iWli9Iwd9SQ-publication-gate.json).

| Перевірений фрагмент | Початок–кінець, с | theory_block_id | Запитання (source_key) |
| --- | --- | --- | --- |
| У темряві зупинитися в межах видимості дороги | 1418–1475 | 2178 | 12:15, 12:31, 12:32, 35:4 |
| Буксирування: максимум 50 км/год | 2277–2325 | 2193 | 12:9, 12:10, 12:33 |
| Зустрічний розїзд: перешкода та крутий схил | 3293–3337 | 2221 | 13:3, 13:4, 13:12, 13:13 |
| Водієві, якого обганяють, не можна перешкоджати | 3976–3993 | 2228 | 14:36, 35:116, 55:1 |
| Не зупинятися на переході та ближче 10 м з обох боків | 5534–5564 | 2255, 2259 | 15:8, 15:30, 15:75 |

### №9. Заняття 9 Розділи 17, 18, 19, 20, 21, 22

YouTube ID: `YULfWHqTo_U`. Стан: `complete_asr_partial_review_integrated`.
SHA-256 MP4: `77cf21c9ffc66f6194b7b845e331f28b12ecc02e9f9322c90aeb6f7ad4bc2262`.
- [transcript](../database/generated/video-transcripts/YULfWHqTo_U/77cf21c9ffc66f6194b7b845e331f28b12ecc02e9f9322c90aeb6f7ad4bc2262/4f18c39cf12b34b5/transcript.txt).
- [timed_text](../database/generated/video-transcripts/YULfWHqTo_U/77cf21c9ffc66f6194b7b845e331f28b12ecc02e9f9322c90aeb6f7ad4bc2262/4f18c39cf12b34b5/transcript-timed.txt).
- [segments_and_words](../database/generated/video-transcripts/YULfWHqTo_U/77cf21c9ffc66f6194b7b845e331f28b12ecc02e9f9322c90aeb6f7ad4bc2262/4f18c39cf12b34b5/transcript.json).
- [uncertainties](../database/generated/video-transcripts/YULfWHqTo_U/77cf21c9ffc66f6194b7b845e331f28b12ecc02e9f9322c90aeb6f7ad4bc2262/4f18c39cf12b34b5/uncertain-segments.json).
- [quality](../database/generated/video-transcripts/YULfWHqTo_U/77cf21c9ffc66f6194b7b845e331f28b12ecc02e9f9322c90aeb6f7ad4bc2262/4f18c39cf12b34b5/quality-report.json).
- [youtube_chapters](../database/generated/video-transcripts/YULfWHqTo_U/77cf21c9ffc66f6194b7b845e331f28b12ecc02e9f9322c90aeb6f7ad4bc2262/4f18c39cf12b34b5/analysis/youtube-chapters.txt).
- [fragments](../database/generated/video-transcripts/YULfWHqTo_U/77cf21c9ffc66f6194b7b845e331f28b12ecc02e9f9322c90aeb6f7ad4bc2262/4f18c39cf12b34b5/analysis/fragments.json).
- [question_links](../database/generated/video-transcripts/YULfWHqTo_U/77cf21c9ffc66f6194b7b845e331f28b12ecc02e9f9322c90aeb6f7ad4bc2262/4f18c39cf12b34b5/analysis/question-mappings.json).
- [theory_links](../database/generated/video-transcripts/YULfWHqTo_U/77cf21c9ffc66f6194b7b845e331f28b12ecc02e9f9322c90aeb6f7ad4bc2262/4f18c39cf12b34b5/analysis/theory-mappings.json).
- [conflicts](../database/generated/video-transcripts/YULfWHqTo_U/77cf21c9ffc66f6194b7b845e331f28b12ecc02e9f9322c90aeb6f7ad4bc2262/4f18c39cf12b34b5/analysis/conflicts.json).

Сумнівних сегментів ASR: **165**. Зауважень і можливих конфліктів: **18**; це не кількість доведених застарілих правил.

На початку довге очікування зустрічі до привітання 353.14 с, після нього пауза до 513.25 с; наприкінці запис обривається на організаційній фразі. Таблиці спеціальних габаритно-вагових умов 22.5 викладач свідомо не розбирає. Повний ASR не означає, що лекція охоплює весь нормативний матеріал розділу 22.

Різниця тривалості виділеного аудіо та MP4: -1.0 мс; сегментів/слів поза межами: 0/0; повторів сусідніх сегментів: 0; слів із нульовою тривалістю: 25. Це технічні показники, вони не вимірюють точність розпізнавання або похибку кожного слова. 100% означає оброблення всієї тривалості; сумнівні місця збережено окремо. Практична роздільність перевірених меж близько 1–2 с; суцільне людське прослуховування й еталонне вимірювання WER не проводилися.

Цільових тестів: 51, успіх: True. Браузер: 10 запитань, 6 точних блоків; ширини [320, 390, 768, 1440]. Реальний YouTube: True; автозапуск не вмикався.
[API](../database/generated/video-transcripts/lectures-7-10/validation/YULfWHqTo_U/api-checks.json), [браузер](../database/generated/video-transcripts/lectures-7-10/validation/YULfWHqTo_U/browser.json), [контроль публікації](../database/generated/video-transcripts/lectures-7-10/validation/YULfWHqTo_U-publication-gate.json).

| Перевірений фрагмент | Початок–кінець, с | theory_block_id | Запитання (source_key) |
| --- | --- | --- | --- |
| Дати маршрутному транспорту розпочати рух у населеному пункті | 1580–1605 | 2322 | 17:7 |
| Сусідній автомобіль сповільнився перед переходом | 2628–2651 | 2327 | 18:5, 18:10 |
| Погіршення видимості й засліплення водія | 4229–4261 | 2343 | 19:2, 19:13, 19:30 |
| Один ряд через переїзд без визначених смуг | 5102–5118 | 2357 | 20:3 |
| Рух і повністю зачинені двері | 5749–5780 | 2379 | 21:4 |
| Позначення вантажу, що виступає | 6957–6981 | 2415 | 22:1, 22:2 |

### №10. Заняття 10 Розділи 23, 25, 26, 27, 28, 29, 3

YouTube ID: `i4uReojV6OM`. Стан: `complete_asr_partial_review_integrated`.
SHA-256 MP4: `9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea`.
- [transcript](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/transcript.txt).
- [timed_text](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/transcript-timed.txt).
- [segments_and_words](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/transcript.json).
- [uncertainties](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/uncertain-segments.json).
- [quality](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/quality-report.json).
- [youtube_chapters](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/analysis/youtube-chapters.txt).
- [fragments](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/analysis/fragments.json).
- [question_links](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/analysis/question-mappings.json).
- [theory_links](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/analysis/theory-mappings.json).
- [conflicts](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/analysis/conflicts.json).
- [candidate_gap_recovery](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/transcript-with-recovery.json).
- [candidate_intra_segment_supplement](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/intra-segment-supplements.json).
- [text_with_candidate_supplements](../database/generated/video-transcripts/i4uReojV6OM/9336cdbd3c93677d6d3aef7b1f7b7fe684a12355bc407e547471d8de10f0f0ea/d32e689c7f87f924/transcript-with-supplements.txt).

Сумнівних сегментів ASR: **213**. Зауважень і можливих конфліктів: **21**; це не кількість доведених застарілих правил.

Перші 346.19 с — очікування зустрічі, далі довга організаційна частина; розділ 23 починається від 1460 с. Первинний ASR пропустив початок 26.3 усередині розтягнутого слова: відновлені secondary-medium слова збережено окремо як candidate-доповнення. Ще п’ять часових прогалин додано до окремої candidate-компіляції. Первинний транскрипт не перезаписаний, доповнення не публікуються. Пункт 29.2 викладач не розбирає.

Різниця тривалості виділеного аудіо та MP4: -1.0 мс; сегментів/слів поза межами: 0/0; повторів сусідніх сегментів: 0; слів із нульовою тривалістю: 18. Це технічні показники, вони не вимірюють точність розпізнавання або похибку кожного слова. 100% означає оброблення всієї тривалості; сумнівні місця збережено окремо. Практична роздільність перевірених меж близько 1–2 с; суцільне людське прослуховування й еталонне вимірювання WER не проводилися.

Цільових тестів: 51, успіх: True. Браузер: 14 запитань, 11 точних блоків; ширини [320, 390, 768, 1440]. Реальний YouTube: True; автозапуск не вмикався.
[API](../database/generated/video-transcripts/lectures-7-10/validation/i4uReojV6OM/api-checks.json), [браузер](../database/generated/video-transcripts/lectures-7-10/validation/i4uReojV6OM/browser.json), [контроль публікації](../database/generated/video-transcripts/lectures-7-10/validation/i4uReojV6OM-publication-gate.json).

| Перевірений фрагмент | Початок–кінець, с | theory_block_id | Запитання (source_key) |
| --- | --- | --- | --- |
| Відстані при буксируванні та позначення троса | 2597–2638 | 2449 | 23:2, 23:13 |
| Несправне кермове керування | 2839–2860 | 2454 | 23:10, 23:18 |
| Колона без супроводження: один ряд праворуч | 3594–3604 | 2485 | 25:5 |
| Групи до п’яти транспортних засобів | 3684–3702 | 2487 | 25:5 |
| Пішоходи в житловій та пішохідній зоні | 3904–3940 | 2490 | 26:6, 26:9, 26:10 |
| Вимушена зупинка: позначення й прибирання праворуч | 4783–4807 | 2512 | 27:13 |
| Утруднений роз’їзд: на спуску дати дорогу | 4873–4886 | 2514 | 28:2, 28:3 |
| Документи водія для міжнародного руху | 5259–5284 | 2522, 2523 | 29:1 |
| Нерухоме авто із синім маячком: 40 км/год та регулювальник | 6326–6356 | 1869 | 3:3 |
| Оранжевий маячок не надає переваги | 6383–6406 | 1871 | 3:16 |

### Прогрес за лекціями №1–10

Повний ASR завершено для 10 лекцій. Сегментів: 9916; слів: 135894; розділів YouTube: 427. Перевірених фрагментів: 65; різних запитань із опублікованими відеопоясненнями: 144.

[Контрольні точки й контрольні суми](../database/generated/video-transcripts/lectures-7-10/progress.json).
[Аудит незмінності](../database/generated/video-transcripts/lectures-7-10/audit.json).
Усі тести виконуються ізольовано, без записів прогресу реального користувача.
[Аудит паралельної активності користувача](../database/generated/video-transcripts/lectures-7-10/personal-data-audit-investigation.json): користувач підтвердив два пошукові запуски 16.11.2026 близько 09:18 за Києвом. Додано 2 learning_run і 21 learning_run_question; контрольні суми всіх попередніх рядків збігаються з початковим відбитком. Початковий відбиток не перезаписувався, персональні записи не відновлювалися. Аудит зберігає різницю повних таблиць. Пізнішу активність перевіряє окремими агрегатними запитами лише на читання: усі рядки до початкової часової межі повинні мати незмінні кількість і контрольну суму. Нові події не позначаються індивідуально підтвердженими користувачем; їх кількість наведено в read_only_observed_append_only_activity. Редагування або видалення попередніх рядків спричинить помилку.
[Frontend-тести, TypeScript і production build](../database/generated/video-transcripts/lectures-7-10/frontend-checks.json).
Commit і push не виконувалися. Нові матеріали №11–13 не оброблялися.
