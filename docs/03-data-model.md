# 03. Модель данных

## 1. Общие правила

- СУБД — PostgreSQL. Все изменения схемы — через Alembic; миграции не запускаются автоматически при старте приложения на Render.
- Первичные ключи сущностей — UUID (генерируются приложением или `gen_random_uuid()`), у журналов — `bigserial`. Публичные номера заказов/тикетов — отдельные короткие строки.
- Деньги — только `NUMERIC(12,2)`, в Python — `Decimal`. Валюта MVP — `EGP`, хранится рядом с суммой. `float`/`REAL`/`DOUBLE PRECISION` для денег запрещены.
- Моменты времени — `TIMESTAMPTZ`, сохраняются в UTC. Даты календаря — локальная дата бизнеса (`DATE` в `Africa/Cairo`). В MVP клиент выбирает только дату; время и слоты не выбираются.
- Перечисления — `VARCHAR` + `CHECK` (проще мигрировать, чем нативный PostgreSQL enum). Допустимые значения перечислены ниже.
- `JSONB` — только для контекста диалога, снимков аудита, payload токенов и настроек, не для денег, ключей и отношений.
- Все внешние ключи имеют явное поведение `ON DELETE` (`RESTRICT` по умолчанию для справочников и заказов, `CASCADE` только для переводов/позиций).
- Production-БД — Neon Free. Data API/PostgREST не включаются; приложение подключается по TLS через pooled connection, миграции — через direct connection. Права приложения минимальны; RLS как единственная защита не используется, потому что публичного API у БД нет.

## 2. Клиенты, язык, каналы и диалоги

| Таблица | Назначение и ключевые поля | Ограничения/индексы |
|---|---|---|
| `customers` | `id`, `telegram_user_id BIGINT UNIQUE`, `username`, `first_name`, `created_at`, `updated_at` | Клиент идентифицируется по Telegram user ID из личного чата с ботом |
| `customer_language_preferences` | `customer_id PK/FK`, `language_code CHAR(2)`, `source` (`onboarding`/`settings`), `set_at`, `updated_at` | `CHECK language_code IN ('uz','ru','en','ar')`; запись создаётся только после явного выбора |
| `customer_consents` | `id`, `customer_id`, `consent_type` (`ai_processing`), `policy_version`, `provider_chain_version`, `granted_at`, `revoked_at`, `conversation_id`, `source` | Частичный уникальный индекс на активное согласие по `(customer_id, consent_type, policy_version, provider_chain_version) WHERE revoked_at IS NULL` |
| `customer_channels` | `id`, `customer_id`, `channel_type` (`telegram_bot`), `bot_id`, `external_chat_id`, `external_user_id`, `created_at`, `last_seen_at` | `UNIQUE(channel_type, bot_id, external_chat_id)`; один клиент может иметь несколько чатов с разными ботами, но в MVP используется один бот |
| `conversations` | `id`, `customer_id`, `customer_channel_id`, `channel_type` (`telegram_bot`), `bot_id`, `external_chat_id`, `flow_state`, `context JSONB`, `version INT`, `handling_mode` (`bot`/`human`), `handling_by_admin_id NULL`, `handling_lease_until`, `last_customer_message_at`, `created_at`, `updated_at` | `UNIQUE(channel_type, bot_id, external_chat_id)`; индексы по `customer_id`, `handling_mode`; `CHECK flow_state IN ('language','idle','browsing','cart','choosing_date','choosing_fulfillment','entering_location','entering_phone','reviewing_draft','awaiting_admin_approval','awaiting_customer_acceptance','support')` |
| `callback_tokens` | `token VARCHAR(16) PK`, `conversation_id FK`, `customer_id FK`, `action VARCHAR(64)`, `payload JSONB`, `single_use BOOLEAN`, `expires_at TIMESTAMPTZ`, `consumed_at NULL`, `created_at` | Токен генерируется криптографически; `callback_data` = префикс `'t:'` + `token`, ≤ 64 байт; индекс по `expires_at`; критичные действия — `single_use=true`; при проверке сверяются `from.id`, диалог, версия сущности и срок |
| `conversation_messages` | `id`, `conversation_id`, `ticket_id NULL`, `direction` (`in`/`out`), `sender_type` (`customer`/`bot`/`admin`/`system`), `sender_admin_id NULL` (FK `admin_users`, автор-администратор relay-ответа), `external_message_id NULL`, `reply_to_external_message_id NULL`, `text_content NULL`, `language_code`, `is_ai_generated`, `delivery_status`, `created_at` | Уникальность входящего сообщения по `(conversation_id, external_message_id) WHERE direction='in'`; текст не хранится дольше срока хранения (см. раздел 10) |
| `telegram_updates` | `update_id BIGINT PK`, `dedup_key UNIQUE`, `status` (`processing`/`done`/`failed`), `attempts`, `lease_until`, `last_error` (без секретов и текста), `received_at`, `processed_at` | Индекс по `status, lease_until`; идемпотентность входящих |
| `outbound_messages` | `id`, `dedup_key UNIQUE`, `conversation_id`, `kind`, `text_content`, `reply_markup JSONB`, `status` (`pending`/`sending`/`sent`/`failed`/`undeliverable`/`uncertain`), `attempts`, `telegram_message_id NULL`, `last_error`, `created_at`, `sent_at`, `deleted_at NULL` | `uncertain` не отправляется автоматически; индекс по `status, created_at`; `deleted_at` отмечает старые сообщения-меню (ответы `update:<id>:<n>` с `inline_keyboard`), удалённые из чата при переходе в новый раздел/шаг |

