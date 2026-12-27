# 12. Аккаунты, доступы и чек-лист запуска

Этот файл — подробный список того, **что нужно создать и какие данные получить**, откуда именно их взять и куда вставить. Составлено так, чтобы бизнес мог проходить по пунктам сверху вниз и просто отмечать галочки.

> **Безопасность:** секреты (токены, пароли, ключи API) не отправляются в общие чаты и не коммитятся в Git. Их место — менеджер паролей (Bitwarden, 1Password, менеджер браузера) и панель **Environment** в Render. В этом файле хранятся только названия переменных, не значения.

## 1. Что нужно прямо сейчас, а что можно позже

| Когда | Что нужно |
|---|---|
| **До этапа 1 (spike инфраструктуры и AI)** | GitHub (репозиторий), Render (аккаунт + сервис), Neon (аккаунт + БД), ключ Gemini и хотя бы один резервный AI-провайдер (Cloudflare Workers AI или Groq), тестовый бот в BotFather |
| **До этапа 2 (обычный бот)** | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `APP_BASE_URL` (URL Render), `DATABASE_URL`, `DATABASE_DIRECT_URL` |
| **До этапа 3 (владелец и админы)** | `BOOTSTRAP_OWNER_TELEGRAM_ID` — Telegram ID владельца |
| **До запуска продаж** | Адрес/место и часы самовывоза, контакт для `/privacy`, факты для описаний/FAQ, проверка переводов; Telegram ID остальных администраторов Owner добавляет уже через бота |
| **Можно позже** | Фото товаров, правка переводов в коде, остальные администраторы, свой домен (не обязателен) |

Бизнес уже подтвердил все продуктовые решения (цены, даты, доставка, самовывоз, календарь, лимиты, TTL) — они зафиксированы в [01](01-scope-and-workflows.md), [05](05-delivery-and-calendar.md) и [09](09-open-questions.md). Повторно их согласовывать не нужно.

## 2. Сводная таблица: что получить и куда положить

| Что | Где взять | Куда положить | Секрет? | Обязательно |
|---|---|---|---|---|
| GitHub-аккаунт и пустой репозиторий | github.com | Подключить к Render | нет | Да, для деплоя |
| Аккаунт Render | render.com | Создать Web Service (Docker, Free) | нет | Да |
| `APP_BASE_URL` | Render → сервис → URL вида `https://<имя>.onrender.com` | Render env | нет | Да |
| Аккаунт Neon + проект PostgreSQL | console.neon.tech | — | нет | Да |
| `DATABASE_URL` (pooled) | Neon → Connect → Pooled connection string | Render env | **да** | Да |
| `DATABASE_DIRECT_URL` (direct) | Neon → Connect → Direct connection string | Render env и локальный `.env` | **да** | Да |
| Тестовый бот в Telegram | `@BotFather` → `/newbot` | — | нет | Да |
| `TELEGRAM_BOT_TOKEN` | BotFather после создания бота | Render env / локальный `.env` | **да** | Да |
| `TELEGRAM_WEBHOOK_SECRET` | Сгенерировать самому (`openssl rand -hex 32`) | Render env | **да** | Да |
| `BOOTSTRAP_OWNER_TELEGRAM_ID` | `@userinfobot` / `@RawDataBot` | Render env | нет (но личное) | Да, к этапу 3 |
| `INTERNAL_TICK_SECRET` | Сгенерировать самому (`openssl rand -hex 32`) | Render env | **да** | Да |
| `GEMINI_API_KEY` | aistudio.google.com | Render env | **да** | Да (основной AI) |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | dash.cloudflare.com | Render env | ID — нет, токен — **да** | Резерв №1 (нужен минимум один резерв) |
| `OPENROUTER_API_KEY` | openrouter.ai → Keys | Render env | **да** | Резерв №2 (временно вместо Groq) |
| `GROQ_API_KEY` | console.groq.com | Render env | **да** | Опционально (не в цепочке по умолчанию) |
| Telegram ID админов/операторов | `@userinfobot` у каждого | Вводит Owner в `/admin` → «Администраторы» | нет | После запуска |

## 3. Telegram: бот и ID

### 3.1. Создать тестового бота (BotFather)

