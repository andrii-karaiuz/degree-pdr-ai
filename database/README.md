# Дані та PostgreSQL

Локальну тестову БД вже налаштовано: [запуск, структура й результати імпорту](LOCAL_POSTGRES.md).
Адреса `127.0.0.1:55432`, БД `degree_pdr_ai`: 2 330 активних запитань і 2 неактивні
зовнішні підтвердження. Дані й міграції перевірено реальним повторним імпортом.

Актуальний підсумок: [контроль якості й підготовка до імпорту](QUALITY_RELEASE.md).
Фінальний локальний банк — `generated/quality-release/final-release/bank.json`:
2 330 записів прийнято для загального тренування за QC, 2 зовнішні відповіді
залишені неактивними. Нижче описано також попередні етапи роботи.

Цей каталог містить SQL-схему та окремий інструмент роботи з даними; frontend і
backend тут не створюються. Стан джерел і обмеження: [дослідження](../docs/official-bank-research.md).

Після отримання оригіналів перевірено локальну вибірку з 10 запитань:
[аналіз PDF і нова команда `sample`](../docs/pdf-sample-analysis.md).
Ключ вибірки прочитано візуально зі скану, а не автоматично розпізнано як текст.

Для обробки кількох розділів додано [пакетний парсер та OCR ключа](BATCH.md).
Він зберігає окремий JSON кожного розділу та явні статуси неоднозначних записів.

```text
database/
  migrations/001_initial.sql   PostgreSQL: таблиці, зв’язки, тригери, представлення
  scripts/import_official.py   extract, crop, validate, load
  templates/reviewed_bundle.json  порожній шаблон, не тестовий банк
  tests/test_import.py         технічні перевірки цілісності без даних ПДР
  sources.json                офіційні посилання та стан перевірки
  requirements*.txt           залежності інструмента
  raw/                        оригінальні PDF, ігноруються Git
  generated/                  витяги, зображення, звіти, ігноруються Git
```

## Модель даних

| Група | Таблиці та призначення |
|---|---|
| Джерела | `bank_release`, `source_document`: редакція, наказ, права, SHA-256, сторінки |
| Банк | `topic`, `question`, `answer_option`: тема, запитання, 2–5 варіантів, одна правильна відповідь |
| Категорії | `vehicle_category`, `question_category`: підтверджені прив’язки до категорій |
| Ілюстрації | `media_asset`, `question_media`: локальний файл, хеш, сторінка, порядок зображень |
| Теорія | `pdr_reference`, `question_pdr`: редакція ПДР, пункт, офіційне посилання, дата перевірки |
| Лекції | `video_lecture`, `video_segment`, `question_video`, `topic_video`: YouTube ID, початок/кінець фрагмента |
| Навчання | `learner`, `test_session`, `session_question`, `answer_event`: користувач, режим, порядок запитань, історія вибору |
| Адаптація | `model_version`, `learner_topic_state`, `recommendation`: версія моделі, знання теми, рекомендація й пояснення |

```mermaid
erDiagram
  bank_release ||--o{ source_document : sources
  bank_release ||--o{ topic : contains
  topic ||--o{ question : contains
  question ||--|{ answer_option : options
  question ||--o{ question_media : illustrations
  media_asset ||--o{ question_media : file
  question ||--o{ question_pdr : explanation
  pdr_reference ||--o{ question_pdr : clause
  video_segment ||--o{ question_video : explains
  question ||--o{ question_video : lecture
  learner ||--o{ test_session : attempts
  test_session ||--o{ session_question : presents
  question ||--o{ session_question : version
  session_question ||--o{ answer_event : history
  learner ||--o{ recommendation : receives
  model_version ||--o{ recommendation : produces
```

Ідентифікатори запитань належать конкретній редакції. Запитання та варіанти не
оновлюються і не видаляються: виправлення оформлюється новою редакцією. Відкладені
тригери перевіряють кількість, послідовність варіантів і одну правильну відповідь
на момент commit. Складені зовнішні ключі не дають змішувати редакції в тесті
або вибирати варіант іншого запитання.

`answer_event` зберігає кожну спробу; `NULL` у вибраному варіанті означає пропуск.
`evaluated_answer` обчислює правильність із зафіксованого банку.
`mistakes_to_repeat` показує запитання, для яких остання відповідь користувача
помилкова або пропущена. Для нової редакції знадобиться окреме перевірене
зіставлення старих і нових запитань; автоматично за текстом воно не робиться.
Час, режим, тема та історія можуть стати ознаками Scikit-learn. Модель зараз не
навчається. YouTube та зв’язки з ПДР передбачені схемою, але не наповнюються.

## Встановлення й локальні команди