`conversations.context` хранит только идентификаторы и минимум данных: `draft_order_id`, `selected_date`, `fulfillment_type`, `delivery_zone_id`, `cart_items` (`product_id`, `units`). Геолокация и координаты хранятся в `orders`, а не в JSON-контексте. Режим сока (`preorder`/`ready_stock`) вычисляется по дате и не хранится как пользовательский выбор.

## 3. Администраторы, аудит и настройки

| Таблица | Назначение и ключевые поля | Ограничения |
|---|---|---|
| `admin_roles` | `id`, `code UNIQUE` (`owner`/`admin`/`operator`), `name`, `permissions JSONB` (массив кодов прав), `created_at` | Роли засеваются миграцией/скриптом; набор прав валидируется по константам кода |
| `admin_users` | `id`, `telegram_user_id UNIQUE`, `role_id FK`, `display_name`, `language_code` (язык админ-интерфейса), `is_active`, `created_by_admin_id NULL`, `created_at`, `updated_at`, `deactivated_at` | Первый `owner` создаётся из `BOOTSTRAP_OWNER_TELEGRAM_ID`; остальных администраторов Owner добавляет через бота; нельзя деактивировать последнего owner |
| `admin_audit_log` | `id`, `admin_user_id NULL` (NULL для системы), `action`, `entity_type`, `entity_id`, `before JSONB`, `after JSONB`, `request_id`, `created_at` | Индексы по `(entity_type, entity_id, created_at)`, `(admin_user_id, created_at)` |
| `admin_reply_sessions` | `admin_user_id PK/FK`, `ticket_id FK`, `created_at`, `expires_at` | Один незавершённый ответ администратора в поддержку; следующий текст от этого администратора уходит в тикет; сессия истекает и очищается кнопкой «Отмена» |
| `business_settings` | `key PK`, `value JSONB`, `updated_by_admin_id`, `updated_at` | Часовой пояс, валюта, TTL броней/принятия, параметры календаря по умолчанию (горизонт, дневной лимит, дедлайн, лимиты по товарам), `orders_paused` (пауза приёма заказов), адрес/место и часы самовывоза (заполняет администратор), контакты для `/privacy` (позже), `maintenance.daily_summary_date` (дата последней дневной сводки `/internal/tick`; служебная запись без администратора). Секреты AI и Telegram здесь не хранятся. Флагов Business нет |

Коды прав: `orders.view_all`, `orders.view_assigned`, `orders.review`, `orders.override_delivery`, `orders.update_status`, `orders.mark_paid`, `orders.refund`, `orders.cancel`, `orders.assign`, `support.handle`, `catalog.manage`, `delivery.manage`, `calendar.manage`, `ready_stock.manage`, `knowledge.manage`, `admins.manage`, `audit.view`, `settings.manage`. Матрица ролей — в [01](01-scope-and-workflows.md).

