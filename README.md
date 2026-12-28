# AI Sales Assistant для узбекской самсы

Telegram-ассистент для продажи самсы и домашнего томатного сока: 4 языка, заказ кнопками,
геолокация для доставки, ручная цена доставки от администратора, предзаказы по датам,
оплата наличными. Подробный план — в [docs/README.md](docs/README.md).

## Статус

Реализованы этапы 2–7 и этап 8 в части кода:

- [x] FastAPI, webhook с секретом и дедупликацией, outbox, PostgreSQL + Alembic, i18n `uz/ru/en/ar` (512 ключей, RTL);
- [x] клиентский сценарий: каталог/корзина, inline-календарь, транзакционные брони, доставка с геолокацией и ручной ценой, самовывоз, обязательный телефон для связи (кнопка «Отправить контакт» или текст) и показ Telegram клиента в предпросмотре и у администратора, резюме, заказ, оплата/возврат;
- [x] AI-слой: согласие и `/privacy`, redaction, FAQ из проверенной базы знаний (стартовый набор из 22 записей на 4 языках, `scripts/seed_knowledge.py`), прямой сценарий самовывоза из свободного текста («хочу 2 самсы с курицей самовывоз» → черновик → телефон → предпросмотр), цепочка Gemini → Cloudflare → OpenRouter с fallback моделей, лимиты, предохранитель, уведомление администраторов о полном отказе AI;
- [x] админ-чат `/admin`: администраторы, заказы (назначение исполнителя, статусы, оплата), поддержка/human takeover, каталог, доставка, календарь, сок на сегодня, база знаний, `/admin health`, смена собственного языка интерфейса (раздел «Язык», в т. ч. узбекский);
- [x] этап 8 (код): `/internal/tick` с идемпотентной уборкой, ретенцией и дневной сводкой; шифрованные бэкапы `scripts/backup.py` и `.github/workflows/backup.yml`; CI; нагрузочные/хаотичные тесты; [инструкция администратора](docs/13-admin-guide.md) и [инструкция для клиента](docs/14-user-guide.md);
- [ ] осталось на staging с реальными доступами: реальный бэкап и восстановление, проверка рубильников и паузы при недоступности Render, замеры лимитов, пилот.

Документация: [docs/README.md](docs/README.md), локальная разработка — [docs/LOCAL_DEV.md](docs/LOCAL_DEV.md), как пользоваться ботом — [для клиента](docs/14-user-guide.md) и [для администратора](docs/13-admin-guide.md), узбекские версии — [mijoz uchun](docs/14-user-guide.uz.md) и [administrator uchun](docs/13-admin-guide.uz.md), бэкапы/восстановление — [docs/13-admin-guide.md](docs/13-admin-guide.md#8-резервное-копирование-и-восстановление).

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

Шифрованный бэкап и восстановление (нужны `pg_dump`, `pg_restore` и `age`):

```bash
python scripts/backup.py --out-dir backups          # DATABASE_DIRECT_URL + BACKUP_AGE_RECIPIENT
python scripts/backup.py --restore backups/<file>.dump.age \
  --identity ~/age-backup-key.txt --target-url postgresql://user:pass@localhost:5432/samsa_restore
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
