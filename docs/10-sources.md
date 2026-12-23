# 10. Источники

Проверено 2026-12-23 по официальным страницам. Условия, лимиты и модели могут измениться — перед запуском и при каждом ежемесячном обзоре открывать заново. Всё, что не подтверждено официальной страницей, отмечено как требующее spike.

## 1. Используемые сервисы

### Telegram (обычный бот)

- Telegram Bot Features — BotFather, команды, настройки бота: https://core.telegram.org/bots/features
- Telegram Bot API — `setWebhook`, `secret_token`, `allowed_updates`, `getWebhookInfo`, `sendMessage`, `answerCallbackQuery`, лимиты текста и `callback_data`: https://core.telegram.org/bots/api
- Telegram Bot API — Webhooks guide: https://core.telegram.org/bots/webhooks
- Telegram Bot Platform Developer Terms of Service: https://telegram.org/tos/bot-developers

Что берём: webhook с секретным заголовком, inline-кнопки, reply-кнопку `KeyboardButton.request_location` и `message.location` для адреса доставки, личные чаты, `allowed_updates=["message","callback_query"]`; Telegram Business не используется.

### Neon Free (PostgreSQL)

- Neon Pricing: https://neon.com/pricing
  - Free: $0, постоянный план, карта не требуется; 100 проектов, 100 CU-hours на проект в месяц, 1 ГБ хранилища на проект (20 ГБ на аккаунт), 5 ГБ public egress на проект в месяц.
  - Compute автоматически scale-to-zero после 5 минут неактивности (на Free отключить нельзя); idle-паузы проекта нет; пробуждение обычно за доли секунды.
  - При исчерпании CU-hours или egress compute приостанавливается до следующего периода; при превышении 1 ГБ хранилища блокируется запись; данные не удаляются.
  - Ограниченное окно истории (6 часов) и ручные снапшоты не заменяют собственные бэкапы.

Что берём: один production-проект, pooled URL для приложения, direct URL для миграций и дампов, `/healthz` без БД, редкий `/internal/tick`, контроль CU-hours и размера БД.

### Render Free Web Service (выбранный хостинг)

- Render Pricing: https://render.com/pricing
  - Hobby: $0; 5 ГБ bandwidth, 500 pipeline-minutes, логи 7 дней; Free compute — 512 МБ RAM.
- Deploy for Free: https://render.com/docs/free
  - Free Web Service: 512 МБ RAM, 0.1 CPU, один инстанс, эфемерная ФС, без persistent disk, shell и one-off jobs.
  - 750 Free instance-hours на workspace в месяц; после исчерпания все Free web services приостанавливаются до следующего месяца.
  - Сон после 15 минут без входящего трафика; пробуждение около 1 минуты; Render может перезапускать сервис в любой момент.
  - При превышении bandwidth без платёжного метода все Free-сервисы приостанавливаются; при превышении pipeline minutes отключаются новые сборки; сервис может быть приостановлен при аномальном объёме исходящих обращений к внешним API/БД.
  - Официально: «Do not use them for production applications».
  - Free Render Postgres живёт 30 дней и не имеет бэкапов — не используется; БД только Neon.
- Render Blueprint (`render.yaml`): https://render.com/docs/blueprint-spec

Что берём: один Free Web Service (Docker) с `healthCheckPath: /healthz`, без фоновых задач, с Neon в качестве БД; `plan: free`. Хостинг выбран бизнесом 2026-12-23; ограничения (сон после 15 минут, пробуждение ~1 минута, лимиты instance-hours/bandwidth/pipeline-minutes) приняты на этап пилота и измеряются в spike.

### Gemini API (основной AI-провайдер)

- Rate limits: https://ai.google.dev/gemini-api/docs/rate-limits
  - RPM/TPM/RPD зависят от модели и тарифа, квоты не гарантированы; дневная квота сбрасывается в полночь Pacific Time.
- Gemini API Additional Terms of Service: https://ai.google.dev/gemini-api/terms
  - Unpaid Services: контент используется для улучшения продуктов и машинного обучения, возможен просмотр ревьюерами; запрещено отправлять чувствительные, конфиденциальные и персональные данные.
  - При активном биллинге проект переходит на платные условия — поэтому ключ создаётся только в проекте без биллинга.
- Available regions: https://ai.google.dev/gemini-api/docs/available-regions
  - Египет и Узбекистан входят в список доступных регионов.

Что берём: основной провайдер с явным согласием клиента, redaction, запретом PII и данных заказа; стартовая модель — Gemini 2.5 Flash (справочно), окончательная модель и квоты фиксируются в spike.

### Cloudflare Workers AI (первый резерв)

- Pricing: https://developers.cloudflare.com/workers-ai/platform/pricing/
  - 10 000 Neurons в день бесплатно на Workers Free и Paid; сброс в 00:00 UTC; при превышении операции завершаются ошибкой.
  - Некоторые модели требуют платный способ оплаты (в списке, в частности, семейства DeepSeek V4, Kimi K2.6/K2.7, GLM-5.2/5.3, Inkling); их не выбираем.
  - Цена в Neuron зависит от модели; для бесплатного лимита выбираем недорогую модель, доступную без платёжного метода.

Что берём: первый fallback с собственным дневным бюджетом ниже 10 000 Neurons; проверяем выбранную модель и условия обработки данных до включения.