Із кореня проєкту, PowerShell (Python 3.13):

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r database/requirements-dev.txt
.venv/Scripts/python -m unittest discover -s database/tests -v
```

Після отримання офіційних PDF:

```powershell
.venv/Scripts/python database/scripts/import_official.py extract --questions database/raw/questions.pdf --answers database/raw/answers.pdf --out edition-225
```

Вихід: `database/generated/edition-225/inventory.json`. Скрипт не завантажує
файли з мережі, не визначає правильні відповіді за змістом і не виконує OCR.
Якщо PDF сканований або порядок тексту неправильний, потрібна перевірена
транскрипція/OCR та оновлення інвентарю після звірки з оригіналом. Хеші оригіналів
при цьому не змінюються. Вихідні файли не перезаписуються.

Для ілюстрації після візуальної перевірки сторінки використовуйте `crop`:
`--pdf database/raw/questions.pdf --page N --bbox X0 TOP X1 BOTTOM --out edition-225/assets/image.png`.
Координати беруться з PDF у пунктах від верхнього лівого кута. Команда раструє
обрану область (включно з векторними малюнками) у PNG та друкує SHA-256.
Область вибирає рецензент; автоматичної прив’язки картинки до запитання немає.

Скопіюйте порожній шаблон до `database/generated/edition-225/reviewed.json` і
заповніть лише перевіреними даними. Шаблон навмисно не проходить валідацію.

| Поле | Значення |
|---|---|
| `edition`, `document_hashes` | редакція та SHA-256 обох PDF з inventory |
| `scope`, `expected_question_count` | `sample` або `full` та перевірена кількість записів |
| `full_coverage_reviewed` | `true` лише після повної посторінкової звірки банку |
| `reviewer`, `reviewed_at` | ім’я/ідентифікатор рецензента, ISO 8601 із часовим поясом |
| `topics[]` | `code`, `title` за офіційним джерелом |
| `questions[]` | `source_key`, `topic_code`, `body`, `source_pages`, `source_quote`, `reviewed=true` |
| `questions[].options[]` | `ordinal` від 1 без пропусків, `body` дослівно з PDF |
| `questions[].categories` | список підтверджених кодів; `categories_status=reviewed` |
| `questions[].images` | `path` відносно reviewed.json, `sha256`, `source_page` |
| `expected_image_count`, `images_status` | перевірена кількість зображень конкретного запитання, `reviewed` |
| `answer_key[]` | `source_key`, `correct_ordinal`, `source_pages`, `source_quote`, `reviewed=true` із PDF відповідей |

`source_quote` має бути непорожнім уривком витягнутого тексту відповідних сторінок.
Для ключа цитуйте повний рядок/комірку з ідентифікатором та номером відповіді,
а не окрему цифру. Валідатор перевіряє наявність цитати й номера, але смислове
зіставлення рядка ключа із запитанням поки засвідчує рецензент. Саме ця межа
потребує автоматичного парсера після вивчення PDF.

```powershell
.venv/Scripts/python database/scripts/import_official.py validate --inventory edition-225/inventory.json --bundle edition-225/reviewed.json --report edition-225/validation-01.json
```

Перевіряються хеші PDF, ключі з обох боків, дублікати, число й номери варіантів,
присутність тексту у джерелі, правильний варіант, теми, категорії, сторінки,
кількість і файли зображень, їхні хеші та факт ручної перевірки. Точні дублікати
тексту позначаються попередженням і блокують `load`: їх потрібно дослідити,
а не видаляти автоматично. Парафрази автоматично не виявляються.

Коди виходу: `0` — перевірки пройшли; `1` — помилки цілісності; `2` — помилка
формату/файлу або нерозв’язані дублікати при `load`. Помилка PostgreSQL дає
ненульовий код та rollback усієї транзакції.

На окремій порожній PostgreSQL-базі застосуйте міграцію через `psql`, потім `load`.
Налаштування підключення — стандартні `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`
та локальний `.pgpass`/сховище облікових даних. Не додавайте паролі до команд або Git.

```powershell
psql -v ON_ERROR_STOP=1 -f database/migrations/001_initial.sql
.venv/Scripts/python database/scripts/import_official.py load --inventory edition-225/inventory.json --bundle edition-225/reviewed.json --report edition-225/load-check-01.json
```

`load` повторює перевірки перед записом, використовує параметризований SQL та
одну транзакцію. Повторна редакція відхиляється за UNIQUE; наявні записи не
перезаписуються. Для навчального sample використовуйте окрему тестову БД, щоб
не зайняти ідентифікатор редакції перед повним імпортом. Статус прав переноситься
з `sources.json` і не змінюється на `permitted` автоматично. Локальний імпорт
не надає права на публікацію матеріалів.

Не застосовуйте неперевірену міграцію до робочої бази: фактичний запуск на
PostgreSQL і тести його обмежень ще потрібні. SQL-файл створює нові таблиці й
не призначений для повторного виконання поверх наявної схеми.
Актуальний аудит текстів, ілюстрацій та локальна станція візуального перегляду:
[CONTENT_QUALITY.md](CONTENT_QUALITY.md).

Зовнішні підтвердження останніх двох відповідей і новий набір:
[EXTERNAL_ANSWERS.md](EXTERNAL_ANSWERS.md).

Підготовка повного банку, окремі статуси перевірки та безпечний імпорт:
[POSTGRES_IMPORT.md](POSTGRES_IMPORT.md). Старі команди inventory/bundle нижче
залишено для попереднього формату даних.

Вибір категорій, перевірені заголовки 65 тем, адитивна міграція 004,
відповідність категорій і фільтрація API: [CATEGORIES.md](CATEGORIES.md).

Постійна анонімна історія, повторні проходження та закладки — адитивна
міграція 006: [learning-history.md](../docs/learning-history.md).