1. Откройте Telegram и найдите официальный аккаунт **`@BotFather`** (синяя галочка).
2. Отправьте `/newbot`.
3. Введите имя бота (видимое, например `Samsa Test Bot`).
4. Введите username, заканчивающийся на `bot` (например `samsa_test_bot`). Если username занят — придумайте другой.
5. BotFather пришлёт сообщение с токеном вида `123456789:AAE...` — это **`TELEGRAM_BOT_TOKEN`**. Скопируйте его в менеджер паролей и в Render env.
6. **ID бота** — это число до двоеточия в токене (`123456789`). Его можно не указывать в env, но полезно записать. Проверить можно в браузере: `https://api.telegram.org/bot<ТОКЕН>/getMe` → поле `result.id` и `result.username`.
7. В BotFather выполните `/setjoingroups` → выберите бота → **Disable** (бот только для личных чатов).
8. Команды можно задать позже через `/setcommands`; приложение также может регистрировать их само через `setMyCommands`. Текст команд — в [04-telegram-bot.md](04-telegram-bot.md).
9. **Тестовый и production-боты должны быть разными.** Для локальной разработки используется тестовый бот; production-бот создаётся так же, но его токен не используется на ноутбуке.

> Не покупайте Telegram Premium/Business и не подключайте Business-ботов — они не нужны. Не включайте inline-режим и платежи Telegram.

### 3.2. Узнать Telegram ID владельца

Telegram ID — это **число**, оно не меняется при смене username.

1. В Telegram откройте бота **`@userinfobot`** (или `@RawDataBot`).
2. Нажмите **Start**.
3. Бот пришлёт сообщение с полем **`Id`** (например `Id: 123456789`). Это и есть `BOOTSTRAP_OWNER_TELEGRAM_ID`.
4. Попросите каждого будущего администратора сделать то же самое и при случае пришлите их ID — Owner добавит их в боте: `/admin` → «Администраторы» → «Добавить» → Telegram ID → имя → роль (`admin` или `operator`) → язык.

> Не путайте: ID бота (до двоеточия в токене) и ID владельца — разные числа. `@userinfobot` показывает именно ваш личный ID.

### 3.3. Сгенерировать секреты webhook и tick

Ничего скачивать не нужно, если на компьютере есть Python или `openssl`. В терминале выполните два раза (каждый раз получится новая строка):

```bash
openssl rand -hex 32
```

- первый результат → `TELEGRAM_WEBHOOK_SECRET` (64 hex-символа, подходит для Telegram `secret_token`: только `A-Za-z0-9_-`, длина 1–256);
- второй результат → `INTERNAL_TICK_SECRET` (защищает `/internal/tick`).

Можно сгенерировать и в браузере на локальной странице с `crypto.getRandomValues`, но не на случайном сайте. Готовые секреты не пересылайте в чат.

## 4. GitHub: репозиторий для деплоя

1. Зарегистрируйтесь на **github.com** (бесплатный план, карта не нужна).
2. Создайте **пустой приватный** репозиторий, например `ai-sales-assistant` (не добавляйте README/шаблоны, если будете заливать код из папки).
3. В репозиторий попадёт код приложения, `Dockerfile`, `render.yaml`, миграции, тесты и `.env.example` **без секретов**. Файл `.env` добавьте в `.gitignore`.
4. Render подключится к этому репозиторию по OAuth при создании сервиса — подтвердите доступ.

Если удобнее без GitHub, Render умеет деплоить из публичного Git-репозитория, но приватный GitHub-репозиторий — рекомендуемый вариант.

## 5. Render: аккаунт и Web Service (Free)

Официальный сайт: **render.com**. Render Free Web Service — выбранный хостинг; карта не требуется.

1. Нажмите **Sign Up** (удобно через GitHub) и подтвердите email. Карту не вводите.
2. В панели: **New → Web Service**.
3. Подключите GitHub и выберите репозиторий с кодом.
4. Настройки сервиса:
   - **Runtime / Language:** Docker (если Render не определил `Dockerfile` сам — укажите путь `./Dockerfile`);
   - **Region:** выберите **Frankfurt** (ближе всего к Египту и к Neon в том же регионе); если Frankfurt недоступен — ближайший к нему;
   - **Instance Type:** **Free** (0.1 CPU, 512 MB RAM);
   - **Health Check Path:** `/healthz` (важно: этот эндпоинт не обращается к БД и не будит Neon);
   - **Auto-Deploy:** можно оставить включённым;
   - **Pre-Deploy Command:** оставьте пустым; миграции запускаются отдельно (не при старте).