### Groq Free (второй резерв)

- Rate Limits: https://console.groq.com/docs/rate-limits
  - Free Plan: для `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b` — 10 RPM, 100 RPD, 8K TPM, 200K TPD; лимиты действуют на организацию; точные значения — на `/settings/limits`.
  - При превышении — `429`; OpenAI-совместимый API.

Что берём: второй fallback для коротких структурированных запросов; 100 RPD — общий потолок, не основной канал.

### OpenRouter (справочно, вне цепочки по умолчанию)

- Limits: https://openrouter.ai/docs/api-reference/limits
  - Free-модели с суффиксом `:free`: 20 RPM и 50 RPD при покупке менее $10 кредитов; 1000 RPD при ≥ $10 кредитов.
  - Покупка кредитов платная, поэтому для цели $0 и без карты провайдер не входит в цепочку по умолчанию.

## 2. Рассмотрено и исключено

- **Telegram Business** — [Bot Features: Business Bots](https://core.telegram.org/bots/features#business-bots) и [Telegram Bot Platform ToS §5.4](https://telegram.org/tos/bot-developers#5-4-telegram-business). Business-боты доступны подписчикам Telegram Business и требуют соответствующей подписки; бизнес её не использует и не покупает. Поэтому Business, `business_connections`, `business_connection_id`, `business_*`-события и Secretary Mode исключены из плана полностью.
- **Leapcell Hobby** — [Leapcell Pricing](https://leapcell.io/pricing), [Limitation and Quotas](https://docs.leapcell.io/limit), [Serverless vs. Persistent](https://docs.leapcell.io/serverless-vs-persistent). Hobby: $0, 100 000 serverless-вызовов/мес, но **3 GB-hours** — узкое место (при 0,5 ГБ и 1,5–2 с на запрос это ~10,8–14,4 тыс. запросов/мес); 2 ГБ egress; 100 запросов/мин; read-only ФС кроме `/tmp`; холодный старт до ~250 мс после ~30 минут простоя; при лимите — `429`. Обязательность карты при регистрации на Hobby официально не подтверждена. **Не выбран:** бизнес 2026-12-23 выбрал Render Free; второй хостинг не держим.
- **Google Cloud Run** — [Cloud Run Pricing](https://cloud.google.com/run/pricing). Требует биллинг-аккаунт с картой; free tier — скидка на потребление, а не жёсткий потолок. Исключён из-за цели «без карты».
- **Supabase Free** — [Supabase Pricing](https://supabase.com/pricing). 500 МБ БД, пауза проекта после 7 дней неактивности, нет автоматических бэкапов. Исключён.
- **Koyeb** — [Koyeb Pricing](https://www.koyeb.com/pricing). Бесплатный тариф отсутствует. Исключён.
- **Hugging Face Docker Spaces** — [Hugging Face Pricing](https://huggingface.co/pricing). Docker-пространства платные. Исключены.
- **Northflank Sandbox** — [Northflank Pricing](https://northflank.com/pricing). Требуется платёжный метод/карта. Исключён.
- **Sevalla** — [Sevalla Pricing](https://sevalla.com/pricing/). Требуется карта. Исключена.
- **Back4app Free** — [Back4app Pricing](https://www.back4app.com/pricing). Ограниченные ресурсы (ориентировочно 0.25 CPU/256 МБ), регион США, поведение при простое не подтверждено. Не выбран.
- **Render Postgres Free** — [Render Free: Free Postgres](https://render.com/docs/free#free-postgres). База удаляется через 30 дней после создания (с 14-дневным грейс-периодом на апгрейд), бэкапов нет. Не используется.
- **Платные тарифы и overage** Leapcell, Render, Neon, Gemini, Cloudflare, Groq, OpenRouter — противоречат цели $0 и запрету привязки карты; автоматически не подключаются.

## 3. Что осталось проверить перед реализацией

- **Render Free (выбранный хостинг):** регистрация и деплой без платёжной карты; фактический холодный старт после 15 минут простоя и его влияние на первый ответ клиенту; расход instance-hours/bandwidth на 100 тестовых webhook; актуальные лимиты instance-hours/bandwidth/pipeline minutes и уведомления при приближении к ним; доступный регион и задержка до Neon; поведение при исчерпании лимитов и перезапусках.
- **Neon Free:** фактический расход CU-hours при типичном дне пилота; задержка пробуждения compute из выбранного региона; актуальный pooled/direct URL и поведение при исчерпании лимитов.
- **Gemini:** конкретная бесплатная модель со structured output, её RPM/TPM/RPD в AI Studio для проекта без биллинга и доступность для Египта.
- **Cloudflare Workers AI:** конкретная модель, доступная на Workers Free без платёжного метода; её стоимость в Neurons на типичный запрос; условия обработки данных.
- **Groq:** актуальные лимиты Free Plan в `/settings/limits` для выбранной модели; условия обработки данных.
- **GitHub Free:** актуальные минуты Actions для приватного репозитория, поведение scheduled workflow и лимиты хранения артефактов/репозитория для бэкапов.
- **После запуска:** ежемесячно перепроверять условия и лимиты всех бесплатных сервисов и обновлять отчёт о стоимости ([07](07-free-tier-and-deployment.md)).
