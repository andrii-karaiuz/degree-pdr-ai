# Джерела та докази

## Публічні першоджерела

1. «Тести ПДР Iспит». Сторінка застосунку й примітки видавця. Google Play. Дата звернення 30.11.2026. [Картка `com.pdd.kh`](https://play.google.com/store/apps/details?id=com.pdd.kh)
2. Скриншоти видавця в Google Play. Дата отримання 30.11.2026. Для ілюстрації сценаріїв використано [зображення тематик та іспиту](screenshots/android/02-store-workflows.png) і [рекламний макет](screenshots/android/03-store-promo.png). [Каталог Google Play](https://play.google.com/store/apps/details?id=com.pdd.kh)
3. Головний сервісний центр МВС України. «Теоретичний іспит у сервісному центрі МВС: коли видно результат і як працює система тестування». 12.02.2026. Дата звернення 30.11.2026. [Офіційне роз’яснення](https://hsc.gov.ua/2026/02/12/teoretichnij-ispit-u-servisnomu-tsentri-mvs-koli-vidno-rezultat-i-yak-pratsyuye-sistema-testuvannya/)
4. «Тести ПДР України». Розгорнутий сайт і HTTPS API. Дата перевірки 30.11.2026. [Публічна вебверсія](https://pdr.karaiuz.app) · [Зафіксовані результати](evidence/web-public.json)
5. Корпорація автошкіл. Політика конфіденційності, на яку посилається Google Play. Адреса відповіла HTTP 200 при перевірці 05.12.2026. [Політика видавця](https://app.drivingschools.com.ua/privacy-policy.html)
6. «Тести ПДР України». Актуальні форми доступу в Google Chrome, 390 CSS px, перевірено 05.12.2026. [Початковий екран](https://pdr.karaiuz.app/) · [Вхід](https://pdr.karaiuz.app/?auth=password) · [Реєстрація](https://pdr.karaiuz.app/?auth=register) · [Відновлення](https://pdr.karaiuz.app/?auth=recover)
7. Офіційні джерела розгортання і клієнтських перевірок. Дата звернення 05.12.2026. [Android App Links](https://developer.android.com/training/app-links/verify-applinks) · [Microsoft Azure Backup and Restore](https://learn.microsoft.com/en-us/azure/postgresql/backup-restore/concepts-backup-restore) · [Resend API](https://resend.com/docs/introduction) · [Electron Security](https://www.electronjs.org/docs/latest/tutorial/security)

## Джерела в репозиторії

| Предмет | Джерела |
| --- | --- |
| Клієнт і платформи | [README](../../../README.md) · [Пакети frontend](../../../frontend/package.json) · [Розгортання](../../deployment.md) · [Android](../../android.md) · [Автономний режим](../../offline-mode.md) |
| Інтерфейс занять | [Картка запитання](../../../frontend/src/components/QuestionCard.tsx) · [Quiz](../../../frontend/src/components/Quiz.tsx) · [Дослідницьке тренування](../../../frontend/src/components/PilotFullTraining.tsx) · [Екран іспиту](../../../frontend/src/components/ExamPage.tsx) · [Читач ПДР](../../../frontend/src/components/TheoryPage.tsx) |
| Банк, іспит та відео | [Іспитовий режим](../../exam-mode.md) · [Сервер іспиту](../../../backend/app/exams.py) · [Аудит каталогу лекцій](../../video-catalogue-completion-audit.md) |
| Алгоритми та сигнали | [Стан засвоєння](../../review-learning-state.md) · [Адаптація](../../../backend/app/adaptive_review.py) · [Змістові групи](../../../backend/app/review_blocks.py) · [Взаємодії](../../../backend/app/learning_interactions.py) |
| Методи та звітність | [Протокол v3](../../study-pilot-v3.md) · [Вибір 45 запитань](../../study-pilot-v3-question-selection.md) · [Планувальник і вимірювання](../../../backend/app/study_pilot_full.py) · [Дослідницький експорт](../../../backend/app/study_pilot.py) · [Адмінінтерфейс](../../../frontend/src/components/AdminStudyPilot.tsx) |
| Доступ і конфіденційність | [Акаунти](../../accounts.md) · [Згода v3](../../pilot-18-combined-v3-uk.txt) · [Серверне обмеження входу](../../../backend/app/password_login_limit.py) · [Серія навчальних днів](../../../backend/app/learning_streak.py) |

Код читався в актуальній робочій копії. Стан публічного вебінтерфейсу зафіксовано окремо за байтами розгорнутих ресурсів. Заключення про конкретну серверну конфігурацію робляться за документами й технічними звітами. Сам збіг клієнтської збірки не ідентифікує кожен параметр FastAPI та PostgreSQL.

## Відтворювані підтвердження

- [Android 1.28](evidence/android-observation.json) — скорочені метадані пакета, видимий UI і спосіб отримання знімка. Серійний номер, ім’я користувача та облікові дані вилучено.
- [Інтерактивна перевірка Android 1.28](evidence/android-interactive.json) — підтвердження натискання, прокручування і повернення, результати тестових сценаріїв, межі базового доступу та зміни стану профілю.
- [Поточна вебверсія](evidence/web-public.json) — власний Chrome-запуск на 1440 і 390 CSS px, старт і перехід на екран входу, стан API, збіг збірки.
- [Тематичний тест](evidence/web-regular-practice.json) — збережений технічний тест 30.11.2026, звичайна тема, автонавігація та повернення до пояснення.
- [Початкове тренування v3](evidence/web-pilot-baseline.json) — збережений технічний тест 30.11.2026, усі 45 відповідей, пояснення, збереження вимкненого автопереходу після повторного входу й доступність повторення.
- [Повторення v3](evidence/web-pilot-navigation.json) — збережений технічний тест 30.11.2026, A/B/C, відкриття потрібного кроку, відновлення, прогрес і завершення повторень. Технічні результати не дають оцінки навчального ефекту.
- [Походження зображень](scenarios-and-interface.md#походження-зображень) — джерело, давність і межі інтерпретації кожного набору.
