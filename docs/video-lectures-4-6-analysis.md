# Лекції №4–6: локальна обробка

Обсяг цього завдання — №4, №5, №6. Згадки «обидві» трактуються відповідно до
явного переліку трьох номерів. №1–3 та №7–13 не обробляються повторно.

| № | Назва | YouTube ID | Очікувана тривалість |
| --- | --- | --- | --- |
| 4 | Заняття 4 Розділи 33.1, 33.2, 33.4 | aa6Pmj6Lnss | 7617 с |
| 5 | Заняття 5 Розділи 33.3, 33.6, 9 | 4n0C-D6cSfQ | 7187 с |
| 6 | Заняття 6 Розділи 33.5, 8 | B5EIYGHOIHw | 6563 с |

## Контрольні точки та відновлення

Стан: `database/generated/video-transcripts/lectures-4-6/progress.json`.
Стабільний покажчик запуску: `<youtube_id>/analysis-manifest.json`.
Результати: `<youtube_id>/<sha256 MP4>/<підпис запуску>/`.
Оригінали: `database/local-media/video-lectures/originals/04–06-<youtube_id>.mp4`.
Великі локальні файли виключені з Git.

```powershell
.venv/Scripts/python -X utf8 database/scripts/video_lectures_4_6.py --lecture 4 --action prepare
database/local-media/asr-venv/Scripts/python -X utf8 database/scripts/video_lectures_4_6.py --lecture 4 --action transcribe
```

Для №5 і №6 змінюється лише номер. Готові `chunks/NNNN.json` пропускаються.
Повторна підготовка не перезаписує існуючі транскрипти або редакторські плани.
Ручні прив’язки зберігаються в `editorial-plan.json` і `review-annotations.json`.

## Ізоляція та персональні дані

Окрема БД `degree_pdr_video_4_6_test` містить схему та публічні довідкові дані.
Користувацькі таблиці не експортуються: профілі, історія, відповіді, закладки,
іспити, налаштування та прогрес залишаються порожніми. Тести пишуть лише в цю
БД. Браузер використовує новий контекст, production UI і перехоплення API в
пам’яті; live backend не викликається. Відтворення YouTube перевіряється окремо
без коду застосунку та підключення до БД.

Первинний відбиток робочих таблиць і всіх матеріалів №1–3 зберігається в
`protected-baseline.json`. Аудит не відновлює та не перезаписує чужий прогрес.

Дослідження `regulation_progress`: у тестовій БД відтворено зміну `updated_at`
після повторного збереження того самого `block_id`. Читач теорії автоматично
надсилає PUT при видимості пункту та закритті/переході сторінки; UPSERT завжди
оновлює часову мітку. Це можливий механізм зміни відбитка без зміни позиції.
Конкретний історичний запит не встановлено: SQL-журналювання було вимкнене.
Факти й обмеження: `progress-investigation.json`. Прогрес користувача не змінено.

## Якість і статус перевірки

Використовується наявний локальний faster-whisper large-v3: українська мова,
слова й сегменти з часовими мітками, частини по 600 с, перекриття 3 с.
Нові зображення не генеруються. MP4 отримуються з дозволеного відкритого
YouTube без cookies, входу, обходу DRM або зовнішньої транскрибації.

`verified` означає документовану змістову перевірку Codex: текст норми,
запитання з усіма відповідями, наявна ілюстрація, кадри оригіналу та повторний
локальний ASR короткого аудіо. Це не незалежна експертиза викладача і не
людське прослуховування. WER та точність кожного слова не заявляються без
еталонного вимірювання. Неперевірені фрагменти залишаються приватними кандидатами.

Публікація в робочу БД дозволяється лише після перевірок ізольованого імпорту
та контрольного відбитка саме тих анотацій, які пройшли перевірку.

## Поточні результати

| № | Тривалість | ASR | Сегменти / слова | Розділи YouTube | Перевірені / кандидатні фрагменти | Запитання | Перевірені / кандидатні прив’язки до теорії |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | 7617.44 с | 100.0% | 1128 / 14703 | 40 | 8 / 86 | 12 | 8 / 178 |
| 5 | 7187.4 с | 100.0% | 924 / 13389 | 35 | 6 / 82 | 16 | 13 / 194 |
| 6 | 6562.654 с | 100.0% | 927 / 12328 | 30 | 6 / 95 | 18 | 7 / 199 |