Добавление администратора — это операция Owner: создать/обновить `admin_users` с `telegram_user_id`, ролью, именем и языком; деактивация выставляет `is_active=false` и `deactivated_at`, не удаляя строку и историю. Неизвестный Telegram ID не имеет прав, пока Owner его не добавил.

## 4. Каталог и база знаний

| Таблица | Назначение и ключевые поля | Ограничения |
|---|---|---|
| `products` | `id`, `sku UNIQUE`, `price NUMERIC(12,2)` (за продажную единицу), `currency` (`EGP`), `pack_size INT`, `min_qty INT` (в штуках), `qty_step INT` (в штуках), `lead_time_days INT`, `same_day_ready_stock BOOLEAN`, `is_active`, `sort_order`, `image_file_id NULL`, `created_at`, `updated_at` | `CHECK price >= 0`, `pack_size > 0`, `qty_step > 0`, `qty_step % pack_size = 0`, `qty_step >= pack_size`, `min_qty > 0`, `min_qty % qty_step = 0`, `min_qty >= pack_size`, `lead_time_days >= 0`; цена — единственный источник истины |
| `product_translations` | `(product_id, locale) PK`, `name`, `short_name` (для кнопок), `description`, `unit_label` (например, «упаковка 4 шт.», «1 л») | `locale IN ('uz','ru','en','ar')`; для активного товара обязательны все 4 перевода (проверка сервисом при активации) |
| `knowledge_entries` | `id`, `key UNIQUE`, `category`, `is_active`, `sort_order`, `created_at`, `updated_at` | Проверенные FAQ/бизнес-сведения; без цен, ориентиров/стоимости доставки и персональных данных |
| `knowledge_translations` | `(entry_id, locale) PK`, `question`, `answer` | Ответы в конце оформляются шаблоном; AI только выбирает запись, но не дополняет её фактами |

### Как поля товара работают на примере меню

| SKU | `price` | `pack_size` | `qty_step` | `min_qty` | `lead_time_days` | `same_day_ready_stock` | Что разрешено |
|---|---|---|---|---|---|---|---|
| `samosa_beef` | 110.00 | 4 | 4 | 4 | 0 | `false` | 1 упаковка = 4 шт., 2 упаковки = 8 шт.; 1/2/3 шт. отклоняются; сегодня и будущая дата — если дата открыта |
| `samosa_chicken` | 85.00 | 4 | 4 | 4 | 0 | `false` | то же |
| `tomato_juice_1l` | 85.00 | 1 | 1 | 1 | 0 | `true` | сегодня — только из открытого остатка на сегодня; будущая дата — предзаказ, если дата открыта |

Клиент выбирает число продажных единиц `units` (упаковок/литров). Backend считает `qty_pieces = units * pack_size` и проверяет: `qty_pieces >= min_qty`, `qty_pieces % qty_step = 0`, `units > 0`. Для самсы `units=1 → 4 шт.`, `units=2 → 8 шт.`; дробных упаковок нет. Для сока `units = литры`. Цена в `order_items.unit_price` — цена за продажную единицу, `line_total = units * unit_price`.

**Режим позиции** определяется backend при бронировании: если `same_day_ready_stock = true` и `scheduled_date` равна сегодняшней бизнес-дате, позиция получает `fulfillment_mode='ready_stock'`; иначе — `preorder`. Для самсы всегда `preorder`. Клиент не выбирает режим вручную.

## 5. Доставка, самовывоз и ориентир цены

> **Главное правило:** финальную стоимость доставки для любого заказа с доставкой всегда вводит администратор. `delivery_tariffs` хранит только **ориентир** для Nasr City, который показывается клиенту как «примерно» и никогда не подставляется в `orders.delivery_fee` автоматически.