5. После первого деплоя Render покажет публичный URL вида `https://<имя-сервиса>.onrender.com`. Это **`APP_BASE_URL`** (без завершающего слэша). Свой домен не обязателен.
6. В разделе **Environment** добавьте переменные из раздела 8 этого файла. Значения секретов вставляйте прямо в Render; после сохранения Render перезапустит сервис.
7. Проверка: откройте `https://<имя>.onrender.com/healthz` — должен прийти ответ 200. Первый запрос после 15 минут простоя может занять до ~1 минуты — это нормальное поведение Free-плана.
8. Webhook Telegram не ставится вручную из панели: после деплоя его установит скрипт приложения `scripts/set_webhook.py` (URL = `APP_BASE_URL` + `/telegram/webhook`, секрет = `TELEGRAM_WEBHOOK_SECRET`).

> **Если Render просит привязать карту** для Free Web Service — остановитесь и сообщите: по плану регистрация должна проходить без карты. Не подключайте платные тарифы и overage.

## 6. Neon: аккаунт и база PostgreSQL (Free)

Официальный сайт: **console.neon.tech** (или `neon.tech` → Sign Up). Карта не требуется.

1. Зарегистрируйтесь через GitHub/Google/email.
2. **New Project**:
   - **Project name:** `ai-sales-assistant` (или `samsa-bot`);
   - **Region:** **AWS eu-central-1 (Frankfurt)** — тот же регион, что Render Frankfurt (меньше задержка). Если регион недоступен, выберите ближайший европейский;
   - **PostgreSQL version:** оставьте по умолчанию (16/17 — поддерживаемая);
   - **Database:** `neondb` (или `samsa`).
3. После создания откройте **Connect** (или **Connection Details**):
   - выберите **Pooled connection** — хост содержит `-pooler` в имени (например `ep-xxx-pooler.eu-central-1.aws.neon.tech`); строка с `sslmode=require` → это **`DATABASE_URL`**;
   - выберите **Direct connection** — без `-pooler` (например `ep-xxx.eu-central-1.aws.neon.tech`); строка с `sslmode=require` → это **`DATABASE_DIRECT_URL`** (для миграций Alembic и `pg_dump`).
4. Пароль показывается при создании; если потеряли — **Reset password** в настройках проекта/роли и обновите строки.
5. Проверьте строку: формат `postgresql://<user>:<password>@<host>/<dbname>?sslmode=require`. Спецсимволы в пароле должны быть URL-encoded.
6. Вставьте `DATABASE_URL` и `DATABASE_DIRECT_URL` в Render env; локально — в `.env` (не в Git). Приложение использует маленький пул (например `DB_POOL_SIZE=2`, `DB_MAX_OVERFLOW=1`).
7. Data API/PostgREST не включайте — приложение работает с Neon как с обычным PostgreSQL по TLS.

## 7. AI-провайдеры

Нужен минимум **Gemini + один резерв** (Cloudflare Workers AI или Groq). Все три — бесплатные тарифы без карты; карту не привязывайте.

### 7.1. Google Gemini (основной)

1. Откройте **Google AI Studio**: `aistudio.google.com`.
2. Войдите с Google-аккаунтом; при первом входе примите условия.
3. Убедитесь, что в проекте **не подключён биллинг** (Google Cloud → Billing: аккаунт не привязан). Ключ должен быть создан в проекте без биллинга.
4. Слева/в меню выберите **Get API key → Create API key** (можно создать новый проект или выбрать существующий без биллинга).
5. Скопируйте ключ вида `AIza...` → **`GEMINI_API_KEY`**.
6. **`GEMINI_MODEL`** — стартово `gemini-3.5-flash-lite` (если модель недоступна в вашем регионе/проекте, укажите доступную flash-модель; окончательно выберется на spike). **`GEMINI_FALLBACK_MODELS`** — резервные модели Gemini через запятую, стартово `gemini-3.1-flash-lite-preview` (проверено 2026-12-24: отвечает быстрее и стабильнее при сбоях основной). Ключ и модели — в Render env.