### №4. Заняття 4 Розділи 33.1, 33.2, 33.4

YouTube ID: `aa6Pmj6Lnss`. Стан: `complete_asr_partial_review_integrated`.
SHA-256 MP4: `5cc6acd9ddf0c181a29aeb86b624676ff3ebf6afce206fd58d3f4dc0fabc616e`.
- [transcript](../database/generated/video-transcripts/aa6Pmj6Lnss/5cc6acd9ddf0c181a29aeb86b624676ff3ebf6afce206fd58d3f4dc0fabc616e/74e9a1a59a119acc/transcript.txt).
- [timed_text](../database/generated/video-transcripts/aa6Pmj6Lnss/5cc6acd9ddf0c181a29aeb86b624676ff3ebf6afce206fd58d3f4dc0fabc616e/74e9a1a59a119acc/transcript-timed.txt).
- [segments_and_words](../database/generated/video-transcripts/aa6Pmj6Lnss/5cc6acd9ddf0c181a29aeb86b624676ff3ebf6afce206fd58d3f4dc0fabc616e/74e9a1a59a119acc/transcript.json).
- [uncertainties](../database/generated/video-transcripts/aa6Pmj6Lnss/5cc6acd9ddf0c181a29aeb86b624676ff3ebf6afce206fd58d3f4dc0fabc616e/74e9a1a59a119acc/uncertain-segments.json).
- [quality](../database/generated/video-transcripts/aa6Pmj6Lnss/5cc6acd9ddf0c181a29aeb86b624676ff3ebf6afce206fd58d3f4dc0fabc616e/74e9a1a59a119acc/quality-report.json).
- [youtube_chapters](../database/generated/video-transcripts/aa6Pmj6Lnss/5cc6acd9ddf0c181a29aeb86b624676ff3ebf6afce206fd58d3f4dc0fabc616e/74e9a1a59a119acc/analysis/youtube-chapters.txt).
- [fragments](../database/generated/video-transcripts/aa6Pmj6Lnss/5cc6acd9ddf0c181a29aeb86b624676ff3ebf6afce206fd58d3f4dc0fabc616e/74e9a1a59a119acc/analysis/fragments.json).
- [question_links](../database/generated/video-transcripts/aa6Pmj6Lnss/5cc6acd9ddf0c181a29aeb86b624676ff3ebf6afce206fd58d3f4dc0fabc616e/74e9a1a59a119acc/analysis/question-mappings.json).
- [theory_links](../database/generated/video-transcripts/aa6Pmj6Lnss/5cc6acd9ddf0c181a29aeb86b624676ff3ebf6afce206fd58d3f4dc0fabc616e/74e9a1a59a119acc/analysis/theory-mappings.json).
- [conflicts](../database/generated/video-transcripts/aa6Pmj6Lnss/5cc6acd9ddf0c181a29aeb86b624676ff3ebf6afce206fd58d3f4dc0fabc616e/74e9a1a59a119acc/analysis/conflicts.json).

Сумнівних сегментів ASR: **203**. Зауважень і можливих конфліктів: **21**; це не кількість доведених застарілих правил.

Різниця тривалості виділеного аудіо та MP4: -7.0 мс; сегментів/слів поза межами: 0/0; повторів сусідніх сегментів: 0; слів із нульовою тривалістю: 39. Це технічні показники, вони не вимірюють точність розпізнавання або похибку кожного слова. 100% означає оброблення всієї тривалості; сумнівні місця збережено окремо. Практична роздільність перевірених меж близько 1–2 с; суцільне людське прослуховування й еталонне вимірювання WER не проводилися.

Цільових тестів: 45, успіх: True. Браузер: 12 запитань, 6 точних блоків; ширини [320, 390, 768, 1440]. Реальний YouTube: True; автозапуск не вмикався.
[API](../database/generated/video-transcripts/lectures-4-6/validation/aa6Pmj6Lnss/api-checks.json), [браузер](../database/generated/video-transcripts/lectures-4-6/validation/aa6Pmj6Lnss/browser.json), [контроль публікації](../database/generated/video-transcripts/lectures-4-6/validation/aa6Pmj6Lnss-publication-gate.json).

Перша спроба YouTube №4 завершилася HTML5-помилкою 5; причина не встановлена. Після завершення паралельного ASR повторна ізольована перевірка пройшла. [Початковий результат збережено](../database/generated/video-transcripts/lectures-4-6/validation/youtube-isolated/aa6Pmj6Lnss-attempt-1.json).

