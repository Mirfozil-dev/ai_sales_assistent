# Локальный запуск

Как поднять бота и приложение на своём компьютере без деплоя и без публичного HTTPS-адреса.
Основной локальный режим — **long polling**: скрипт сам забирает обновления у Telegram,
поэтому туннель (ngrok/cloudflared) и webhook не нужны. В production на Render работает
webhook.

## Что нужно

- Python **3.12+** (`python3 --version`).
- **Docker Desktop** (или Docker Engine + `docker compose`) для локального PostgreSQL.
  Можно использовать и свой PostgreSQL — тогда задайте `LOCAL_DATABASE_URL`.
- Токен бота из **@BotFather** (вид `123456789:AA...`).
- Доступ в интернет к `api.telegram.org` (в некоторых сетях подключение может подвисать — см. «Если что-то не работает»).

## Быстрый старт

Из корня репозитория (`~/Desktop/Projects/AI_Sales_Assistent`):

```bash
# 1. Создать локальный .env и вписать токен бота (файл в .gitignore, не коммитится)
cp .env.example .env
$EDITOR .env            # TELEGRAM_BOT_TOKEN=123456789:AA...

# 2. Подготовить окружение: .venv, зависимости, PostgreSQL, миграции, проверка
./scripts/local.sh setup

# 3. Запустить бота
./scripts/local.sh polling
```

После строки `Бот @<username> запущен в режиме polling` откройте бота в Telegram и
напишите `/start` — должен появиться выбор языка, затем меню.

Остановить — `Ctrl+C` в терминале (или `./scripts/local.sh stop`, если запускали с `--background`).

### Запуск в фоне

```bash
./scripts/local.sh polling --background
./scripts/local.sh status
tail -f .run/polling.log      # смотреть лог
./scripts/local.sh stop       # остановить polling/web
```

При старте `scripts/run_polling.py` сам вызывает `deleteWebhook`, если webhook был
установлен (например, после деплоя на Render): иначе Telegram не отдаёт обновления
через `getUpdates`. Два polling-процесса одновременно запускать нельзя — Telegram
ответит `409 Conflict`.

## Команды `scripts/local.sh`

| Команда | Что делает |
|---|---|
| `setup` | Создаёт `.env` из `.env.example` (если его нет), `.venv`, ставит зависимости `pip install -e '.[dev]'`, поднимает PostgreSQL, применяет миграции Alembic, запускает `doctor`. Существующий `.env` не перезаписывает. |
| `db` | `docker compose up -d db` и ожидание готовности PostgreSQL (до 30 сек). |
| `migrate` | `alembic upgrade head` к локальной БД. |
| `polling` | Запускает бота через `getUpdates` (`scripts/run_polling.py`) в текущем терминале. |
| `polling --background` | То же в фоне: PID в `.run/polling.pid`, лог в `.run/polling.log`. |
| `web` | Запускает `uvicorn app.main:app --reload` на `http://127.0.0.1:PORT` (webhook-режим). |
| `web --background` | То же в фоне без `--reload`: `.run/web.pid`, `.run/web.log`. |
| `status` | Показывает, запущены ли `polling`/`web` через скрипт, и статус контейнера БД. |
| `stop` | Останавливает фоновые `polling`/`web`, запущенные скриптом (по pid-файлам в `.run/`). |
| `test` | `ruff check app tests scripts alembic` + unit-тесты. |
| `test --integration` | Плюс интеграционные тесты с PostgreSQL. **Внимание:** они очищают таблицы локальной БД (`TRUNCATE ... CASCADE`). |
| `doctor` | Проверяет `.venv`, `.env`, токен, доступность PostgreSQL, ревизию миграций, `getMe`, наличие webhook и настроенных AI-провайдеров. Секреты не печатает. |
| `ai-check` | Делает один тестовый запрос через AI-цепочку (`extract` и `match_faq`) и печатает активных провайдеров, модели (включая резервные) и результат. Ключи не выводятся. |
| `help` | Справка по командам. |

Скрипт всегда направляет приложение и миграции на **локальную** БД:

```text
DATABASE_URL=DATABASE_DIRECT_URL=postgresql+asyncpg://samsa:samsa@localhost:5432/samsa
ENVIRONMENT=development
```

эти переменные экспортируются поверх `.env`, поэтому даже если в `.env` прописан Neon
или `ENVIRONMENT=production`, локальный запуск их не затронет. Переопределить можно так:

```bash
LOCAL_DATABASE_URL='postgresql+asyncpg://user:pass@localhost:5432/mydb' ./scripts/local.sh migrate
```

## Что должно быть в `.env`

Минимум для локального запуска бота:

