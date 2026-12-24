# AI Sales Assistant для узбекской самсы

Telegram-ассистент для продажи самсы и домашнего томатного сока: 4 языка, заказ кнопками,
геолокация для доставки, ручная цена доставки от администратора, предзаказы по датам,
оплата наличными. Подробный план — в [docs/README.md](docs/README.md).

## Статус

Этап 2 (каркас) — начат:

- [x] структура репозитория, `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `render.yaml`, `.env.example`;
- [x] `app/config.py`: настройки из env, заглушки `replace-with-...`, запрет заглушек в production/staging;
- [x] FastAPI: `/healthz` (без БД), `/readyz`, `/internal/tick`, `POST /telegram/webhook` с проверкой секрета;
- [x] канальный слой: `InboundEvent`, `MessagingPort`, нормализация update (сообщения, геолокация, callback), клиент Bot API, клавиатура геолокации;
- [x] доменные правила и константы: статусы заказа/оплаты, state machine, RBAC, кратность/упаковки, доставка и ручная цена, бизнес-дата;
- [x] i18n: словари `uz/ru/en/ar` (147 ключей из `docs/11-content-and-translations.md`), плюрализация, fallback, форматтеры, RTL-марки;
- [x] AI-интерфейс, `DisabledProvider` и цепочка fallback `AIChain` (таймауты, проверка intent/товара/FAQ);
- [x] Alembic (пустой каркас), `scripts/set_webhook.py`, `scripts/generate_secrets.py`;
- [x] тесты.

Дальше (этап 2): ORM-модели и первая миграция, репозитории, дедупликация `telegram_updates`,
outbox, `/start` и выбор языка, деплой на Render Free + Neon Free.

## Быстрый старт (локально)

Нужны Python 3.12+, Docker Desktop и токен бота из BotFather. Подробная инструкция —
в [docs/LOCAL_DEV.md](docs/LOCAL_DEV.md).

```bash
cp .env.example .env          # впишите TELEGRAM_BOT_TOKEN из BotFather (файл в .gitignore)
./scripts/local.sh setup      # .venv, зависимости, PostgreSQL в Docker, миграции, проверка
./scripts/local.sh polling    # запуск бота через long polling (без туннеля и webhook)
```

Бот запущен, пока процесс работает в терминале (`Ctrl+C` — остановить). В фоне:
`./scripts/local.sh polling --background`, статус — `./scripts/local.sh status`,
остановка — `./scripts/local.sh stop`.

Другие команды скрипта:

```bash
./scripts/local.sh db                   # только поднять PostgreSQL
./scripts/local.sh migrate              # применить миграции Alembic
./scripts/local.sh doctor               # проверить токен, БД, миграции, Telegram API
./scripts/local.sh web                  # FastAPI/uvicorn (webhook-режим, нужен публичный HTTPS)
./scripts/local.sh test                 # ruff + unit-тесты
./scripts/local.sh test --integration   # + интеграционные тесты (очищают локальную БД)
./scripts/local.sh help                 # справка по всем командам
```

Проверки вручную:

```bash
.venv/bin/ruff check app tests scripts alembic
.venv/bin/pytest
.venv/bin/python scripts/sync_translations.py --check
```

Локали (`app/i18n/locales/*.json`) генерируются из таблиц перевода в
`docs/11-content-and-translations.md`:

```bash
.venv/bin/python scripts/sync_translations.py           # перезаписать JSON
.venv/bin/python scripts/sync_translations.py --check   # проверить актуальность
```

## Заглушки вместо доступов

Пока нет реальных ID и ключей, в `.env.example` и `render.yaml` стоят заглушки:

- `TELEGRAM_BOT_TOKEN=replace-with-telegram-bot-token`
- `TELEGRAM_WEBHOOK_SECRET=replace-with-webhook-secret`
- `BOOTSTRAP_OWNER_TELEGRAM_ID=0`
- `INTERNAL_TICK_SECRET=replace-with-internal-tick-secret`
- `DATABASE_URL` / `DATABASE_DIRECT_URL` — локальный PostgreSQL
- `GEMINI_API_KEY`, `CLOUDFLARE_*`, `OPENROUTER_API_KEY`, `GROQ_API_KEY` — `replace-with-...`

Локально (`ENVIRONMENT=development`) приложение стартует с заглушками и пишет в лог
предупреждение `configuration_placeholders_in_use`. В `production`/`staging` старт
прерывается с `ConfigurationError`, пока заглушки не заменены (значения в ошибку не попадают).

Секреты можно сгенерировать так:

```bash
python scripts/generate_secrets.py
```

Локали (`app/i18n/locales/*.json`) генерируются из таблиц перевода в
`docs/11-content-and-translations.md`:

```bash
python scripts/sync_translations.py           # перезаписать JSON
python scripts/sync_translations.py --check   # проверить актуальность
```

## Эндпоинты

| Метод | Путь | Назначение |
|---|---|---|
| `GET` | `/healthz` | Процесс жив; БД не трогает (не будит Neon) |
| `GET` | `/readyz` | Короткая проверка БД; `503`, если БД недоступна |
| `POST` | `/internal/tick` | Уборка по секрету `X-Internal-Tick-Secret` (пока заглушка) |
| `POST` | `/telegram/webhook` | Update от Telegram; секрет в `X-Telegram-Bot-Api-Secret-Token` |

Документация FastAPI (`/docs`, `/openapi.json`) отключена.

Webhook (когда появится токен бота и публичный URL):

```bash
python scripts/set_webhook.py            # setWebhook + getWebhookInfo
python scripts/set_webhook.py --info     # только проверить
```

## Структура

```text
app/
  main.py, config.py, logging_setup.py
  web/        internal.py, telegram.py
  channels/   base.py, telegram/{client,normalize,webhook,keyboards}.py
  domain/     common, conversations, admins, catalog, delivery, ordering, customers, calendar, payments, support
  ai/         base.py, disabled.py
  i18n/       translator.py, formatters.py, locales/{uz,ru,en,ar}.json
  db/         base.py, session.py, models/, repositories/
alembic/      env.py, script.py.mako, versions/
scripts/      set_webhook.py, generate_secrets.py
tests/
docs/         план проекта (13 Markdown-файлов)
```

Правило зависимостей: `domain` не импортирует `channels`, `ai`, `web`, `db.models`; `channels`
и `ai` зависят от доменных интерфейсов, но не наоборот. Миграции запускаются отдельно
(`alembic upgrade head`, использует `DATABASE_DIRECT_URL`), не при старте приложения.