| Перевірений фрагмент | Початок–кінець, с | theory_block_id | Запитання (source_key) |
| --- | --- | --- | --- |
| Дорожні знаки мають перевагу перед розміткою | 403–414 | 1983 | 8.2:4, 34:31, 40:24 |
| Тимчасовий знак має перевагу перед постійним | 470–549 | 1984 | 8.2:5 |
| Де розміщують тимчасові дорожні знаки | 576–597 | 1984 | 8.2:6 |
| Жовтий щит: як розпізнати тимчасовий знак | 605–675 | 1984 | 8.2:2 |
| Призначення попереджувальних знаків | 1400–1432 | 1997 | 8.2:7 |
| Відстані до небезпечної ділянки: 50–100 та 150–300 м | 1431–1455 | 2718 | 33:336, 33:337 |
| Напрямок повороту й об’їзду перешкоди | 1959–2010 | 2678 | 33:191 |
| Повторна зупинка біля STOP після попутного автомобіля | 5700–5770 | 2730 | 33:306, 33:308 |

### №5. Заняття 5 Розділи 33.3, 33.6, 9

YouTube ID: `4n0C-D6cSfQ`. Стан: `complete_asr_partial_review_integrated`.
SHA-256 MP4: `9cbef2aa57a401b5f07b1d3a5a9f7c95c7dd3c76d81d838e0437a9bd4d1493a4`.
- [transcript](../database/generated/video-transcripts/4n0C-D6cSfQ/9cbef2aa57a401b5f07b1d3a5a9f7c95c7dd3c76d81d838e0437a9bd4d1493a4/f055a9993af297cc/transcript.txt).
- [timed_text](../database/generated/video-transcripts/4n0C-D6cSfQ/9cbef2aa57a401b5f07b1d3a5a9f7c95c7dd3c76d81d838e0437a9bd4d1493a4/f055a9993af297cc/transcript-timed.txt).
- [segments_and_words](../database/generated/video-transcripts/4n0C-D6cSfQ/9cbef2aa57a401b5f07b1d3a5a9f7c95c7dd3c76d81d838e0437a9bd4d1493a4/f055a9993af297cc/transcript.json).
- [uncertainties](../database/generated/video-transcripts/4n0C-D6cSfQ/9cbef2aa57a401b5f07b1d3a5a9f7c95c7dd3c76d81d838e0437a9bd4d1493a4/f055a9993af297cc/uncertain-segments.json).
- [quality](../database/generated/video-transcripts/4n0C-D6cSfQ/9cbef2aa57a401b5f07b1d3a5a9f7c95c7dd3c76d81d838e0437a9bd4d1493a4/f055a9993af297cc/quality-report.json).
- [youtube_chapters](../database/generated/video-transcripts/4n0C-D6cSfQ/9cbef2aa57a401b5f07b1d3a5a9f7c95c7dd3c76d81d838e0437a9bd4d1493a4/f055a9993af297cc/analysis/youtube-chapters.txt).
- [fragments](../database/generated/video-transcripts/4n0C-D6cSfQ/9cbef2aa57a401b5f07b1d3a5a9f7c95c7dd3c76d81d838e0437a9bd4d1493a4/f055a9993af297cc/analysis/fragments.json).
- [question_links](../database/generated/video-transcripts/4n0C-D6cSfQ/9cbef2aa57a401b5f07b1d3a5a9f7c95c7dd3c76d81d838e0437a9bd4d1493a4/f055a9993af297cc/analysis/question-mappings.json).
- [theory_links](../database/generated/video-transcripts/4n0C-D6cSfQ/9cbef2aa57a401b5f07b1d3a5a9f7c95c7dd3c76d81d838e0437a9bd4d1493a4/f055a9993af297cc/analysis/theory-mappings.json).
- [conflicts](../database/generated/video-transcripts/4n0C-D6cSfQ/9cbef2aa57a401b5f07b1d3a5a9f7c95c7dd3c76d81d838e0437a9bd4d1493a4/f055a9993af297cc/analysis/conflicts.json).

Сумнівних сегментів ASR: **150**. Зауважень і можливих конфліктів: **20**; це не кількість доведених застарілих правил.