| Таблица | Назначение и ключевые поля | Ограничения/индексы |
|---|---|---|
| `delivery_zones` | `id`, `code UNIQUE`, `name`, `description`, `pricing_mode` (`estimate`/`negotiated`), `is_active`, `admin_notes`, `sort_order`, `created_by_admin_id`, `updated_by_admin_id`, `created_at`, `updated_at` | Удаление запрещено при ссылках из заказов; вместо удаления — `is_active=false`. Базовые зоны: `nasr_city` (`estimate` — показывает ориентир) и `outside_nasr_city` (`negotiated` — без ориентира). Режим влияет только на подсказку клиенту, не на итоговую цену |
| `delivery_zone_areas` | `id`, `zone_id FK`, `area_name`, `normalized_name`, `is_active`, `created_at`, `updated_at` | `UNIQUE(zone_id, normalized_name)`; частичный уникальный индекс на `normalized_name WHERE is_active`. Таблица обязательна в схеме, но в MVP не используется и не заполняется: список районов не нужен, адрес задаётся геолокацией |
| `delivery_tariffs` | `id`, `zone_id FK`, `fee NUMERIC(12,2)` (**ориентир**, не итоговая цена), `currency` (`EGP`), `is_active`, `valid_from`, `valid_to NULL`, `notes`, `created_by_admin_id`, `updated_by_admin_id`, `created_at` | `CHECK fee >= 0`; частичный уникальный индекс на `(zone_id) WHERE is_active`. Активный ориентир есть только у зоны с `pricing_mode='estimate'` (Nasr City — 100.00 EGP по умолчанию); у зоны `negotiated` ориентира нет. Изменение ориентира = старая запись деактивируется, новая создаётся; история сохраняется; на существующие заказы не влияет |

**Три варианта способа получения в заказе:**

| Вариант в интерфейсе | `orders.fulfillment_type` | `delivery_zone_id` | Стоимость доставки | `delivery_pricing_status` |
|---|---|---|---|---|
| Доставка — Nasr City (примерно 100 EGP) | `delivery` | `nasr_city` | `NULL` до ввода администратором; ориентир из `delivery_tariffs` показывается только как подсказка и в итог не входит | `pending_admin_quote` → `admin_quote` |
| Доставка — за пределами Nasr City (цена договорная) | `delivery` | `outside_nasr_city` | `NULL` до ввода администратором; ориентир не показывается | `pending_admin_quote` → `admin_quote` |
| Самовывоз | `pickup` | `NULL` | `0.00` EGP | `pickup_free` |

Для любого заказа с доставкой обязательна геолокация Telegram (`delivery_lat`, `delivery_lng`); текстовый адрес не запрашивается. Самовывоз не требует геолокации, зоны и ориентира. Администратор вводит `delivery_fee` и обязательную причину (`delivery_fee_reason`) в карточке заказа; только после этого заполняются `delivery_fee`, `total`, `delivery_fee_set_by_admin_id`, `delivery_quoted_at`, а статус становится `admin_quote`. Изменение ориентира Nasr City в админке не меняет уже созданные заказы — в них хранится снимок введённой администратором суммы, `delivery_zone_name` и причина. Подробная логика — в [05-delivery-and-calendar.md](05-delivery-and-calendar.md).

## 6. Календарь по датам, ёмкость и остаток сока на сегодня

| Таблица | Назначение и ключевые поля | Ограничения/индексы |
|---|---|---|
| `preorder_calendar` | `date PK` (локальная дата Каира), `is_enabled`, `order_deadline_at TIMESTAMPTZ NULL`, `note`, `updated_by_admin_id`, `created_at`, `updated_at` | Отсутствие строки = дата закрыта; «полностью занята» вычисляется, не хранится |
| `preorder_time_slots` | `id`, `date FK`, `start_local TIME`, `end_local TIME`, `start_utc TIMESTAMPTZ`, `end_utc TIMESTAMPTZ`, `max_orders INT`, `is_active`, `created_at`, `updated_at` | **Зарезервирована под будущие слоты; в MVP не используется и не заполняется.** Клиент выбирает только дату; расчёты даты и бронирования к этой таблице не обращаются |
| `daily_capacity` | `date PK/FK`, `max_orders INT`, `is_closed`, `version INT`, `updated_by_admin_id`, `updated_at` | `CHECK max_orders >= 0`; строка служит объектом блокировки для сериализации бронирований на дату; открытие даты создаёт строку |
| `daily_product_capacities` | `(date, product_id) PK`, `max_qty INT` (в штуках/литрах), `updated_by_admin_id`, `updated_at` | `CHECK max_qty >= 0`; отсутствие строки — нет отдельного лимита по товару; применяется к предзаказу (`fulfillment_mode='preorder'`) |
| `product_daily_stock` | `(date, product_id) PK`, `available_qty INT` (в литрах), `is_available BOOLEAN`, `version INT`, `updated_by_admin_id`, `updated_at` | `CHECK available_qty >= 0`; только для товаров с `same_day_ready_stock=true` и только для сегодняшней бизнес-даты; `available_qty` — открытое администратором общее количество на сегодня, а не свободный остаток; отсутствие строки или `is_available=false` или `0` = сок на сегодня недоступен; индекс по `(date, is_available)` |