### 7.2. Cloudflare Workers AI (резерв №1)

1. Зарегистрируйтесь на **dash.cloudflare.com** (карта не нужна).
2. В левом меню откройте **Workers & Pages** (или **Workers AI**).
3. **Account ID** — 32-символьная строка; видна в адресе страницы `dash.cloudflare.com/<Account ID>/...` или в боковой панели Workers & Pages. Это **`CLOUDFLARE_ACCOUNT_ID`**.
4. Создайте API-токен: аватар → **My Profile → API Tokens → Create Token → Create Custom Token**. Права: **Account → Workers AI → Read** (при необходимости Edit), ограничьте одним аккаунтом. Скопируйте токен один раз → **`CLOUDFLARE_API_TOKEN`**.
5. **`CLOUDFLARE_MODEL`** выберите на spike из моделей, доступных на Workers Free без платёжного метода (например, небольшая Llama/Qwen/GPT-OSS). Некоторые модели требуют платный способ оплаты и получат ошибку — такие не используем.
6. Лимит: **10 000 Neurons в день**, сброс в 00:00 UTC; платный overage не подключается.

### 7.3. OpenRouter (резерв №2, временно вместо Groq)

1. Зарегистрируйтесь на **openrouter.ai** (бесплатно; для `:free`-моделей карта и кредиты не нужны).
2. **Keys → Create Key**, скопируйте ключ `sk-or-v1-...` → **`OPENROUTER_API_KEY`** (секрет, только Render env / локальный `.env`).
3. **`OPENROUTER_MODEL`** — стартово `nvidia/nemotron-3.5-super-vl:free`; **`OPENROUTER_FALLBACK_MODELS`** — через запятую, стартово `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free,openrouter/free` (роутер сам выбирает доступную бесплатную модель).
4. Адаптер отключает reasoning (`reasoning: {"enabled": false}`), поэтому модели с обязательным reasoning не выбирайте. Бесплатные модели могут быть временно заняты (`429`) — тогда срабатывает резервная модель OpenRouter, затем `DisabledProvider`; лимиты free-моделей — 20 RPM / 50 RPD без кредитов (1000 RPD при ≥ $10), проверяйте в консоли OpenRouter.
5. Groq-адаптер сохранён опционально: чтобы вернуть его в цепочку, добавьте `groq` в `AI_PROVIDER_CHAIN` и задайте `GROQ_API_KEY`/`GROQ_MODEL` (`openai/gpt-oss-20b`); при смене состава цепочки увеличьте `AI_PROVIDER_CHAIN_VERSION`.

## 8. Переменные окружения Render: что вставить и откуда