Різниця тривалості виділеного аудіо та MP4: -7.0 мс; сегментів/слів поза межами: 0/0; повторів сусідніх сегментів: 0; слів із нульовою тривалістю: 41. Це технічні показники, вони не вимірюють точність розпізнавання або похибку кожного слова. 100% означає оброблення всієї тривалості; сумнівні місця збережено окремо. Практична роздільність перевірених меж близько 1–2 с; суцільне людське прослуховування й еталонне вимірювання WER не проводилися.

Цільових тестів: 45, успіх: True. Браузер: 16 запитань, 12 точних блоків; ширини [320, 390, 768, 1440]. Реальний YouTube: True; автозапуск не вмикався.
[API](../database/generated/video-transcripts/lectures-4-6/validation/4n0C-D6cSfQ/api-checks.json), [браузер](../database/generated/video-transcripts/lectures-4-6/validation/4n0C-D6cSfQ/browser.json), [контроль публікації](../database/generated/video-transcripts/lectures-4-6/validation/4n0C-D6cSfQ-publication-gate.json).

| Перевірений фрагмент | Початок–кінець, с | theory_block_id | Запитання (source_key) |
| --- | --- | --- | --- |
| Причіп легкового автомобіля та буксирування під знаком 3.4 | 1568–1665 | 2746, 2799 | 33:316, 33:317, 33:318 |
| Обгін заборонено та виняток для поодиноких ТЗ | 3283–3311 | 2772, 2773 | 33:273, 33:289, 33:290 |
| Телефон аварійної служби та звичайний телефон | 5234–5268 | 2994, 3003 | 33:102 |
| Кольори паливних символів і зарядки електромобілів | 5299–5368 | 2998, 2999, 3000, 3001, 3002 | 33:99, 33:100, 33:103 |
| Завчасний сигнал: 50–100 м та 150–200 м | 6184–6248 | 2099 | 9:21, 9:22, 9:23, 40:14 |
| Коли припиняти сигнал покажчиком і рукою | 6248–6282 | 2099 | 40:15, 40:16 |

### №6. Заняття 6 Розділи 33.5, 8

YouTube ID: `B5EIYGHOIHw`. Стан: `complete_asr_partial_review_integrated`.
SHA-256 MP4: `2d7ea20980b6f5e407f3fce8e6e0464952c0ad5661b3fa533c942dea34c4c505`.
- [transcript](../database/generated/video-transcripts/B5EIYGHOIHw/2d7ea20980b6f5e407f3fce8e6e0464952c0ad5661b3fa533c942dea34c4c505/9d4e050473fe66a9/transcript.txt).
- [timed_text](../database/generated/video-transcripts/B5EIYGHOIHw/2d7ea20980b6f5e407f3fce8e6e0464952c0ad5661b3fa533c942dea34c4c505/9d4e050473fe66a9/transcript-timed.txt).
- [segments_and_words](../database/generated/video-transcripts/B5EIYGHOIHw/2d7ea20980b6f5e407f3fce8e6e0464952c0ad5661b3fa533c942dea34c4c505/9d4e050473fe66a9/transcript.json).
- [uncertainties](../database/generated/video-transcripts/B5EIYGHOIHw/2d7ea20980b6f5e407f3fce8e6e0464952c0ad5661b3fa533c942dea34c4c505/9d4e050473fe66a9/uncertain-segments.json).
- [quality](../database/generated/video-transcripts/B5EIYGHOIHw/2d7ea20980b6f5e407f3fce8e6e0464952c0ad5661b3fa533c942dea34c4c505/9d4e050473fe66a9/quality-report.json).
- [youtube_chapters](../database/generated/video-transcripts/B5EIYGHOIHw/2d7ea20980b6f5e407f3fce8e6e0464952c0ad5661b3fa533c942dea34c4c505/9d4e050473fe66a9/analysis/youtube-chapters.txt).
- [fragments](../database/generated/video-transcripts/B5EIYGHOIHw/2d7ea20980b6f5e407f3fce8e6e0464952c0ad5661b3fa533c942dea34c4c505/9d4e050473fe66a9/analysis/fragments.json).
- [question_links](../database/generated/video-transcripts/B5EIYGHOIHw/2d7ea20980b6f5e407f3fce8e6e0464952c0ad5661b3fa533c942dea34c4c505/9d4e050473fe66a9/analysis/question-mappings.json).
- [theory_links](../database/generated/video-transcripts/B5EIYGHOIHw/2d7ea20980b6f5e407f3fce8e6e0464952c0ad5661b3fa533c942dea34c4c505/9d4e050473fe66a9/analysis/theory-mappings.json).
- [conflicts](../database/generated/video-transcripts/B5EIYGHOIHw/2d7ea20980b6f5e407f3fce8e6e0464952c0ad5661b3fa533c942dea34c4c505/9d4e050473fe66a9/analysis/conflicts.json).