- `product_daily_stock` — механизм «сок на сегодня»: администратор открывает остаток на сегодняшнюю дату и при необходимости меняет общее количество литров. На прошлые и будущие даты остаток не открывается. Занятое количество не хранится счётчиком, а считается по активным заказам с `order_items.fulfillment_mode='ready_stock'` на эту дату и товар. Свободное количество = `available_qty` минус занятое. Строки за прошедшие даты остаются в БД как история и не удаляются.
- Уменьшение `available_qty` ниже уже забронированного не отменяет заказы; новые брони блокируются, администратор видит предупреждение.
- Дневная ёмкость, лимиты по товарам и остаток сока на сегодня считаются по активным заказам/броням, а не хранятся счётчиками. Формула и алгоритм блокировок — в [05](05-delivery-and-calendar.md).
- Время в MVP не выбирается: у заказа есть только `scheduled_date`. Дедлайн `order_deadline_at` — необязательное ограничение на приём заказов на эту дату.

## 7. Заказы, оплата, поддержка

### `orders`

Ключевые поля:

- `id UUID PK`, `public_number VARCHAR UNIQUE`, `customer_id FK`, `conversation_id FK`;
- `language_code` (язык оформления), `channel_type` (`telegram_bot`);
- `status` (см. перечень), `payment_status` (`unpaid`/`paid`/`refunded`);
- `currency` (`EGP`), `subtotal NUMERIC(12,2)`, `delivery_fee NUMERIC(12,2) NULL`, `total NUMERIC(12,2) NULL`;
- `scheduled_date DATE` — выбранная дата (единственная временная характеристика заказа, без времени и слота);
- `fulfillment_type` (`delivery`/`pickup`) — заполняется до отправки заказа;
- `delivery_zone_id NULL FK`, `delivery_zone_name NULL` (снимок), `delivery_lat NUMERIC(9,6) NULL`, `delivery_lng NUMERIC(9,6) NULL`, `delivery_location_accuracy_m NUMERIC(10,2) NULL`, `delivery_pricing_status` (`pending_admin_quote`/`admin_quote`/`pickup_free`), `delivery_fee_set_by_admin_id NULL FK`, `delivery_quoted_at NULL`, `delivery_fee_reason NULL TEXT` (обязательная причина/комментарий администратора к цене);
- контакт клиента (снимок на момент оформления, заполняется до отправки заказа): `contact_phone VARCHAR(32) NULL` — нормализованный телефон для связи (`+<цифры>` или `<цифры>`, 7–15 цифр), `contact_telegram_user_id BIGINT NULL`, `contact_telegram_username VARCHAR(64) NULL` (без `@`), `contact_telegram_first_name VARCHAR(255) NULL`. Телефон передаётся кнопкой «Отправить контакт» (`request_contact`, принимается только свой контакт) или текстом; в AI телефон и username не отправляются. Для старых заказов без снимка карточка администратора берёт Telegram из `customers.telegram_user_id`/`telegram_username`;
- `reservation_expires_at TIMESTAMPTZ NULL`, `submitted_at`, `approved_by_admin_id NULL`, `approved_at`, `customer_responded_at`, `assigned_admin_id NULL`, `claimed_at NULL`;
- `version INT NOT NULL DEFAULT 0`, `created_at`, `updated_at`.

Ограничения и правила:

- `CHECK (contact_phone IS NULL OR length(contact_phone) BETWEEN 7 AND 16)` (имя ограничения `ck_orders_contact_phone_length`); для новых заказов `contact_phone` обязателен до отправки (`PHONE_REQUIRED`), для старых строк допускается `NULL`;
- суммы `>= 0`; если `delivery_fee IS NOT NULL`, то `total = subtotal + delivery_fee`; `currency='EGP'`;
- координаты: `delivery_lat` в диапазоне −90…90, `delivery_lng` в диапазоне −180…180; заполнены оба поля или ни одного;
- для `pickup`: `delivery_zone_id IS NULL`, `delivery_lat IS NULL`, `delivery_lng IS NULL`, `delivery_fee = 0.00`, `total = subtotal`, `delivery_pricing_status='pickup_free'`;
- для `delivery`: `delivery_zone_id IS NOT NULL`, `delivery_lat` и `delivery_lng` заполнены; `delivery_pricing_status IN ('pending_admin_quote','admin_quote')`; при `pending_admin_quote` `delivery_fee` и `total` равны `NULL`, `delivery_fee_set_by_admin_id`, `delivery_quoted_at` и `delivery_fee_reason` — `NULL`; при `admin_quote` `delivery_fee >= 0`, `delivery_fee_reason` не пустой, `delivery_fee_set_by_admin_id` и `delivery_quoted_at` заполнены, `total = subtotal + delivery_fee`;
- перед переходом в `awaiting_customer_acceptance` и во всех последующих статусах для доставки обязателен `admin_quote` с заполненными `delivery_fee` и `total` (для самовывоза — 0.00 и subtotal);
- согласованность статусов проверяется в сервисах и, где возможно, `CHECK`. Индексы: `(customer_id, created_at)`, `(status, created_at)`, `(assigned_admin_id, status)`, `(scheduled_date, status, reservation_expires_at)` для расчёта ёмкости.

Строка `orders` создаётся при выборе даты (до этого корзина хранится в `conversations.context`), поэтому `scheduled_date` у черновика уже заполнен. `fulfillment_type`, зона, координаты и цена остаются `NULL` до их заполнения; при отправке заказ обязан иметь способ получения, телефон для связи (`contact_phone`; для самовывоза телефон запрашивается сразу после выбора способа, для доставки — после геолокации), а для доставки — ещё зону, геолокацию (`delivery_lat`, `delivery_lng`) и `pending_admin_quote`. Для самовывоза зона и координаты не заполняются, `delivery_fee=0.00`, `pickup_free`.

Статусы: `draft`, `pending_admin_approval`, `awaiting_customer_acceptance`, `confirmed`, `in_preparation`, `ready`, `out_for_delivery` (только доставка), `completed`, `rejected`, `declined_by_customer`, `cancelled`, `expired`.

### Остальные таблицы заказов

| Таблица | Поля и смысл |
|---|---|
| `order_items` | `id`, `order_id FK CASCADE`, `product_id FK`, `product_name_snapshot`, `unit_label_snapshot`, `units INT > 0` (продажных единиц), `pack_size_snapshot INT > 0`, `qty_pieces INT` (`= units * pack_size_snapshot`), `fulfillment_mode` (`preorder`/`ready_stock`), `unit_price NUMERIC(12,2)` (за продажную единицу), `line_total NUMERIC(12,2)`, `currency`; `UNIQUE(order_id, product_id, fulfillment_mode)`; `CHECK line_total = units * unit_price`; `CHECK qty_pieces = units * pack_size_snapshot`; для самсы всегда `preorder`; для сока `ready_stock` только при `scheduled_date = сегодня`; цена, название, единица и упаковка — снимок на момент оформления |
| `order_status_history` | `id`, `order_id`, `from_status NULL`, `to_status`, `actor_type` (`customer`/`admin`/`system`), `actor_admin_id NULL`, `actor_customer_id NULL`, `reason NULL`, `created_at`; индекс `(order_id, created_at)` |
| `payment_status_history` | `id`, `order_id`, `from_status NULL`, `to_status`, `amount NUMERIC(12,2) NULL`, `actor_admin_id NOT NULL`, `reason`, `created_at`; индекс `(order_id, created_at)` |
| `order_notes` | `id`, `order_id`, `author_admin_id`, `body TEXT`, `created_at`; только для администраторов, клиенту не показываются |
| `support_tickets` | `id`, `public_number UNIQUE`, `customer_id`, `conversation_id`, `order_id NULL`, `status` (`open`/`assigned`/`waiting_customer`/`closed`), `assigned_admin_id NULL`, `version`, `created_at`, `updated_at`, `closed_at NULL`; частичный уникальный индекс на один открытый тикет диалога |