| Переменная | Значение / откуда взять | Обязательна |
|---|---|---|
| `ENVIRONMENT` | `production` (на тестовом Render-сервисе можно `staging`) | Да |
| `PORT` | Render подставляет сам (`10000`); приложение слушает `0.0.0.0:$PORT` | Да (авто) |
| `APP_BASE_URL` | URL сервиса Render из раздела 5, без `/` на конце | Да |
| `TELEGRAM_BOT_TOKEN` | Токен бота из BotFather (раздел 3.1) | Да |
| `TELEGRAM_WEBHOOK_SECRET` | Сгенерированная строка (раздел 3.3) | Да |
| `BOOTSTRAP_OWNER_TELEGRAM_ID` | Число из `@userinfobot` (раздел 3.2) | Да (к этапу 3) |
| `DATABASE_URL` | Pooled URL Neon (раздел 6) | Да |
| `DATABASE_DIRECT_URL` | Direct URL Neon (раздел 6) | Да |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `2` / `1` (маленький пул под Neon) | Нет |
| `INTERNAL_TICK_SECRET` | Сгенерированная строка (раздел 3.3) | Да |
| `AI_ENABLED` | `true` | Да |
| `AI_PROVIDER_CHAIN` | `gemini,cloudflare,openrouter` | Да |
| `AI_PROVIDER_CHAIN_VERSION` | `v2` (увеличивать при смене состава провайдеров) | Да |
| `GEMINI_API_KEY` | Ключ из AI Studio (раздел 7.1) | Да |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` (или доступная flash-модель) | Да |
| `GEMINI_FALLBACK_MODELS` | `gemini-3.1-flash-lite-preview` (резервные модели Gemini через запятую) | Нет |
| `CLOUDFLARE_ACCOUNT_ID` | Account ID Cloudflare (раздел 7.2) | Если подключён резерв |
| `CLOUDFLARE_API_TOKEN` | Токен Workers AI (раздел 7.2) | Если подключён резерв |
| `CLOUDFLARE_MODEL` | Модель Workers AI, выбранная на spike | Если подключён резерв |
| `OPENROUTER_API_KEY` | Ключ OpenRouter (раздел 7.3) | Если подключён резерв |
| `OPENROUTER_MODEL` | `nvidia/nemotron-3.5-super-vl:free` | Если подключён OpenRouter |
| `OPENROUTER_FALLBACK_MODELS` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free,openrouter/free` | Нет |
| `GROQ_API_KEY` | Ключ Groq (опционально; не в цепочке по умолчанию) | Нет |
| `GROQ_MODEL` | `openai/gpt-oss-20b` или доступная модель | Нет |
| `AI_DAILY_REQUEST_LIMIT` / `AI_RPM_LIMIT` / `AI_TOTAL_TIMEOUT_MS` | Собственный бюджет с запасом, например `60` / `8` / `7000` | Нет |
| `AI_CUSTOMER_DAILY_LIMIT` / `AI_CUSTOMER_COOLDOWN_SECONDS` / `AI_ALERT_WINDOW_SECONDS` | Антиспам клиента (`20` / `3`) и окно дедупликации уведомления о сбое AI (`900`) | Нет |
| `TIMEZONE` / `CURRENCY` | `Africa/Cairo` / `EGP` | Да |
| `LOG_LEVEL` | `INFO` | Нет |