Сумнівних сегментів ASR: **155**. Зауважень і можливих конфліктів: **20**; це не кількість доведених застарілих правил.

Запис починається посеред пояснення; попередні теми та вступ не реконструювалися.

Різниця тривалості виділеного аудіо та MP4: -1.0 мс; сегментів/слів поза межами: 0/0; повторів сусідніх сегментів: 0; слів із нульовою тривалістю: 23. Це технічні показники, вони не вимірюють точність розпізнавання або похибку кожного слова. 100% означає оброблення всієї тривалості; сумнівні місця збережено окремо. Практична роздільність перевірених меж близько 1–2 с; суцільне людське прослуховування й еталонне вимірювання WER не проводилися.

Цільових тестів: 45, успіх: True. Браузер: 18 запитань, 7 точних блоків; ширини [320, 390, 768, 1440]. Реальний YouTube: True; автозапуск не вмикався.
[API](../database/generated/video-transcripts/lectures-4-6/validation/B5EIYGHOIHw/api-checks.json), [браузер](../database/generated/video-transcripts/lectures-4-6/validation/B5EIYGHOIHw/browser.json), [контроль публікації](../database/generated/video-transcripts/lectures-4-6/validation/B5EIYGHOIHw-publication-gate.json).

| Перевірений фрагмент | Початок–кінець, с | theory_block_id | Запитання (source_key) |
| --- | --- | --- | --- |
| Смуга для аварійної зупинки при відмові гальм | 1477–1492 | 2883 | 33:146 |
| Сигнали регулювальника мають перевагу над світлофорами й знаками | 3647–3662 | 1992 | 8.1:82, 8.1:84, 8.1:2, 8.1:6, 8.1:9, 8.1:19, 60:4 |
| Збоку регулювальника: авто прямо/праворуч, трамвай прямо | 3900–3942 | 2063 | 8.1:2, 8.1:6, 8.1:9, 8.1:19, 60:4 |
| Т-подібний трамвайний світлофор | 5663–5721 | 2051, 2052 | 8.1:15, 8.1:17, 60:2, 60:3 |
| Контурні стрілки на червоному й жовтому | 5772–5825 | 2045 | 8.1:59, 8.1:61 |
| Табличка із зеленою стрілкою: крайня смуга й пропуск учасників | 6042–6105 | 2042 | 8.1:65, 8.1:66, 16.1:10, 16.1:11 |

### Прогрес за лекціями №1–6

Повний ASR завершено для 6 лекцій. Сегментів: 6321; слів: 84740; розділів YouTube: 175. Перевірених фрагментів: 39; різних запитань із опублікованими відеопоясненнями: 89.

[Контрольні точки й контрольні суми](../database/generated/video-transcripts/lectures-4-6/progress.json).
[Аудит незмінності](../database/generated/video-transcripts/lectures-4-6/audit.json).
[Дослідження зміни відбитка прогресу](../database/generated/video-transcripts/lectures-4-6/progress-investigation.json).
[Перехресні уточнення зауважень](../database/generated/video-transcripts/lectures-4-6/cross-lecture-review-clarifications.json): для 5.74 локальний текст прямо встановлює поріг 1000 м; попереднє зауваження №4 про контекст не доводить застарілості цієї норми. Кандидатний статус цього уривка не змінювався.
Спільна frontend-перевірка: 27 тестів, TypeScript без помилок і production build. Усі браузерні API-запити перехоплюються в пам’яті; синтетичні записи створюються тільки в окремій тестовій БД й відкочуються.
[Frontend-тести](../database/generated/video-transcripts/lectures-4-6/frontend-tests.log), [TypeScript](../database/generated/video-transcripts/lectures-4-6/typescript.log), [production build](../database/generated/video-transcripts/lectures-4-6/production-build.log). Повне декодування кожного MP4 завершилося без помилок. Відновлення пропустило всі готові частини: 13/12/11 відповідно.
Commit і push не виконувалися. Нові матеріали №7–13 не оброблялися.