`conversation_messages.ticket_id` связывает переписку с тикетом. История изменений конфигурации (зоны, ориентиры, календарь, остаток сока на сегодня, товары, упаковки, роли, администраторы) и изменений доставки в заказе (цена, причина, смена зоны/способа) пишется в `admin_audit_log` со снимками `before`/`after`.

## 8. AI-учёт и согласия

| Таблица | Назначение |
|---|---|
| `ai_usage_daily` | `(provider, usage_date) PK`; `requests`, `input_tokens`, `output_tokens`, `failures`; `usage_date` — дата в окне сброса конкретного провайдера (Gemini — полночь Pacific Time; Cloudflare — 00:00 UTC; Groq — по правилам провайдера) |
| `ai_usage_minute` | `(provider, minute_start) PK`, `requests`; короткие окна RPM, старые строки чистятся lazily |
| `ai_interactions` | `id`, `customer_id`, `conversation_id`, `provider`, `model`, `provider_chain_version`, `purpose`, `status`, `latency_ms`, `input_tokens`, `output_tokens`, `error_code`, `consent_id NOT NULL` (FK на `customer_consents`), `created_at`; **без текста запросов и ответов** |
| `ai_runtime_state` | `provider PK`, `open_until`, `last_notified_at`, `reason`, `updated_at`; предохранитель по каждому провайдеру; строка `provider='__all__'` — для дедупликации уведомления «все провайдеры недоступны» |

`business_connections` и любые поля Telegram Business в схеме отсутствуют.

## 9. Индексы и целостность, которые важны для гонок

- Частичная уникальность активного ориентира по `zone_id` (у `estimate`-зоны один активный ориентир; у `negotiated` его нет).
- Частичная уникальность активного района по `normalized_name`.
- Уникальность `outbound_messages.dedup_key`, `telegram_updates.dedup_key`, входящих сообщений.
- Индекс активных броней по `(scheduled_date, status, reservation_expires_at)`.
- Частичная уникальность одного открытого тикета на диалог.
- Уникальность `admin_users.telegram_user_id` и `customers.telegram_user_id`.
- Уникальность `(date, product_id)` для `daily_product_capacities` и `product_daily_stock`.
- `callback_tokens.token` — первичный ключ; критичные токены одноразовые.

Агрегатные лимиты (число заказов на дату, количество товаров, остаток сока на сегодня) нельзя выразить уникальным индексом; они защищаются транзакцией и блокировкой строки даты. Дублирование логики подсчёта в нескольких местах не допускается — только один репозиторий/сервис расчёта ёмкости.

## 10. Хранение и удаление данных

- Тексты переписки — минимально необходимый срок (по умолчанию 30 дней для контекста AI/поддержки; настраивается). Заказ хранит собственные снимки имени, координат геолокации, состава и сумм, поэтому удаление старых сообщений не ломает заказ.
- По запросу клиента персональные данные удаляются/анонимизируются, кроме данных, которые нужно хранить по закону или для бухгалтерии; заказы могут сохраняться в обезличенном виде. Процедура — через обращение к администратору.
- Логи приложения не содержат текстов сообщений, координат/адресов, телефонов и секретов.
- `ai_interactions` не содержит текстов; согласие хранится с версией политики и версией цепочки провайдеров, чтобы при изменении состава провайдеров запросить согласие заново.
- Резервные копии — шифрованные логические дампы (`pg_dump`), срок хранения ограничен, см. [07-free-tier-and-deployment.md](07-free-tier-and-deployment.md). Neon Free не даёт гарантированного PITR, поэтому собственные дампы обязательны.
