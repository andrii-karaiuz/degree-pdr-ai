# Документація проєкту

## Запуск, платформи та доступ

- [Архітектура й розгортання](deployment.md), [пакування Azure App Service](azure-app-service.md) та [запуск FastAPI](../backend/README.md).
- [Android](android.md), [автономна робота й синхронізація](offline-mode.md), [порівняння можливостей Web і Android](android-parity.md) та [план Windows EXE](deployment.md#наступний-етап-windows-exe).
- [Акаунти й доступ](accounts.md). Реєстрація через email і відновлення доступу реалізовані в [бекенді](../backend/app/email_auth.py) та перевіряються [модульними тестами](../backend/tests/test_email_auth.py).

Журнал міграцій PostgreSQL перевіряє SHA‑256 файлів. Для міграцій 026, 028, 039, 071 і 085 [правила Git](../.gitattributes) зберігають оригінальні закінчення рядків. Це забезпечує збіг із раніше застосованими файлами у перевірених локальних базах.

## Навчальний контент

- [Пакет навчальних даних і медіа](../database/content/README.md), [походження офіційного банку](official-bank-research.md), [редакційна й експертна перевірка](expert-review-handoff.md).
- [Теорія](theory.md), [навчальні підтеми](study-subtopics.md), [пояснення](question-explanations.md) та [редакторські назви й контекст повторення](thematic-review-materials.md).
- [Пошук і налаштування](search-and-preferences.md), [тренувальний іспит](exam-mode.md), [випадкові тести](random-practice.md) та [100 найпоширеніших помилок](linked-hundreds-20261118.md).

## Дипломне дослідження

- [Актуальна методика pilot-18-v3](study-pilot-v3.md), [умови участі](pilot-18-combined-v3-uk.txt), [добір запитань](study-pilot-v3-question-selection.md), [попередні протоколи](study-pilot-v2.md) та [первинний пілот](study-pilot.md).
- [Аналітика навчання](learning-analytics.md), [методика статистичного аналізу](../notes/experiment-analysis/methodology/analysis-plan-uk.md), [вихідний код](../notes/experiment-analysis/src/) і [тести аналізу](../notes/experiment-analysis/tests/).
- [Порівняльна матриця з наявним застосунком](diploma/comparative-analysis/feature-matrix.md), [джерела](diploma/comparative-analysis/sources.md) та [текст інструкції для учасників](participant-guide/participant-guide-telegram-uk.txt).

`notes/` містить локальні робочі матеріали диплома. У Git зберігаються вихідний код, методика й тести `notes/experiment-analysis/`. Робочі DOCX, дані учасників, скриншоти з технічних перевірок, експорти й дампи є локальними матеріалами. Приклади конфігурації без облікових даних зберігаються поруч із відповідними компонентами.