`BUSINESS_ENABLED` и любые переменные Telegram Business не нужны и не добавляются. Полный список переменных и их назначение — в [07-free-tier-and-deployment.md](07-free-tier-and-deployment.md#9-переменные-окружения-минимум).

## 9. Бизнес-данные, которые заполняются после запуска (не в Render env)

| Что | Где заполняется | Кто |
|---|---|---|
| Ориентир стоимости доставки Nasr City (100.00 EGP по умолчанию; показывается как «примерно», не входит в итог; финальную цену каждого заказа с доставкой вводит администратор) | `/admin` → «Доставка» → «Ориентир Nasr City» | Owner/Admin |
| Адрес/место и часы самовывоза | `/admin` → «Доставка» → «Изменить адрес самовывоза» / «Изменить часы самовывоза» | Owner/Admin |
| Дневной лимит заказов на дату, лимиты товаров на дату (самса — шт., сок — л), дедлайн приёма | `/admin` → «Календарь» → карточка даты | Owner/Admin |
| Горизонт предзаказа (по умолчанию 60 дней) | Отдельной кнопки в меню пока нет: `business_settings.preorder_horizon_days` (Neon Console → SQL Editor) | Владелец |
| TTL брони: 30 мин на черновик, 24 ч на проверку, 2 ч на подтверждение клиента | Отдельной кнопки в меню пока нет: `business_settings.reservation_hold_minutes` / `admin_review_hours` / `accept_hours` (значения по умолчанию) | Владелец |
| Наличие и количество сока на сегодня | `/admin` → «Сок на сегодня» | Owner/Admin |
| Telegram ID админов/операторов | `/admin` → «Администраторы» → «Добавить администратора» | Owner |
| FAQ, описания товаров | Стартовый набор из 22 проверенных FAQ на 4 языках уже загружен в Neon скриптом `scripts/seed_knowledge.py` (см. [11](11-content-and-translations.md#стартовый-набор-faq-seed)); правки — `/admin` → «База знаний» / «Каталог» → «Переводы»; контакт для удаления данных по `/privacy` пока задаётся в тексте `privacy.text` в локалях | Owner/Admin |
| Проверка и правка черновиков переводов | В коде: `app/i18n/locales/{uz,ru,en,ar}.json` — см. [11](11-content-and-translations.md) | Исполнитель + бизнес |
| Фото товаров | Загружаются позже (`image_file_id` Telegram) | Бизнес |

## 10. Порядок действий (короткая версия)

1. Создать GitHub-репозиторий (раздел 4).
2. Создать тестового бота в `@BotFather`, сохранить токен (раздел 3.1).
3. Узнать Telegram ID владельца через `@userinfobot` (раздел 3.2).
4. Сгенерировать `TELEGRAM_WEBHOOK_SECRET` и `INTERNAL_TICK_SECRET` (раздел 3.3).
5. Создать проект Neon, скопировать pooled и direct URL (раздел 6).
6. Создать аккаунт Render, Web Service (Docker, Free, Frankfurt, health check `/healthz`) (раздел 5).
7. Получить ключ Gemini и минимум один резерв — OpenRouter (раздел 7.3) или Cloudflare Workers AI (раздел 7.2); Groq опционален.
8. Заполнить Environment в Render по таблице раздела 8 (или отдать значения в менеджер паролей тому, кто деплоит).
9. После деплоя выполнить миграции, `scripts/seed_knowledge.py` (наполняет базу знаний 22 проверенными FAQ; подключение к Neon — через `--env-file`, `--database-url` или `DATABASE_DIRECT_URL` в окружении; повторный запуск безопасен) и `scripts/set_webhook.py`, проверить `/healthz` и `getWebhookInfo`.
10. Владелец запускает бота, добавляет администраторов и заполняет бизнес-данные из раздела 9.
11. Бэкапы: сгенерировать ключ `age` (`age-keygen -o ~/age-backup-key.txt`), приватный ключ сохранить офлайн у владельца; в GitHub → Settings → Secrets and variables → Actions добавить `DATABASE_DIRECT_URL` (direct URL Neon) и `BACKUP_AGE_RECIPIENT` (публичный ключ `age1...`); запустить workflow `Encrypted database backup` вручную и проверить восстановление дампа в локальный PostgreSQL по [13](13-admin-guide.md#8-резервное-копирование-и-восстановление).
12. Настроить еженедельную проверку лимитов Render/Neon/AI и `/admin health`; провести пилот по чек-листу [13](13-admin-guide.md#9-пилот-чек-лист-владельца).

## 11. Частые вопросы и подводные камни

- **Где именно хранить секреты?** В менеджере паролей и в Render → Environment. Не в GitHub, не в Google Docs, не в переписке.
- **Что если Render или Neon при регистрации всё же просят карту?** Остановиться и сообщить: по плану оба сервиса должны работать без карты; платные тарифы не подключать.
- **Почему нужны две строки Neon?** Пул (pooled) — для приложения, прямое соединение (direct) — для миграций и резервных копий. Перепутать не критично, но миграции через pooler могут вести себя нестабильно.
- **Почему регион Frankfurt?** Ближе к Каиру и к пользователям, а Render и Neon в одном регионе дают меньшую задержку. Если регион недоступен, выбирается ближайший доступный.
- **Нужен ли свой домен?** Нет: достаточно URL Render. Позже домен можно подключить, поменяв `APP_BASE_URL` и переустановив webhook.
- **Нужны ли Telegram Business, платные AI-ключи, Redis, карта?** Нет. Всё, что требует карты или платного тарифа, в план не входит.
- **Сколько ждать после деплоя?** Первый запрос после 15 минут простоя может занять до ~1 минуты (Render Free засыпает); это заложено в план, дубли webhook защищены идемпотентностью.
- **Кто такой Owner?** Пользователь с Telegram ID из `BOOTSTRAP_OWNER_TELEGRAM_ID`. Только он видит меню «Администраторы» и добавляет остальных.
- **Где хранить приватный ключ `age`?** Только офлайн у владельца (менеджер паролей + резервная копия на флешке/диске вне GitHub и Render). В CI и Render попадает только публичный ключ `BACKUP_AGE_RECIPIENT`. Без приватного ключа восстановить дамп невозможно.
