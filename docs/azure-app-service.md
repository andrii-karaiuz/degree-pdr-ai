# Розгортання degree-pdr-ai в Azure Denmark East

Застосунок `pdr.karaiuz.app` працює з робочою БД `degree_pdr_ai`. `pdr_preflight` використовувалася на підготовчому етапі. Історію переходу описано в [плані перенесення пілота](pilot-azure-cutover.md).

## Підсумкова перевірка 5 грудня 2026 року

- App Service у Denmark East приймає HTTPS. PostgreSQL 18 B1ms недоступна з публічної мережі, runtime підключається через TLS. Для `pdr_live_app` відкликано право `DELETE` на дев’яти дослідницьких таблицях. Права `SELECT`, `INSERT` і `UPDATE` на цих таблицях перевірено до і після транзакції. Вікно відновлення Azure становить сім днів, георезервування вимкнене. Basic Auth для SCM і FTP вимкнено. SCM доступний із мережі та вимагає авторизацію Microsoft Entra. Мережевий список дозволів потребує стабільного джерела доступу для оператора розгортання. [App Service access restrictions](https://learn.microsoft.com/en-us/azure/app-service/app-service-ip-restrictions)
- Поштові токени одноразові, у PostgreSQL зберігається їхній SHA‑256. Реєстрація прив’язана до початкової браузерної сесії. Зміна пароля відкликає старі сеанси. Вхід, повторні листи та активація кодів перевіряються серверними лімітами. Чинна політика допускає поширені паролі, якщо вони мають 8–128 символів і цифру. Це залишає ризик повторного використання скомпрометованих паролів.
- Повторний аудит npm і виробничих Python constraints не повідомив про відомі вразливості в перевірених версіях. Для збірки оновлено `cross-spawn`, `minimatch` та `tar`. Реліз `a23e3417-717b-4ead-a1ae-98185679a5db` обмежує тіло запитів `POST`, `PUT`, `PATCH` і `DELETE` до `/api/` розміром 2 МіБ. Перевіряються заявлений розмір і фактичний потік байтів. Надмірні запити отримують `413`.
- Azure публікує `/.well-known/assetlinks.json` із відбитком чинного Android release-сертифіката. Нові листи відкривають `/email/link`, секрет передається у фрагменті URL. Попередні посилання на корені сайту також відкривають чинний сценарій. [Android App Links](https://developer.android.com/training/app-links/about)
- Підготовка пакетів має окремий серверний ліміт. Передача офлайн-медіа обмежена шістьма одночасними відповідями на процес API. Android v12 завантажує по два файли паралельно і повторює запит після `503` з `Retry-After`. У тесті з ізольованою PostgreSQL три клієнти паралельно отримали по 2 731 медіафайлу та 760 121 192 байти медіа кожен, з перевіркою всіх SHA‑256. Кожна передача тривала до 87,8 с, p95 запиту становив 114,7 мс або менше. Чистий пакет із даними контенту займає близько 728,6 МіБ. Для швидкого повернення до технічного доступу використовується `PDR_ANDROID_OFFLINE_PUBLIC_ROLLOUT=allowlist`.
- Після перевірки оновлення v11 → v12 та синхронізації відповіді робочий прапорець `PDR_ANDROID_OFFLINE_PUBLIC_ROLLOUT` переведено в `all`. Окремий синтетичний акаунт поза попереднім переліком отримав доступ і власний знімок. Гостю в доступі до статусу і медіа відмовлено. Тариф Azure і склад ресурсів збережено. На робочому Azure перевірено один повний пакет. Одночасне завантаження трьох повних пакетів перевірено в ізоляції.
- Порівняння робочої БД в режимі `READ ONLY` підтвердило збереження 18 акаунтів і PRO-доступів, 54 призначень, 325 відповідей, 64 проходжень, 46 планів, 1 202 поведінкових подій та перевірених записів згоди. Оновлення не потребувало міграцій.

## Умови запуску

- Підписка Azure for Students, spending limit увімкнено. Перед створенням ресурсів потрібне підтвердження кошторису та доступна квота на один Linux B1.
- Вибрана схема використовує один Linux App Service B1 з Always On і PostgreSQL Flexible Server 18 Burstable B1ms, 32 ГіБ, без HA. ВМ, платний реєстр, балансувальник, Azure Bastion і NAT Gateway для цієї схеми не потрібні.
- За 730 годин до змінних витрат на журнали, трафік і надлишкові резервні копії виходить $13,15 за App Service, $14,53 за PostgreSQL compute, $4,38 за сховище та $0,50 за приватну DNS-зону. Орієнтир $32,57 на місяць. Якщо пільга PostgreSQL застосовується до цієї підписки, орієнтир $13,65. Перший рахунок може відрізнятися через фактичну кількість годин та операцій. [Тарифи Azure](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices)
- Стан розгортання та залишок перевіряються в [Azure Sponsorships](https://www.microsoftazuresponsorships.com/Balance). Пільга B1ms покриває до 750 годин, 32 ГБ даних і 32 ГБ копій за умовами пропозиції. Для фактичного застосування звірити лічильники Free services та Cost Analysis у своїй підписці, коли дані білінгу з'являться. [Free services](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/check-free-service-usage)

## Мережа й домен

У Denmark East розгорнуто групу `degree-pdr-rg`, план `degree-pdr-plan`, сайт `degree-pdr-ai` і сервер `degree-pdr-db`. Приватна мережа використовує окремі підмережі, делеговані `Microsoft.Web/serverFarms` та `Microsoft.DBforPostgreSQL/flexibleServers`. Для відновлення інфраструктури перевірити актуальні делегування й відсутність перетинів мереж перед вибором CIDR.

Обрати Private access (VNet Integration) на етапі створення PostgreSQL, прив'язати приватну DNS-зону із закінченням `.postgres.database.azure.com` до VNet і налаштувати вихідну VNet Integration App Service. Запис PostgreSQL має резолвитися в приватну IP з App Service. Підключатися за FQDN із `sslmode=verify-full`; з Інтернету 5432 закритий. [Мережа PostgreSQL](https://learn.microsoft.com/en-us/azure/postgresql/network/concepts-networking-private) · [Мережа App Service](https://learn.microsoft.com/en-us/azure/app-service/overview-vnet-integration)

Після створення сайту отримати його `defaultHostName` та `customDomainVerificationId` через `az webapp show`. У Name.com додати CNAME з іменем `pdr` і фактичним `defaultHostName` як значенням, TXT з іменем `asuid.pdr` і фактичним `customDomainVerificationId` як значенням. Потім прив'язати `pdr.karaiuz.app`, випустити й прив'язати керований безкоштовний сертифікат, ввімкнути HTTPS Only. Корінь домену лишається в поточній конфігурації. [Домен і керований TLS](https://learn.microsoft.com/en-us/azure/app-service/tutorial-secure-domain-certificate)

## Пакет застосунку

Основний варіант використовує ZIP deployment із Python 3.13 і `SCM_DO_BUILD_DURING_DEPLOYMENT=1`. Потрібен startup command `python -m deploy.app_service_start`. Для Python Oryx розгортає збірку в окрему директорію, шлях до якої доступний як `APP_PATH`. Пакет містить незмінні під час виконання медіа. Прогрес і результати зберігаються в PostgreSQL, тому перезапуск не залежить від тимчасової файлової системи. [Python в App Service](https://learn.microsoft.com/en-us/azure/app-service/configure-language-python) · [ZIP deploy](https://learn.microsoft.com/en-us/azure/app-service/deploy-zip)

У корені репозиторію після `npm run build` у frontend:

```powershell
python deploy/build_app_service_zip.py --output database/generated/azure-migration/degree-pdr-appservice.zip
```

Збирач бере лише код, React-збірку й медіа з перевіреного контентного маніфесту. Дамп і приватний файл конфігурації передаються окремо авторизованими каналами. У App Service використовувати окремі ролі власника схеми та runtime, `PDR_PUBLIC_MODE=true`, `PDR_ACCOUNTS_ENABLED=true`, `PDR_COOKIE_SECURE=true`, `PDR_SMTP_LOCAL_TEST=false`, `PDR_PUBLIC_ORIGIN=https://pdr.karaiuz.app` і `PDR_ALLOWED_ORIGINS=["https://pdr.karaiuz.app"]`. Підготувати налаштування авторизації, наявні секрети перевірки й розшифрування шкільних кодів та затверджені документи дослідження через приватні App Settings. До відкриття ззовні перевірити HTTPS, CORS, відмову CSRF для стороннього origin, прапорці Secure/HttpOnly/SameSite та серверні права.

Azure приймає TLS, а ASGI-маршрутизація зберігає `/api`, SPA, заголовки захисту та кешування з Caddy. Для `FORWARDED_ALLOW_IPS` налаштувати і підтвердити фактичні довірені джерела Azure. Перевірити на реальній платформі по двох зовнішніх мережах, що з'єднання відновлює правильну схему та IP, а клієнтські `X-Forwarded-For` і `X-Forwarded-Proto` не обходять обмеження. Startup відхиляє wildcard і мережу `/0`. На `azurewebsites.net` дозволено лише перевірку здоров'я. Публічний вхід відкривати після наскрізної перевірки.

Резервний варіант використовує єдиний образ із ціллю `app-service` у `deploy/Dockerfile`. Запустити в корені проєкту з Docker BuildKit. Кінцева директорія staging має бути новою.

```powershell
python database/scripts/stage_deployment_media.py --destination database/generated/azure-migration/runtime-media
docker buildx build --load --platform linux/amd64 --target app-service --build-context pdr_media=database/generated/azure-migration/runtime-media -f deploy/Dockerfile -t degree-pdr-appservice:local .
```

Контейнер використовує спільний ASGI startup. Образ передавати лише до захищеного реєстру під окремо погодженою конфігурацією. Поточний Docker Compose із Caddy придатний для хосту, на якому Caddy сам завершує TLS.

## Перенесення і контроль

1. Перевірити черги на всіх підготовлених Android-пристроях. Синхронізувати через чинне USB-підключення та звірити стан черг із організатором. Перед фінальним знімком закрити запис на локальному FastAPI, HTTPS для Android і всіх інших клієнтах БД. Робочу БД, її історію та резервну копію залишити на ПК.
2. Передачу архіву провести через приватний канал до оператора у VNet. Перевірити варіант SSH через App Service SCM з автентифікацією Azure, доступом оператора і PostgreSQL 18 cli. Для файлової передачі використовувати службовий каталог під `/home/data` поза webroot із доступом оператора. До переносу реальних даних перевірити тунель, приватний DNS, TLS і відновлення на синтетичному архіві. Якщо для цього потрібен інший операторський хост, погодити його та витрати окремо. [Тунель App Service](https://learn.microsoft.com/en-us/cli/azure/webapp#az-webapp-create-remote-connection)
3. Налаштувати дозволене розширення `pg_trgm` в Azure PostgreSQL і відновити під роллю власника схеми в порожню `degree_pdr_ai`. Використати `pg_restore --no-owner --no-acl --exit-on-error --single-transaction`. До початку запису звірити контрольні суми таблиць, 82 міграції, 18 учасників, 18 грантів, 54 призначення, фази, згоди, історію, експорт і значення послідовностей. [Розширення PostgreSQL](https://learn.microsoft.com/en-us/azure/postgresql/extensions/concepts-extensions-versions)
4. Після окремої згоди на ротацію викликати `database/scripts/issue_azure_study_access.py` на погодженому Azure FQDN за наявності приватного PostgreSQL service profile. Для Excel потрібен `openpyxl` в операторському Python-оточенні. Скрипт генерує 32-символьні паролі, змінює лише дані входу встановленої групи, перевіряє хеші й публікує приватний Excel поза Git. Підтвердити облікові дані в ізольованому середовищі та видати учасникам приватно. Зберегти права, резервні акаунти й довірені пристрої.
5. Перед допуском учасників виміряти 1, 5, 10 і 18 одночасних користувачів на синтетичних акаунтах. Зафіксувати p50/p95, CPU, RAM, час SQL, зображення та вхід зі спільного NAT. Перевірити наскрізний сценарій дослідження та експорт із браузерів і смартфонів. Для Android випустити окремий APK із новим HTTPS origin тільки після перевірки живого Web та плану передачі локальних черг.
6. Запланувати бюджети з попередженнями 50%, 75%, 90% від 100 USD і звірити їх із залишком у Sponsorships, оскільки показники Cost Management і залишок кредиту можуть відрізнятися. Зберігати регулярний зашифрований `pg_dump` на ПК та відновлювати контрольну копію в ізольованій БД. У разі припинення Azure відновити останню перевірену копію разом із поточним контентним пакетом і приватними параметрами середовища, звірити записи, а потім переключити тільки `pdr`.
