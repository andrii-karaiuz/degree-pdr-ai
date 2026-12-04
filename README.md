# Тести ПДР України

Дипломний проєкт для вивчення Правил дорожнього руху України й підготовки до теоретичного іспиту. Застосунок підтримує тематичні й випадкові тести, пробний іспит, теорію, пояснення, закладки та персоналізоване повторення. Дослідницький режим використовує спільний інтерфейс навчання й окремий протокол порівняння алгоритмів. [Робоча вебверсія](https://pdr.karaiuz.app)

## Структура

| Каталог | Вміст |
| --- | --- |
| `frontend/` | React, TypeScript, Vite, модульні тести й сценарії браузерної перевірки |
| `frontend/android/` | Android-проєкт на Capacitor і Gradle Wrapper |
| `backend/` | FastAPI, доступ до PostgreSQL, авторизація, навчальні та дослідницькі сценарії |
| `database/` | Міграції, імпортери, редакторські інструменти й контрольований пакет навчального контенту |
| `deploy/` | Docker, Caddy, пакування Azure App Service і технічний Android-сервер |
| `shared/` | Спільні правила валідації й тестові випадки |
| `docs/` | Інструкції, архітектура, джерела й методика дослідження |
| `notes/experiment-analysis/` | Вихідний код аналізу результатів і статистичні тести |

## Локальний запуск у Windows

Потрібні Git, Python 3.11 або новіший, Node.js і npm та PostgreSQL для заповненого навчального середовища. Збірку перевірено з Node.js 26.13.1 і npm 11.20.0. Виконуйте команди з кореня репозиторію.

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r backend/requirements-dev.txt
Copy-Item backend/.env.example backend/.env
```

Копіюйте шаблон лише під час першого налаштування. Вкажіть окрему локальну або тестову базу й використайте приватний файл доступу. Міграції, перевірка імпорту та відновлення навчального контенту описані окремо. [Налаштування API](backend/README.md) · [Локальна PostgreSQL](database/LOCAL_POSTGRES.md) · [Пакет контенту](database/content/README.md)

```powershell
.venv/Scripts/python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

В іншому терміналі виконайте:

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Локальний інтерфейс доступний на <http://127.0.0.1:5173/>, документація API — на <http://127.0.0.1:8000/docs>. [Налаштування frontend](frontend/README.md)

## Перевірки та збірки

```powershell
$env:PDR_RUN_DB_TESTS = '0'
.venv/Scripts/python.exe -B -m unittest discover -s backend/tests -t .
Set-Location frontend
npm.cmd test
npm.cmd run build
```

Команда `build` запускає TypeScript і Vite. Перевірка редакційних виправлень банку потребує локального оригіналу PDF. Розмістіть `POLOTNO-NAKAZ_04_09_2025.pdf` у `database/raw/` та звірте SHA‑256 із `pdf_sha256` у [маніфесті виправлень](database/content/bank-text-corrections.json). Залежності перевірки PDF перелічені в [database/requirements.txt](database/requirements.txt). Для інтеграційних перевірок із записом використовуйте окрему тестову PostgreSQL. Інструменти статистичного аналізу мають власні залежності й тести. [Перевірки backend](backend/README.md#перевірки) · [Залежності аналізу](notes/experiment-analysis/requirements.txt)

Android використовує той самий frontend. Потрібні Android SDK і сумісний JDK. Зберіть `npm.cmd run build:android`, виконайте `npx.cmd --no-install cap sync android` і використайте Gradle Wrapper у `frontend/android/`. Для технічної USB-збірки потрібен власний довірений CA. Release-підпис та його паролі зберігаються окремо від Git. Код інсталятора Windows ще не реалізовано. [Android](docs/android.md) · [План Windows](docs/deployment.md#наступний-етап-windows-exe)

Підготовка ZIP-пакета для Azure App Service, мережеві вимоги та порядок перевірки описані в інструкції розгортання. Робочі налаштування, резервні копії БД і дані учасників зберігайте в захищеному локальному сховищі. [Azure App Service](docs/azure-app-service.md) · [Повний покажчик документації](docs/README.md)