```dotenv
ENVIRONMENT=development
TELEGRAM_BOT_TOKEN=123456789:AA...      # токен из BotFather
TELEGRAM_WEBHOOK_SECRET=...             # нужен только для webhook-режима; для polling не обязателен
BOOTSTRAP_OWNER_TELEGRAM_ID=0           # ваш Telegram ID, если хотите стать Owner в локальной БД
DATABASE_URL=postgresql+asyncpg://samsa:samsa@localhost:5432/samsa
```

- Файл `.env` в `.gitignore` — **не коммитьте его** и не вставляйте реальные токены в
  `.env.example`, `render.yaml`, документацию или тесты.
- В `development` заглушки `replace-with-...` допустимы (кроме токена бота — без него
  бот не запустится). В `production`/`staging` приложение не стартует с заглушками.
- `BOOTSTRAP_OWNER_TELEGRAM_ID` — числовой Telegram ID (узнать через @userinfobot).
  Для обычного клиентского теста можно оставить `0`.
- Кнопочный сценарий (язык, каталог, корзина, календарь, заказ) работает без AI-ключей
  и без внешних вызовов. Свободный текст обрабатывает AI: при выборе языка согласие
  фиксируется автоматически (в приветствии есть подсказка про свободный текст и
  `/privacy`), поэтому ответ AI приходит сразу; при `AI_ENABLED=false` или без ключей
  свободный текст отвечает «AI временно недоступен» и предлагает кнопки. Чтобы локально
  проверить Gemini, впишите `GEMINI_API_KEY` (и при необходимости
  `GEMINI_MODEL=gemini-3.5-flash-lite`) в `.env`; тогда свободный текст пойдёт в Gemini,
  а `./scripts/local.sh ai-check` сделает один тестовый запрос. Резервные модели Gemini
  задаются через запятую в `GEMINI_FALLBACK_MODELS` (по умолчанию
  `gemini-3.1-flash-lite-preview`). Временно вместо Groq резервом работает OpenRouter:
  заполните `OPENROUTER_API_KEY` (модели — `OPENROUTER_MODEL` и
  `OPENROUTER_FALLBACK_MODELS`, по умолчанию бесплатные `:free`-модели; адаптер отключает
  reasoning). Также можно заполнить `CLOUDFLARE_ACCOUNT_ID`/`CLOUDFLARE_API_TOKEN`/
  `CLOUDFLARE_MODEL`; Groq (`GROQ_API_KEY`/`GROQ_MODEL`) остаётся опциональным, если
  добавить `groq` в `AI_PROVIDER_CHAIN`. Цепочка идёт в порядке `AI_PROVIDER_CHAIN`;
  при сбое модели/провайдера она переключается на следующую модель или провайдера;
  `ai-check` покажет активных провайдеров и модели.
- После выбора языка бот пишет приветствие и показывает постоянное меню кнопок у поля
  ввода (reply-клавиатура): «Заказать», «Меню», «Мои заказы», «Язык», «Помощь», «О нас».
  При подключённом AI в приветствии есть подсказка, что можно нажать кнопку или написать
  свободный текст — на него сразу ответит AI.
- Политика и согласие: команда `/privacy` в боте показывает срок хранения, активных
  AI-провайдеров и кнопку отзыва/включения согласия. После отзыва свободный текст
  переходит в режим кнопок. Лимиты AI и окно уведомления
  владельца о полном отказе задаются в `.env`: `AI_DAILY_REQUEST_LIMIT`,
  `AI_RPM_LIMIT`, `AI_TOTAL_TIMEOUT_MS`, `AI_CUSTOMER_DAILY_LIMIT`,
  `AI_CUSTOMER_COOLDOWN_SECONDS`, `AI_ALERT_WINDOW_SECONDS` (см. `.env.example`).
- Сгенерировать секреты: `python scripts/generate_secrets.py`.

## Ручной запуск (без скрипта)

Если нужно выполнить шаги вручную:

```bash
cd ~/Desktop/Projects/AI_Sales_Assistent

python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'

docker compose up -d db
export DATABASE_URL='postgresql+asyncpg://samsa:samsa@localhost:5432/samsa'
export DATABASE_DIRECT_URL="$DATABASE_URL"
export ENVIRONMENT=development

.venv/bin/alembic upgrade head          # один раз и после новых миграций
.venv/bin/python scripts/run_polling.py # бот через long polling
```

Миграции **не** запускаются автоматически при старте приложения — их нужно применять
отдельно (приложением, скриптом `setup`/`migrate` или командой выше).

## Webhook-режим локально (через туннель)

Нужен, если хотите проверить именно `POST /telegram/webhook` или сам FastAPI:

1. Поднимите туннель к локальному порту 8000, например:

   ```bash
   cloudflared tunnel --url http://localhost:8000
   # или: ngrok http 8000
   ```

2. Укажите публичный HTTPS-адрес в `.env`:

   ```dotenv
   APP_BASE_URL=https://<ваш-туннель>
   TELEGRAM_WEBHOOK_SECRET=<openssl rand -hex 32>
   ```

3. Запустите приложение и установите webhook:

   ```bash
   ./scripts/local.sh web --background     # или: ./scripts/local.sh web
   python scripts/set_webhook.py           # setWebhook + getWebhookInfo
   python scripts/set_webhook.py --info    # только проверить
   ```

4. Проверка живости: `curl http://127.0.0.1:8000/healthz` (БД не трогает) и
   `curl http://127.0.0.1:8000/readyz` (проверяет PostgreSQL).

Чтобы вернуться к polling, остановите `web` и запустите `./scripts/local.sh polling` —
скрипт сам снимет webhook через `deleteWebhook`. Вручную снять webhook можно тем же
методом API `deleteWebhook`; `scripts/set_webhook.py` его не удаляет.

## Тесты и проверки

```bash
./scripts/local.sh test                 # ruff + unit-тесты (БД не нужна)
./scripts/local.sh test --integration   # + интеграционные тесты PostgreSQL
```

Интеграционные тесты пропускаются, если `TEST_DATABASE_URL` не задан. При
`test --integration` скрипт сам задаёт его на локальную БД и применяет миграции.
**Интеграционные тесты очищают рабочие таблицы локальной БД** — не запускайте их на
базе с нужными вам данными.

Проверить актуальность локалей:

```bash
.venv/bin/python scripts/sync_translations.py --check
```

## Если что-то не работает

| Симптом | Что делать |
|---|---|
| `docker: command not found` / `Cannot connect to the Docker daemon` | Запустите Docker Desktop. Или поднимите свой PostgreSQL и задайте `LOCAL_DATABASE_URL`. |
| `PostgreSQL не стал готов за 30 секунд` | `docker compose logs db`; проверьте, что порт 5432 не занят другим PostgreSQL. |
| `TELEGRAM_BOT_TOKEN не задан или имеет неверный формат` | Впишите токен из BotFather в `.env` (не в `.env.example`). Формат: `<число>:<символы>`. |
| `Ошибка Telegram API (getMe, код 401)` | Токен неверный или отозван — перевыпустите в BotFather и обновите `.env`. Если токен раньше попадал в файлы репозитория, его нужно перевыпустить. |
| `409 Conflict` / `terminated by other getUpdates request` | Уже работает другой polling-процесс или установлен webhook. Проверьте `ps aux \| grep run_polling` и `./scripts/local.sh status`, лишние процессы остановите (`./scripts/local.sh stop`), затем перезапустите. |
| `Не удалось запустить polling: ConnectTimeout` | Проблема с сетью/доступом к `api.telegram.org` (VPN, файрвол, нестабильный провайдер). Проверьте `curl -I https://api.telegram.org/` и повторите запуск. |
| Бот молчит, в логе `PostgreSQL: НЕДОСТУПЕН` | `./scripts/local.sh db`, затем `./scripts/local.sh migrate`. |
| `Миграции: не применены` / ошибки таблиц | `./scripts/local.sh migrate` (или `setup`). |
| Не отвечает на `/start` в webhook-режиме | `python scripts/set_webhook.py --info`: проверьте `url`, `pending_update_count` и `last_error_message`; `APP_BASE_URL` должен быть публичным HTTPS. |
| Забыли остановить фонового бота | `./scripts/local.sh stop` (или `kill <PID>` из `.run/polling.pid`). |

## Где смотреть логи и данные

- Лог фонового polling: `.run/polling.log`; web: `.run/web.log`.
- Логи приложения — JSON в stdout (без текстов сообщений и секретов).
- PostgreSQL в Docker: данные в volume `pgdata`, подключение
  `docker compose exec db psql -U samsa -d samsa`.
- Таблицы заказов/диалогов можно смотреть там же; тестовые данные после
  `test --integration` очищаются.

## Безопасность

- `.env` и `.run/` — локальные, в `.gitignore`. Не добавляйте их в git.
- В репозитории (`.env.example`, `render.yaml`, `docs/`) — только плейсхолдеры
  `replace-with-...` и `BOOTSTRAP_OWNER_TELEGRAM_ID=0`.
- `scripts/local.sh` и `scripts/run_polling.py` предназначены для разработки;
  production запускается на Render в Docker с webhook (`render.yaml`, `Dockerfile`).
