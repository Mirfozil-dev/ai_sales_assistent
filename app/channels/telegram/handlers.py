"""Обработчики клиентских команд, inline-кнопок и геолокации Telegram-бота.

Сценарии: язык → главное меню → каталог/корзина → inline-календарь →
безопасное бронирование даты → способ получения → геолокация (доставка) →
резюме → отправка на проверку. Все бизнес-проверки — в ``BookingService``
внутри транзакции webhook; обработчик только читает/пишет контекст диалога
и формирует локализованные ответы. Внешних вызовов внутри транзакции нет.
"""

from __future__ import annotations

import html
import math
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.policy import PROVIDER_LABEL_KEYS, AiHandlerConfig
from app.ai.redaction import contains_sensitive_data
from app.channels.base import EventType, InboundEvent
from app.channels.telegram.admin import ADMIN_ORDER_ACTIONS, AdminHandler
from app.channels.telegram.keyboards import (
    ai_add_options_inline_keyboard,
    calendar_inline_keyboard,
    cart_inline_keyboard,
    catalog_inline_keyboard,
    contact_request_keyboard,
    fulfillment_inline_keyboard,
    language_inline_keyboard,
    location_actions_inline_keyboard,
    location_request_keyboard,
    main_reply_keyboard,
    privacy_inline_keyboard,
    product_inline_keyboard,
    review_inline_keyboard,
)
from app.channels.telegram.order_cards import (
    notify_admins_customer_response,
    notify_admins_new_order,
)
from app.channels.telegram.support_cards import (
    CONTENT_LOCATION,
    CONTENT_OTHER,
    notify_admins_client_message,
    notify_admins_new_ticket,
)
from app.channels.telegram.types import (
    CallbackAnswer,
    ContactContext,
    HandlerOutcome,
    Reply,
)
from app.db.models.customers import LanguageSource
from app.db.repositories.ai import ConsentRepository, KnowledgeRepository
from app.db.repositories.callback_tokens import CallbackTokenRepository
from app.db.repositories.catalog import ProductRepository, ProductView
from app.db.repositories.conversations import (
    ConversationMessageRepository,
    ConversationRepository,
)
from app.db.repositories.customers import CustomerRepository
from app.db.repositories.delivery import DeliveryRepository
from app.db.repositories.orders import OrderRepository
from app.db.repositories.settings import BusinessSettingsRepository
from app.domain.calendar.availability import DateState
from app.domain.calendar.month import month_calendar
from app.domain.common.money import ZERO, quantize_money
from app.domain.common.timeutils import business_date, utc_now
from app.domain.conversations.states import FlowState, HandlingMode
from app.domain.delivery.rules import DEFAULT_NASR_CITY_ESTIMATE, PricingMode
from app.domain.ordering.contact import normalize_phone
from app.domain.ordering.errors import (
    CART_EMPTY,
    DATE_FULL,
    DATE_UNAVAILABLE,
    FULFILLMENT_REQUIRED,
    INVALID_QUANTITY,
    JUICE_UNAVAILABLE_TODAY,
    LOCATION_INVALID,
    LOCATION_REQUIRED,
    MULTIPLE_OF_4,
    ORDER_EXPIRED,
    ORDERS_PAUSED,
    PHONE_INVALID,
    PHONE_REQUIRED,
    PRODUCT_UNAVAILABLE,
    STALE,
    OrderFlowError,
)
from app.domain.ordering.settings import FlowSettings
from app.domain.ordering.statuses import (
    ActorType,
    FulfillmentMode,
    FulfillmentType,
    OrderStatus,
)
from app.i18n.formatters import format_date, format_money
from app.i18n.translator import FALLBACK_LOCALE, SUPPORTED_LOCALES, Translator
from app.services.ai import (
    DECISION_CART_ADD,
    DECISION_CATALOG,
    DECISION_FAQ,
    DECISION_FAQ_NOT_FOUND,
    DECISION_GOODBYE,
    DECISION_GREETING,
    DECISION_NOT_UNDERSTOOD,
    DECISION_OPERATOR,
    DECISION_ORDER,
    DECISION_THANKS,
    DECISION_UNAVAILABLE,
    AiDecision,
    AiPendingRequest,
)
from app.services.booking import BookingService
from app.services.health_admin import HealthConfig
from app.services.support import SupportService

KNOWN_CLIENT_COMMANDS = frozenset(
    {"start", "menu", "order", "language", "help", "cancel", "privacy", "support"}
)
AI_FREE_TEXT_STATES = frozenset({FlowState.IDLE, FlowState.BROWSING, FlowState.CART})
AI_DECLINED_KEY = "ai_declined_version"
CUSTOMER_ORDER_TOKEN_ACTIONS = frozenset({"order.accept", "order.decline"})
AI_PROMPT_KEY = "ai_consent_prompt_version"
MENU_SECTION_CALLBACKS = frozenset(
    {"menu:order", "menu:catalog", "menu:orders", "menu:support", "menu:about"}
)
CATALOG_ALLOWED_STATES = frozenset({FlowState.IDLE, FlowState.BROWSING, FlowState.CART})
# Метки reply-клавиатуры → действие главного меню (до вызова AI).
REPLY_MENU_ITEMS: tuple[tuple[str, str], ...] = (
    ("menu.order", "order"),
    ("menu.catalog", "catalog"),
    ("menu.orders", "orders"),
    ("menu.language", "language"),
    ("menu.support", "support"),
    ("menu.about", "about"),
)

CART_KEY = "cart_items"
DRAFT_KEY = "draft_order_id"
DATE_KEY = "selected_date"
FULFILLMENT_KEY = "fulfillment_type"
ZONE_KEY = "delivery_zone_id"

ERROR_TRANSLATION_KEYS: dict[str, str] = {
    CART_EMPTY: "cart.empty",
    DATE_UNAVAILABLE: "calendar.unavailable",
    DATE_FULL: "calendar.full",
    JUICE_UNAVAILABLE_TODAY: "juice.today_unavailable",
    INVALID_QUANTITY: "error.invalid_quantity",
    MULTIPLE_OF_4: "error.multiple_of_4",
    PRODUCT_UNAVAILABLE: "error.product_unavailable",
    ORDERS_PAUSED: "error.orders_paused",
    ORDER_EXPIRED: "final.expired",
    STALE: "error.stale_button",
    FULFILLMENT_REQUIRED: "error.stale_button",
    LOCATION_REQUIRED: "error.location_required",
    LOCATION_INVALID: "location.invalid",
    PHONE_REQUIRED: "error.phone_required",
    PHONE_INVALID: "contact.invalid",
}

DELIVERY_ZONE_CODES: dict[str, str] = {
    "nasr": "nasr_city",
    "outside": "outside_nasr_city",
}


def parse_command(text: str | None) -> str | None:
    """Выделить имя команды из ``/start@bot payload``; None для обычного текста."""
    if not text:
        return None
    stripped = text.strip()
    if not stripped.startswith("/"):
        return None
    head = stripped.split(maxsplit=1)[0][1:]
    name = head.split("@", 1)[0].lower()
    return name or None


def parse_command_argument(text: str | None) -> str | None:
    """Вернуть аргумент после команды (``/admin health`` → ``health``)."""
    if not text:
        return None
    parts = text.strip().split(maxsplit=1)
    if len(parts) < 2:
        return None
    argument = parts[1].strip().lower()
    return argument or None


class BotHandler:
    def __init__(
        self,
        translator: Translator,
        *,
        clock=utc_now,
        ai_config: AiHandlerConfig | None = None,
        health_config: HealthConfig | None = None,
    ) -> None:
        self._t = translator
        self._clock = clock
        self._ai_config = ai_config
        self._admin = AdminHandler(
            translator, clock=clock, health_config=health_config
        )

    async def handle(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
    ) -> HandlerOutcome:
        if event.event_type is EventType.MESSAGE_EDITED:
            # Редактирование сообщений не запускает сценарии.
            return HandlerOutcome()
        if event.event_type is EventType.CALLBACK:
            return await self._handle_callback(session, event, contact)
        return await self._handle_message(session, event, contact)

    # ---------- Контекст диалога ----------

    def _now(self) -> datetime:
        return self._clock()

    def _booking(self, session: AsyncSession) -> BookingService:
        return BookingService(session, clock=self._clock)

    @staticmethod
    def _copy_context(contact: ContactContext) -> dict[str, Any]:
        context = dict(contact.context or {})
        raw_items = context.get(CART_KEY)
        if isinstance(raw_items, list):
            context[CART_KEY] = [
                dict(item) for item in raw_items if isinstance(item, dict)
            ]
        else:
            context.pop(CART_KEY, None)
        return context

    @staticmethod
    def _clean_context(context: dict[str, Any]) -> dict[str, Any]:
        cleaned: dict[str, Any] = {}
        for key, value in context.items():
            if value is None or value == "" or value == []:
                continue
            cleaned[key] = value
        return cleaned

    @staticmethod
    def _raw_cart(context: dict[str, Any]) -> list[dict[str, Any]]:
        raw = context.get(CART_KEY)
        if not isinstance(raw, list):
            return []
        return [dict(item) for item in raw if isinstance(item, dict)]

    @staticmethod
    def _draft_id(context: dict[str, Any]) -> uuid.UUID | None:
        raw = context.get(DRAFT_KEY)
        if not raw:
            return None
        try:
            return uuid.UUID(str(raw))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _selected_date(context: dict[str, Any]) -> date | None:
        raw = context.get(DATE_KEY)
        if not raw:
            return None
        try:
            return date.fromisoformat(str(raw))
        except ValueError:
            return None

    @staticmethod
    def _clear_draft_fields(context: dict[str, Any]) -> None:
        context.pop(DRAFT_KEY, None)
        context.pop(DATE_KEY, None)
        context.pop(FULFILLMENT_KEY, None)
        context.pop(ZONE_KEY, None)

    async def _save(
        self,
        session: AsyncSession,
        contact: ContactContext,
        *,
        state: FlowState,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        cleaned = self._clean_context(context)
        if state is contact.flow_state and cleaned == (contact.context or {}):
            return cleaned
        await ConversationRepository(session).save_flow(
            contact.conversation_id, flow_state=state, context=cleaned
        )
        return cleaned

    # ---------- Сообщения, команды и геолокация ----------

    async def _handle_message(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
    ) -> HandlerOutcome:
        if event.event_type is EventType.MESSAGE and event.text is not None:
            command = parse_command(event.text)
            if command == "admin" and contact.admin is not None:
                # Админский чат использует язык администратора и не требует
                # выбранного клиентского языка.
                if parse_command_argument(event.text) == "health":
                    return await self._admin.handle_health_command(session, contact)
                return await self._admin.handle_command(
                    session, contact, request_id=f"update:{event.update_id}"
                )
            if contact.admin is not None and self._admin.has_state(contact):
                if command is None:
                    return await self._admin.handle_text(
                        session,
                        event,
                        contact,
                        request_id=f"update:{event.update_id}",
                    )
                # Любая другая команда выходит из админской формы.
                contact = await self._admin.clear_state(session, contact)
        elif contact.admin is not None and self._admin.has_state(contact):
            # Нетекстовое событие (геолокация/контакт) тоже выходит из формы.
            contact = await self._admin.clear_state(session, contact)

        if contact.language_code is None:
            # До явного выбора языка — только экран выбора языка.
            await self._log_incoming(session, event, contact, None)
            return HandlerOutcome(replies=[self._language_chooser()])

        locale = contact.locale

        if contact.handling_mode is HandlingMode.HUMAN:
            return await self._handle_human_message(session, event, contact, locale)

        await self._log_incoming(session, event, contact, locale)

        if event.location is not None:
            if (
                contact.flow_state is FlowState.ENTERING_LOCATION
                and event.event_type is EventType.MESSAGE
            ):
                return await self._handle_location(session, event, contact, locale)
            # Геолокация вне шага адреса не меняет заказ и не заменяет текст.
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "error.open_menu"), self._reply_menu(locale))]
            )

        if event.contact is not None:
            if (
                contact.flow_state is FlowState.ENTERING_PHONE
                and event.event_type is EventType.MESSAGE
            ):
                return await self._handle_phone_input(session, event, contact, locale)
            # Контакт вне шага телефона не меняет заказ.
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "error.open_menu"), self._reply_menu(locale))]
            )

        if event.event_type is EventType.UNSUPPORTED or event.text is None:
            if contact.flow_state is FlowState.ENTERING_LOCATION:
                return self._repeat_location(locale)
            if contact.flow_state is FlowState.ENTERING_PHONE:
                return self._repeat_phone(locale)
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "error.text_only"), self._reply_menu(locale))]
            )

        command = parse_command(event.text)
        if command is not None:
            return await self._handle_command(
                session, command, contact, locale, event=event
            )

        reply_action = self._reply_menu_action(locale, event.text)
        if reply_action is not None:
            return await self._handle_reply_menu_action(
                session, reply_action, contact, locale, event=event
            )

        if contact.flow_state is FlowState.ENTERING_LOCATION:
            # Текст на шаге геолокации не принимается — повторяем подсказку.
            return self._repeat_location(locale)

        if contact.flow_state is FlowState.ENTERING_PHONE:
            # Телефон вводится текстом или кнопкой контакта — без AI и без
            # проверки на PII: это обязательный шаг оформления заказа.
            return await self._handle_phone_input(session, event, contact, locale)

        # Свободный текст в обычном состоянии: AI после согласия (оно
        # оформляется автоматически при выборе языка или первом сообщении).
        if contact.flow_state in AI_FREE_TEXT_STATES:
            return await self._handle_free_text(session, event, contact, locale)
        return HandlerOutcome(
            replies=[Reply(self._t.t(locale, "error.open_menu"), self._reply_menu(locale))]
        )

    async def _handle_command(
        self,
        session: AsyncSession,
        command: str,
        contact: ContactContext,
        locale: str,
        *,
        event: InboundEvent,
    ) -> HandlerOutcome:
        if command == "start":
            await self._reset_flow(
                session,
                contact,
                clear_cart=True,
                state=FlowState.IDLE,
                reason="start_command",
            )
            replies = [
                Reply(self._welcome_text(locale, contact), self._reply_menu(locale))
            ]
            if contact.flow_state in {
                FlowState.ENTERING_LOCATION,
                FlowState.ENTERING_PHONE,
            }:
                replies.append(
                    Reply(self._t.t(locale, "menu.title"), self._reply_menu(locale))
                )
            return HandlerOutcome(replies=replies)
        if command == "menu":
            await self._reset_flow(
                session,
                contact,
                clear_cart=False,
                state=FlowState.IDLE,
                reason="menu_command",
            )
            replies = [
                Reply(self._welcome_text(locale, contact), self._reply_menu(locale))
            ]
            if contact.flow_state in {
                FlowState.ENTERING_LOCATION,
                FlowState.ENTERING_PHONE,
            }:
                replies.append(
                    Reply(self._t.t(locale, "menu.title"), self._reply_menu(locale))
                )
            return HandlerOutcome(replies=replies)
        if command == "order":
            return await self._continue_order(session, contact, locale)
        if command == "cancel":
            return await self._cancel_command(session, contact, locale)
        if command == "language":
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._t.t(locale, "language.choose"),
                        language_inline_keyboard(self._t, locale),
                    )
                ]
            )
        if command == "help":
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "help.text"), self._reply_menu(locale))]
            )
        if command == "privacy":
            return await self._privacy_outcome(session, contact, locale)
        if command == "support":
            return await self._support_outcome(session, event, contact, locale)
        return HandlerOutcome(
            replies=[
                Reply(self._t.t(locale, "error.unknown_command"), self._reply_menu(locale))
            ]
        )

    # ---------- Поддержка: тикет и human takeover ----------

    async def _support_outcome(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        """Кнопка «Нужен человек» / ``/support``: тикет, human и уведомление админов."""
        return await self._open_support_ticket(
            session,
            contact,
            locale,
            request_id=f"update:{event.update_id}",
            bot_id=event.bot_id,
        )

    async def _open_support_ticket(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        *,
        request_id: str,
        bot_id: int,
    ) -> HandlerOutcome:
        """Создать/открыть обращение клиента и уведомить администраторов.

        Используется кнопкой «Помощь», ``/support`` и AI-интентом ``operator``
        («позови оператора»): клиент сразу получает номер обращения, диалог
        переходит в ``human``, черновик заказа отменяется.
        """
        await self._reset_flow(
            session,
            contact,
            clear_cart=False,
            state=FlowState.SUPPORT,
            reason="support_request",
        )
        service = SupportService(session, clock=self._clock)
        opened = await service.open_ticket_for_client(
            customer_id=contact.customer_id,
            conversation_id=contact.conversation_id,
            request_id=request_id,
        )
        number = html.escape(opened.ticket.public_number, quote=False)
        outbox_keys: list[str] = []
        if opened.notify:
            outbox_keys = await notify_admins_new_ticket(
                session,
                self._t,
                ticket=opened.ticket,
                bot_id=bot_id,
                now=self._now(),
            )
        return HandlerOutcome(
            replies=[
                Reply(
                    self._t.t(locale, "support.ticket_opened", number=number),
                    self._reply_menu(locale),
                )
            ],
            outbox_keys=outbox_keys,
        )

    async def _handle_human_message(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        """В human-режиме бот молчит и не зовёт AI: сообщение клиента — админам."""
        service = SupportService(session, clock=self._clock)
        ticket = await service.get_open_ticket_for_conversation(
            contact.conversation_id
        )
        outbox_keys: list[str] = []
        if ticket is None:
            opened = await service.open_ticket_for_client(
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                request_id=f"update:{event.update_id}",
            )
            ticket = opened.ticket
            if opened.notify:
                outbox_keys.extend(
                    await notify_admins_new_ticket(
                        session,
                        self._t,
                        ticket=ticket,
                        bot_id=event.bot_id,
                        now=self._now(),
                    )
                )
        else:
            ticket = await service.record_customer_activity(ticket)
        await self._log_incoming(
            session, event, contact, locale, ticket_id=ticket.id
        )
        content_kind = CONTENT_LOCATION if event.location is not None else CONTENT_OTHER
        outbox_keys.extend(
            await notify_admins_client_message(
                session,
                self._t,
                ticket=ticket,
                text=event.text,
                content_kind=content_kind,
                external_message_id=event.external_message_id,
                bot_id=event.bot_id,
                now=self._now(),
            )
        )
        return HandlerOutcome(outbox_keys=outbox_keys)

    async def _cancel_command(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        context = self._copy_context(contact)
        had_work = bool(self._draft_id(context)) or bool(self._raw_cart(context)) or (
            contact.flow_state
            in {
                FlowState.BROWSING,
                FlowState.CART,
                FlowState.CHOOSING_DATE,
                FlowState.CHOOSING_FULFILLMENT,
                FlowState.ENTERING_LOCATION,
                FlowState.ENTERING_PHONE,
                FlowState.REVIEWING_DRAFT,
            }
        )
        await self._reset_flow(
            session,
            contact,
            clear_cart=True,
            state=FlowState.IDLE,
            reason="customer_cancel_command",
        )
        if contact.flow_state in {
            FlowState.ENTERING_LOCATION,
            FlowState.ENTERING_PHONE,
        }:
            return HandlerOutcome(
                replies=[
                    Reply(self._t.t(locale, "flow.cancelled"), self._reply_menu(locale)),
                    Reply(self._t.t(locale, "menu.title"), self._reply_menu(locale)),
                ]
            )
        if had_work:
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "flow.cancelled"), self._reply_menu(locale))]
            )
        return HandlerOutcome(
            replies=[Reply(self._t.t(locale, "error.open_menu"), self._reply_menu(locale))]
        )

    async def _continue_order(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        """``/order``: продолжить с текущего шага (или открыть каталог)."""
        context = self._copy_context(contact)
        booking = self._booking(session)
        raw = self._raw_cart(context)
        try:
            draft = await booking.get_valid_draft(
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                draft_id=self._draft_id(context),
            )
            if draft is None and self._draft_id(context) is not None:
                self._clear_draft_fields(context)

            if draft is not None:
                if (
                    draft.fulfillment_type is FulfillmentType.DELIVERY
                    and (draft.delivery_lat is None or draft.delivery_lng is None)
                    and contact.flow_state
                    in {FlowState.CHOOSING_FULFILLMENT, FlowState.ENTERING_LOCATION}
                ):
                    await self._save(
                        session,
                        contact,
                        state=FlowState.ENTERING_LOCATION,
                        context=context,
                    )
                    return HandlerOutcome(replies=self._location_prompt(locale))
                if contact.flow_state is FlowState.ENTERING_LOCATION:
                    # Даже если координаты уже были (изменение локации) — снова шаг адреса.
                    await self._save(
                        session,
                        contact,
                        state=FlowState.ENTERING_LOCATION,
                        context=context,
                    )
                    return HandlerOutcome(replies=self._location_prompt(locale))
                if contact.flow_state is FlowState.ENTERING_PHONE:
                    ready_for_review = bool(draft.contact_phone) and (
                        draft.fulfillment_type is FulfillmentType.PICKUP
                        or (
                            draft.fulfillment_type is FulfillmentType.DELIVERY
                            and draft.delivery_lat is not None
                            and draft.delivery_lng is not None
                        )
                    )
                    if ready_for_review:
                        settings = await BusinessSettingsRepository(
                            session
                        ).get_flow_settings()
                        await self._save(
                            session,
                            contact,
                            state=FlowState.REVIEWING_DRAFT,
                            context=context,
                        )
                        return HandlerOutcome(
                            replies=[
                                await self._review_reply(
                                    session, locale, draft, settings
                                )
                            ]
                        )
                    # Шаг телефона уже открыт — повторяем приглашение.
                    await self._save(
                        session,
                        contact,
                        state=FlowState.ENTERING_PHONE,
                        context=context,
                    )
                    return HandlerOutcome(replies=self._phone_prompt(locale))
                if contact.flow_state is FlowState.CHOOSING_DATE:
                    return await self._open_calendar(
                        session, contact, locale, context
                    )
                if draft.fulfillment_type is FulfillmentType.PICKUP or (
                    draft.fulfillment_type is FulfillmentType.DELIVERY
                    and draft.delivery_lat is not None
                    and draft.delivery_lng is not None
                    and contact.flow_state is FlowState.REVIEWING_DRAFT
                ):
                    if not draft.contact_phone:
                        # Без телефона предпросмотр недоступен: сначала контакт.
                        await self._save(
                            session,
                            contact,
                            state=FlowState.ENTERING_PHONE,
                            context=context,
                        )
                        return HandlerOutcome(replies=self._phone_prompt(locale))
                    settings = await BusinessSettingsRepository(
                        session
                    ).get_flow_settings()
                    await self._save(
                        session,
                        contact,
                        state=FlowState.REVIEWING_DRAFT,
                        context=context,
                    )
                    return HandlerOutcome(
                        replies=[await self._review_reply(session, locale, draft, settings)]
                    )
                return await self._fulfillment_outcome(
                    session, contact, locale, context
                )

            if raw:
                return await self._cart_outcome(
                    session, contact, locale, context, state=FlowState.CART
                )
            return await self._catalog_outcome(session, contact, locale, context)
        except OrderFlowError as exc:
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._flow_error_text(locale, exc.code),
                        self._reply_menu(locale),
                    )
                ]
            )

    async def _handle_location(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        context = self._copy_context(contact)
        draft_id = self._draft_id(context)
        booking = self._booking(session)
        if draft_id is None or event.location is None:
            return await self._location_lost(session, contact, locale, context)
        try:
            order = await booking.set_location(
                order_id=draft_id,
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                latitude=event.location.latitude,
                longitude=event.location.longitude,
                accuracy=event.location.horizontal_accuracy,
            )
        except OrderFlowError as exc:
            if exc.code == LOCATION_INVALID:
                return self._repeat_location(locale)
            return await self._location_lost(session, contact, locale, context)

        lat = order.delivery_lat
        lng = order.delivery_lng
        received = self._t.t(
            locale,
            "location.received",
            lat=f"{lat:.6f}" if lat is not None else "",
            lng=f"{lng:.6f}" if lng is not None else "",
        )
        if not order.contact_phone:
            # После координат — обязательный телефон, затем предпросмотр.
            await self._save(
                session,
                contact,
                state=FlowState.ENTERING_PHONE,
                context=context,
            )
            replies = [Reply(received, self._reply_menu(locale))]
            replies.extend(self._phone_prompt(locale))
            return HandlerOutcome(replies=replies)
        await self._save(
            session, contact, state=FlowState.REVIEWING_DRAFT, context=context
        )
        settings = await BusinessSettingsRepository(session).get_flow_settings()
        review = await self._review_reply(session, locale, order, settings)
        return HandlerOutcome(
            replies=[Reply(received, self._reply_menu(locale)), review]
        )

    async def _handle_phone_input(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        """Принять телефон (кнопкой контакта или текстом) и показать заказ."""
        context = self._copy_context(contact)
        draft_id = self._draft_id(context)
        if draft_id is None:
            return await self._location_lost(session, contact, locale, context)

        if event.contact is not None:
            if (
                event.contact.user_id is not None
                and event.external_user_id is not None
                and event.contact.user_id != event.external_user_id
            ):
                # Чужой контакт не принимаем: нужен телефон самого клиента.
                return self._repeat_phone(locale, message_key="contact.foreign")
            raw_phone: str | None = event.contact.phone_number
            first_name = event.contact.first_name or event.first_name
        else:
            raw_phone = event.text
            first_name = event.first_name

        normalized = normalize_phone(raw_phone)
        if normalized is None:
            return self._repeat_phone(locale)

        booking = self._booking(session)
        try:
            order = await booking.set_contact(
                order_id=draft_id,
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                phone=normalized,
                telegram_user_id=event.external_user_id,
                telegram_username=event.username,
                telegram_first_name=first_name,
            )
        except OrderFlowError as exc:
            if exc.code == PHONE_INVALID:
                return self._repeat_phone(locale)
            return await self._location_lost(session, contact, locale, context)

        await self._save(
            session, contact, state=FlowState.REVIEWING_DRAFT, context=context
        )
        settings = await BusinessSettingsRepository(session).get_flow_settings()
        review = await self._review_reply(session, locale, order, settings)
        replies = self._maybe_done(locale, contact)
        replies.append(review)
        return HandlerOutcome(replies=replies)

    def _repeat_phone(
        self, locale: str, *, message_key: str = "contact.invalid"
    ) -> HandlerOutcome:
        return HandlerOutcome(
            replies=[
                Reply(
                    self._t.t(locale, message_key),
                    contact_request_keyboard(self._t.t(locale, "contact.button")),
                )
            ]
        )

    def _phone_prompt(self, locale: str) -> list[Reply]:
        return [
            Reply(
                self._t.t(locale, "contact.ask"),
                contact_request_keyboard(self._t.t(locale, "contact.button")),
            )
        ]

    async def _location_lost(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
    ) -> HandlerOutcome:
        draft_id = self._draft_id(context)
        if draft_id is not None:
            await self._booking(session).expire_order_if_overdue(draft_id)
        self._clear_draft_fields(context)
        target = FlowState.CART if self._raw_cart(context) else FlowState.IDLE
        await self._save(session, contact, state=target, context=context)
        return HandlerOutcome(
            replies=[
                Reply(self._t.t(locale, "final.expired"), self._reply_menu(locale)),
                Reply(self._t.t(locale, "menu.title"), self._reply_menu(locale)),
            ]
        )

    def _repeat_location(self, locale: str) -> HandlerOutcome:
        return HandlerOutcome(
            replies=[
                Reply(
                    self._t.t(locale, "location.invalid"),
                    location_request_keyboard(self._t.t(locale, "location.button")),
                )
            ]
        )

    def _location_prompt(self, locale: str) -> list[Reply]:
        return [
            Reply(
                self._t.t(locale, "location.ask"),
                location_request_keyboard(self._t.t(locale, "location.button")),
            ),
            Reply(
                self._t.t(locale, "location.actions_hint"),
                location_actions_inline_keyboard(self._t, locale),
            ),
        ]

    # ---------- Ошибки и сброс ----------

    def _flow_error_text(self, locale: str, code: str) -> str:
        key = ERROR_TRANSLATION_KEYS.get(code, "error.stale_button")
        return self._t.t(locale, key)

    def _stale(self, locale: str) -> CallbackAnswer:
        return CallbackAnswer(
            text=self._t.t(locale, "error.stale_button"), show_alert=True
        )

    def _alert(self, locale: str, code: str) -> CallbackAnswer:
        return CallbackAnswer(
            text=self._flow_error_text(locale, code), show_alert=True
        )

    async def _handle_lost_draft(
        self,
        session: AsyncSession,
        contact: ContactContext,
        context: dict[str, Any],
    ) -> None:
        draft_id = self._draft_id(context)
        if draft_id is not None:
            await self._booking(session).expire_order_if_overdue(draft_id)
        self._clear_draft_fields(context)
        target = FlowState.CART if self._raw_cart(context) else FlowState.IDLE
        await self._save(session, contact, state=target, context=context)

    async def _callback_error(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
        exc: OrderFlowError,
    ) -> CallbackAnswer:
        if exc.code in {ORDER_EXPIRED, STALE}:
            await self._handle_lost_draft(session, contact, context)
        return self._alert(locale, exc.code)

    async def _draft_or_error(
        self,
        session: AsyncSession,
        contact: ContactContext,
        context: dict[str, Any],
    ) -> Any:
        draft_id = self._draft_id(context)
        if draft_id is None:
            raise OrderFlowError(STALE)
        draft = await self._booking(session).get_valid_draft(
            customer_id=contact.customer_id,
            conversation_id=contact.conversation_id,
            draft_id=draft_id,
        )
        if draft is not None:
            return draft
        order = await OrderRepository(session).get(draft_id)
        if (
            order is None
            or order.customer_id != contact.customer_id
            or order.conversation_id != contact.conversation_id
            or order.status not in {OrderStatus.DRAFT, OrderStatus.EXPIRED}
        ):
            raise OrderFlowError(STALE)
        raise OrderFlowError(ORDER_EXPIRED)

    async def _reset_flow(
        self,
        session: AsyncSession,
        contact: ContactContext,
        *,
        clear_cart: bool,
        state: FlowState,
        reason: str,
    ) -> dict[str, Any]:
        context = self._copy_context(contact)
        draft_id = self._draft_id(context)
        if draft_id is not None:
            await self._booking(session).cancel_draft(
                order_id=draft_id,
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                reason=reason,
            )
        self._clear_draft_fields(context)
        if clear_cart:
            context.pop(CART_KEY, None)
        return await self._save(session, contact, state=state, context=context)

    # ---------- Callback-кнопки ----------

    async def _handle_callback(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
    ) -> HandlerOutcome:
        locale = contact.locale
        token = event.callback_token or ""
        if token.startswith("adm:"):
            if contact.admin is None:
                return HandlerOutcome(callback_answer=self._stale(locale))
            return await self._admin.handle_callback(
                session,
                event,
                contact,
                token,
                request_id=f"update:{event.update_id}",
            )
        # Одноразовый токен из 't:<token>' приходит в event.callback_token без
        # префикса; статические callback-кнопки всегда содержат ':'.
        is_token = self._is_callback_token(token)
        if is_token and contact.admin is not None:
            # Админ работает в своём языке, даже если клиентский язык не выбран.
            # Тот же Telegram-пользователь может быть и клиентом: клиентские
            # токены (принятие/отказ финальных условий) нельзя отдавать в
            # админский обработчик, иначе они сгорают как «устаревшие».
            admin_locale = contact.admin.locale
            if contact.handling_mode is HandlingMode.HUMAN:
                return HandlerOutcome(
                    callback_answer=CallbackAnswer(
                        text=self._t.t(admin_locale, "support.human_mode"),
                        show_alert=True,
                    )
                )
            found = await CallbackTokenRepository(session).find_valid(
                token,
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                now=self._now(),
            )
            action = found.action if found is not None else None
            if action in ADMIN_ORDER_ACTIONS:
                return await self._admin.handle_token(
                    session,
                    event,
                    contact,
                    token,
                    request_id=f"update:{event.update_id}",
                )
            if action not in CUSTOMER_ORDER_TOKEN_ACTIONS:
                return HandlerOutcome(callback_answer=self._stale(admin_locale))
        if contact.admin is not None and self._admin.has_state(contact):
            contact = await self._admin.clear_state(session, contact)
        if contact.handling_mode is HandlingMode.HUMAN:
            return HandlerOutcome(
                callback_answer=CallbackAnswer(
                    text=self._t.t(locale, "support.human_mode"), show_alert=True
                )
            )

        if token.startswith("lang:"):
            return await self._select_language(session, token[len("lang:") :], contact)

        if contact.language_code is None:
            return HandlerOutcome(callback_answer=self._stale(locale))
        if not token:
            return HandlerOutcome(callback_answer=self._stale(locale))
        if is_token:
            return await self._handle_order_token(session, event, contact, token, locale)

        if token.startswith(("ai:consent:", "privacy:ai:")):
            return await self._ai_consent_callback(session, token, contact, locale)
        if token.startswith("ai:add:"):
            return await self._ai_add_callback(session, token, contact, locale)

        if token == "menu:language":
            # Выбор языка не отменяет текущий шаг и черновик: меняется только
            # язык новых сообщений, состояние диалога сохраняется.
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "language.choose"),
                        language_inline_keyboard(self._t, locale),
                    )
                ],
            )

        if token == "menu:support":
            outcome = await self._support_outcome(
                session, event, contact, locale
            )
            outcome.callback_answer = CallbackAnswer()
            return outcome

        if token in MENU_SECTION_CALLBACKS:
            if token in {"menu:order", "menu:catalog"}:
                await self._reset_flow(
                    session,
                    contact,
                    clear_cart=False,
                    state=FlowState.BROWSING,
                    reason="menu_catalog",
                )
                try:
                    reply = await self._catalog_reply(session, locale)
                except OrderFlowError as exc:  # pragma: no cover - каталог не зависит от корзины
                    return HandlerOutcome(callback_answer=self._alert(locale, exc.code))
                replies = self._maybe_done(locale, contact)
                replies.append(reply)
                return HandlerOutcome(
                    callback_answer=CallbackAnswer(), replies=replies
                )
            await self._reset_flow(
                session,
                contact,
                clear_cart=False,
                state=FlowState.IDLE,
                reason="menu_section",
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(
                    text=self._t.t(locale, "error.section_unavailable"),
                    show_alert=True,
                )
            )

        if token == "nav:menu":
            await self._reset_flow(
                session,
                contact,
                clear_cart=False,
                state=FlowState.IDLE,
                reason="nav_menu",
            )
            replies = self._maybe_done(locale, contact)
            replies.append(
                Reply(self._t.t(locale, "menu.title"), self._reply_menu(locale))
            )
            return HandlerOutcome(callback_answer=CallbackAnswer(), replies=replies)

        if token == "flow:cancel":
            return await self._cancel_callback(session, contact, locale)

        if token == "catalog:open" or token.startswith(("cat:", "cart:")):
            return await self._catalog_callback(session, token, contact, locale)
        if token.startswith("cal:"):
            return await self._calendar_callback(session, token, contact, locale)
        if token.startswith("ff:"):
            return await self._fulfillment_callback(session, token, contact, locale)
        if token.startswith("review:"):
            return await self._review_callback(
                session, token, contact, locale, bot_id=event.bot_id
            )

        return HandlerOutcome(callback_answer=self._stale(locale))

    @staticmethod
    def _is_callback_token(token: str) -> bool:
        return bool(token) and ":" not in token and len(token) <= 16

    async def _handle_order_token(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        token: str,
        locale: str,
    ) -> HandlerOutcome:
        """Клиентское принятие/отказ финальных условий по одноразовому токену."""
        now = self._now()
        consumed = await CallbackTokenRepository(session).consume(
            token,
            customer_id=contact.customer_id,
            conversation_id=contact.conversation_id,
            now=now,
        )
        if consumed is None or consumed.action not in {"order.accept", "order.decline"}:
            return HandlerOutcome(callback_answer=self._stale(locale))
        payload = consumed.payload
        order_id = self._parse_order_id(payload.get("order_id"))
        expected_version = payload.get("version")
        if (
            order_id is None
            or isinstance(expected_version, bool)
            or not isinstance(expected_version, int)
        ):
            return HandlerOutcome(callback_answer=self._stale(locale))
        orders = OrderRepository(session)
        await orders.expire_overdue(now, order_id=order_id)
        order = await orders.get_for_update(order_id)
        if (
            order is None
            or order.customer_id != contact.customer_id
            or order.conversation_id != contact.conversation_id
        ):
            return HandlerOutcome(callback_answer=self._stale(locale))
        if order.status is OrderStatus.EXPIRED:
            await self._save(session, contact, state=FlowState.IDLE, context={})
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[Reply(self._t.t(locale, "final.expired"), self._reply_menu(locale))],
            )
        if (
            order.status is not OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE
            or order.version != expected_version
        ):
            return HandlerOutcome(callback_answer=self._stale(locale))
        accepted = consumed.action == "order.accept"
        target = (
            OrderStatus.CONFIRMED if accepted else OrderStatus.DECLINED_BY_CUSTOMER
        )
        order.customer_responded_at = now
        await orders.transition_status(
            order,
            to_status=target,
            actor_type=ActorType.CUSTOMER,
            actor_customer_id=contact.customer_id,
            now=now,
        )
        await self._save(session, contact, state=FlowState.IDLE, context={})
        outbox_keys = await notify_admins_customer_response(
            session,
            self._t,
            order=order,
            accepted=accepted,
            bot_id=event.bot_id,
        )
        text_key = "order.confirmed" if accepted else "order.declined"
        return HandlerOutcome(
            callback_answer=CallbackAnswer(),
            replies=[Reply(self._t.t(locale, text_key), self._reply_menu(locale))],
            outbox_keys=outbox_keys,
        )

    @staticmethod
    def _parse_order_id(raw: Any) -> uuid.UUID | None:
        if not raw:
            return None
        try:
            return uuid.UUID(str(raw))
        except (TypeError, ValueError):
            return None

    async def _cancel_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        await self._reset_flow(
            session,
            contact,
            clear_cart=True,
            state=FlowState.IDLE,
            reason="customer_cancelled_draft",
        )
        if contact.flow_state in {
            FlowState.ENTERING_LOCATION,
            FlowState.ENTERING_PHONE,
        }:
            replies = [
                Reply(self._t.t(locale, "flow.cancelled"), self._reply_menu(locale)),
                Reply(self._t.t(locale, "menu.title"), self._reply_menu(locale)),
            ]
        else:
            replies = [
                Reply(self._t.t(locale, "flow.cancelled"), self._reply_menu(locale))
            ]
        return HandlerOutcome(callback_answer=CallbackAnswer(), replies=replies)

    def _maybe_done(self, locale: str, contact: ContactContext) -> list[Reply]:
        """Вернуть главную reply-клавиатуру после временной клавиатуры шага."""
        if contact.flow_state in {
            FlowState.ENTERING_LOCATION,
            FlowState.ENTERING_PHONE,
        }:
            return [Reply(self._t.t(locale, "common.done"), self._reply_menu(locale))]
        return []

    def _reply_menu(self, locale: str) -> dict[str, Any]:
        return main_reply_keyboard(self._t, locale)

    def _reply_menu_action(self, locale: str, text: str | None) -> str | None:
        """Распознать нажатие reply-кнопки главного меню (по метке локали)."""
        if not text:
            return None
        cleaned = text.strip()
        if not cleaned:
            return None
        folded = cleaned.casefold()
        for key, action in REPLY_MENU_ITEMS:
            label = self._t.t(locale, key)
            if cleaned == label or folded == label.casefold():
                return action
        return None

    async def _handle_reply_menu_action(
        self,
        session: AsyncSession,
        action: str,
        contact: ContactContext,
        locale: str,
        *,
        event: InboundEvent,
    ) -> HandlerOutcome:
        if action == "support":
            return await self._support_outcome(session, event, contact, locale)
        if action == "order":
            return await self._continue_order(session, contact, locale)
        if action == "catalog":
            await self._reset_flow(
                session,
                contact,
                clear_cart=False,
                state=FlowState.BROWSING,
                reason="menu_catalog",
            )
            try:
                reply = await self._catalog_reply(session, locale)
            except OrderFlowError as exc:  # pragma: no cover - каталог не зависит от корзины
                return HandlerOutcome(
                    replies=[
                        Reply(self._flow_error_text(locale, exc.code), self._reply_menu(locale))
                    ]
                )
            replies = self._maybe_done(locale, contact)
            replies.append(reply)
            return HandlerOutcome(replies=replies)
        if action == "language":
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._t.t(locale, "language.choose"),
                        language_inline_keyboard(self._t, locale),
                    )
                ]
            )
        # «Мои заказы» и «О нас» — заглушки, как и в inline-меню.
        await self._reset_flow(
            session,
            contact,
            clear_cart=False,
            state=FlowState.IDLE,
            reason="menu_section",
        )
        replies = self._maybe_done(locale, contact)
        replies.append(
            Reply(self._t.t(locale, "error.section_unavailable"), self._reply_menu(locale))
        )
        return HandlerOutcome(replies=replies)

    # ---------- AI: согласие, свободный текст, /privacy ----------

    def _ai_hint_allowed(self, contact: ContactContext | None = None) -> bool:
        """Показывать ли подсказку про AI: он включён и клиент его не отключал."""
        cfg = self._ai_config
        if cfg is None or not cfg.available:
            return False
        if contact is None:
            return True
        return (contact.context or {}).get(AI_DECLINED_KEY) != cfg.version_token

    def _welcome_text(self, locale: str, contact: ContactContext) -> str:
        """Приветствие; при подключённом AI подсказываем про свободный текст."""
        base = self._t.t(locale, "welcome")
        if self._ai_hint_allowed(contact):
            return f"{base}\n\n{self._t.t(locale, 'welcome.ai_hint')}"
        return base

    def _localized_providers(self, locale: str) -> str:
        cfg = self._ai_config
        if cfg is None or not cfg.providers:
            return ""
        labels: list[str] = []
        for name in cfg.providers:
            key = PROVIDER_LABEL_KEYS.get(name)
            labels.append(self._t.t(locale, key) if key else name)
        return ", ".join(labels)

    async def _handle_free_text(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        cfg = self._ai_config
        if cfg is None:
            # Обработчик собран без AI-настроек (например, в изолированных тестах).
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "error.open_menu"), self._reply_menu(locale))]
            )
        if not cfg.available:
            return HandlerOutcome(
                replies=[
                    Reply(self._t.t(locale, "error.ai_unavailable"), self._reply_menu(locale))
                ]
            )
        context = self._copy_context(contact)
        if context.get(AI_DECLINED_KEY) == cfg.version_token:
            # Клиент отказался от AI или отозвал согласие в /privacy.
            return HandlerOutcome(
                replies=[
                    Reply(self._t.t(locale, "ai.buttons_mode"), self._reply_menu(locale))
                ]
            )
        if contains_sensitive_data(event.text):
            # PII/адрес не отправляем в AI и согласие на такое сообщение не пишем.
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "ai.pii_blocked"), self._reply_menu(locale))]
            )
        consent = await ConsentRepository(session).get_active(
            contact.customer_id,
            policy_version=cfg.policy_version,
            provider_chain_version=cfg.provider_chain_version,
        )
        if consent is None:
            # Согласие оформляется автоматически при выборе языка или при первом
            # свободном тексте (уведомление — в приветствии и в /privacy); ответ AI
            # приходит сразу, без отдельного шага подтверждения.
            consent = await ConsentRepository(session).grant(
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                policy_version=cfg.policy_version,
                provider_chain_version=cfg.provider_chain_version,
                source="first_free_text",
                now=self._now(),
            )
        assert event.text is not None  # noqa: S101 - проверено в _handle_message
        return HandlerOutcome(
            deferred_ai=AiPendingRequest(
                text=event.text.strip(),
                locale=locale,
                consent_id=consent.id,
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                bot_id=event.bot_id,
                update_id=event.update_id,
            )
        )

    async def handle_ai_result(
        self,
        session: AsyncSession,
        contact: ContactContext,
        request: AiPendingRequest,
        decision: AiDecision,
    ) -> HandlerOutcome:
        """Применить результат AI (phase 2 webhook, уже после внешнего вызова)."""
        locale = request.locale
        context = self._copy_context(contact)
        if decision.kind == DECISION_UNAVAILABLE:
            return HandlerOutcome(
                replies=[
                    Reply(self._t.t(locale, "error.ai_unavailable"), self._reply_menu(locale))
                ]
            )
        if decision.kind == DECISION_CATALOG:
            await self._reset_flow(
                session,
                contact,
                clear_cart=False,
                state=FlowState.BROWSING,
                reason="ai_catalog",
            )
            try:
                reply = await self._catalog_reply(session, locale)
            except OrderFlowError as exc:  # pragma: no cover
                return HandlerOutcome(
                    replies=[
                        Reply(self._flow_error_text(locale, exc.code), self._reply_menu(locale))
                    ]
                )
            replies = self._maybe_done(locale, contact)
            replies.append(reply)
            return HandlerOutcome(replies=replies)
        if decision.kind == DECISION_ORDER:
            return await self._continue_order(session, contact, locale)
        if decision.kind == DECISION_CART_ADD:
            return await self._ai_cart_add_reply(
                session, contact, locale, context, decision
            )
        if decision.kind == DECISION_FAQ:
            answer = await KnowledgeRepository(session).get_answer(
                decision.knowledge_entry_id or "", locale
            )
            if answer is not None:
                return HandlerOutcome(
                    replies=[Reply(answer.answer, self._reply_menu(locale))]
                )
            return HandlerOutcome(
                replies=[
                    await self._faq_not_found_reply(
                        session, locale, decision.product_id
                    )
                ]
            )
        if decision.kind == DECISION_FAQ_NOT_FOUND:
            return HandlerOutcome(
                replies=[
                    await self._faq_not_found_reply(
                        session, locale, decision.product_id
                    )
                ]
            )
        # Простые социальные интенты: AI только распознал намерение, ответ —
        # локализованный шаблон backend. Свободный текст AI не генерирует.
        if decision.kind == DECISION_GREETING:
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "ai.greeting"), self._reply_menu(locale))]
            )
        if decision.kind == DECISION_THANKS:
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "ai.thanks"), self._reply_menu(locale))]
            )
        if decision.kind == DECISION_GOODBYE:
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "ai.goodbye"), self._reply_menu(locale))]
            )
        if decision.kind == DECISION_OPERATOR:
            # «Позови оператора»: сразу создаём обращение (как «Помощь»/``/support``),
            # переводим диалог в human и уведомляем администраторов.
            return await self._open_support_ticket(
                session,
                contact,
                locale,
                request_id=f"update:{request.update_id}",
                bot_id=request.bot_id,
            )
        if decision.kind == DECISION_NOT_UNDERSTOOD:
            return HandlerOutcome(
                replies=[
                    Reply(self._t.t(locale, "ai.not_understood"), self._reply_menu(locale))
                ]
            )
        return HandlerOutcome(
            replies=[Reply(self._t.t(locale, "ai.not_understood"), self._reply_menu(locale))]
        )

    async def _faq_not_found_reply(
        self,
        session: AsyncSession,
        locale: str,
        product_id: str | None,
    ) -> Reply:
        """Ответ, когда вопрос распознан как FAQ, но проверенной записи нет.

        AI не генерирует факты: если в базе знаний нет подходящей записи, честно
        говорим об этом. Если AI узнал товар, добавляем его описание из БД —
        это проверенный бизнес-контент, а не ответ модели.
        """
        text = self._t.t(locale, "ai.faq_not_found")
        if product_id:
            try:
                parsed = uuid.UUID(str(product_id))
            except (TypeError, ValueError):
                parsed = None
            if parsed is not None:
                view = await ProductRepository(session).get_by_id(parsed, locale)
                if (
                    view is not None
                    and view.is_active
                    and view.has_all_translations
                    and view.description.strip()
                ):
                    text = f"{view.name} — {view.description.strip()}\n\n{text}"
        return Reply(text, self._reply_menu(locale))

    async def _ai_cart_add_reply(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
        decision: AiDecision,
    ) -> HandlerOutcome:
        try:
            product_id = uuid.UUID(str(decision.product_id))
        except (TypeError, ValueError):
            return HandlerOutcome(
                replies=[
                    Reply(self._t.t(locale, "ai.not_understood"), self._reply_menu(locale))
                ]
            )
        view = await ProductRepository(session).get_by_id(product_id, locale)
        if view is None or not view.is_active or not view.has_all_translations:
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._t.t(locale, "error.product_unavailable"),
                        self._reply_menu(locale),
                    )
                ]
            )
        quantity = decision.quantity if decision.quantity and decision.quantity > 0 else None
        if decision.fulfillment_mode == "pickup":
            # «Хочу 2 самсы с курицей самовывоз»: без уточняющих кнопок сразу
            # собираем заказ на самовывоз и ведём к телефону → предпросмотру.
            if view.pack_size <= 1:
                pickup_units = quantity or 1
            else:
                pickup_units = max(1, math.ceil((quantity or 0) / view.pack_size))
            if pickup_units > 99:
                return HandlerOutcome(
                    replies=[
                        Reply(
                            self._t.t(locale, "error.invalid_quantity"),
                            self._reply_menu(locale),
                        )
                    ]
                )
            return await self._ai_pickup_checkout(
                session,
                contact,
                locale,
                context,
                view,
                pickup_units,
                decision.requested_date,
            )
        units_candidates: list[int]
        if view.pack_size <= 1:
            units_candidates = [quantity or 1]
        elif quantity is None:
            units_candidates = [1]
        else:
            base = max(1, math.ceil(quantity / view.pack_size))
            candidates = {base}
            if quantity < view.pack_size:
                # «2 самсы» — это меньше упаковки: предлагаем 1 и 2 упаковки,
                # backend никогда не создаёт позицию на 2 шт. в обход кратности.
                candidates.add(1)
                if quantity >= 2:
                    candidates.add(2)
            else:
                candidates.add(base + 1)
            units_candidates = sorted(
                units for units in candidates if 1 <= units <= 99
            )[:5]
        units_candidates = [
            units for units in units_candidates if 1 <= units <= 99
        ] or [1]
        options: list[tuple[int, str]] = []
        for units in units_candidates:
            total = quantize_money(view.price * units)
            label = self._t.t(
                locale,
                "ai.add_option",
                name=view.name,
                qty=str(units),
                unit=view.unit_label,
                total=format_money(total, locale),
            )
            options.append((units, label))
        return HandlerOutcome(
            replies=[
                Reply(
                    self._t.t(locale, "ai.add_clarify"),
                    ai_add_options_inline_keyboard(
                        self._t, locale, sku=view.sku, options=options
                    ),
                )
            ]
        )

    async def _ai_pickup_checkout(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
        view: ProductView,
        units: int,
        requested_date: date | None,
    ) -> HandlerOutcome:
        """Самовывоз из свободного текста: корзина → дата → телефон → предпросмотр.

        Цены, доступность даты, ёмкости и остатки проверяет backend через
        ``BookingService``; AI лишь передал товар, количество, «самовывоз» и,
        возможно, дату. При любой ошибке заказ не создаётся, клиент получает
        локализованное пояснение.
        """
        raw = self._raw_cart(context)
        product_key = str(view.id)
        existing_units = 0
        for entry in raw:
            if str(entry.get("product_id")) == product_key:
                try:
                    existing_units += int(entry.get("units", 0))
                except (TypeError, ValueError):
                    continue
        new_units = existing_units + units
        if new_units > 99:
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._t.t(locale, "error.invalid_quantity"),
                        self._reply_menu(locale),
                    )
                ]
            )
        new_raw = [
            entry for entry in raw if str(entry.get("product_id")) != product_key
        ]
        new_raw.append({"product_id": product_key, "units": new_units})

        booking = self._booking(session)
        settings = await BusinessSettingsRepository(session).get_flow_settings()
        now = self._now()
        today = business_date(now, settings.timezone)
        existing_draft_id = self._draft_id(context)
        try:
            items = await booking.resolve_cart(locale, new_raw)
            if requested_date is not None:
                target = requested_date
            else:
                horizon = max(0, settings.preorder_horizon_days)
                candidates = [
                    today + timedelta(days=offset)
                    for offset in range(horizon + 1)
                ]
                states = await booking.date_states(
                    items,
                    candidates,
                    exclude_order_id=existing_draft_id,
                    settings=settings,
                    now=now,
                )
                target = next(
                    (
                        day
                        for day in candidates
                        if states.get(day) is DateState.AVAILABLE
                    ),
                    None,
                )
                if target is None:
                    raise OrderFlowError(
                        ORDERS_PAUSED if settings.orders_paused else DATE_UNAVAILABLE
                    )
            result = await booking.select_date(
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                locale=locale,
                raw_cart_items=new_raw,
                target_date=target,
                existing_draft_id=existing_draft_id,
                reset_fulfillment=True,
            )
            order = await booking.set_fulfillment(
                order_id=result.order.id,
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                pickup=True,
            )
        except OrderFlowError as exc:
            if exc.code in {ORDER_EXPIRED, STALE}:
                await self._handle_lost_draft(session, contact, context)
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._flow_error_text(locale, exc.code),
                        self._reply_menu(locale),
                    )
                ]
            )

        context[CART_KEY] = [
            {"product_id": str(item.product_id), "units": item.units}
            for item in result.items
        ]
        context[DRAFT_KEY] = str(order.id)
        context[DATE_KEY] = order.scheduled_date.isoformat()
        context[FULFILLMENT_KEY] = "pickup"
        context.pop(ZONE_KEY, None)
        if not order.contact_phone:
            await self._save(
                session, contact, state=FlowState.ENTERING_PHONE, context=context
            )
            return HandlerOutcome(replies=self._phone_prompt(locale))
        await self._save(
            session, contact, state=FlowState.REVIEWING_DRAFT, context=context
        )
        review = await self._review_reply(session, locale, order, settings)
        return HandlerOutcome(replies=[review])

    async def _ai_consent_callback(
        self,
        session: AsyncSession,
        token: str,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        cfg = self._ai_config
        context = self._copy_context(contact)
        if token in {"ai:consent:accept", "ai:consent:decline"}:
            if cfg is None:
                # Кнопка согласия без AI-настроек обработчика — устаревшая.
                return HandlerOutcome(callback_answer=self._stale(locale))
            if not cfg.available:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.ai_unavailable")
                )
            if context.get(AI_PROMPT_KEY) != cfg.version_token:
                # Согласие запрашивалось в другой версии политики/цепочки
                # или кнопка нажата без запроса — просим открыть свободный текст заново.
                return HandlerOutcome(callback_answer=self._stale(locale))
            if token == "ai:consent:accept":
                await ConsentRepository(session).grant(
                    customer_id=contact.customer_id,
                    conversation_id=contact.conversation_id,
                    policy_version=cfg.policy_version,
                    provider_chain_version=cfg.provider_chain_version,
                    source="consent_prompt",
                    now=self._now(),
                )
                context.pop(AI_DECLINED_KEY, None)
                context.pop(AI_PROMPT_KEY, None)
                await self._save(
                    session, contact, state=contact.flow_state, context=context
                )
                return HandlerOutcome(
                    callback_answer=CallbackAnswer(),
                    replies=[
                        Reply(
                            self._t.t(locale, "ai.consent.needs_resend"),
                            self._reply_menu(locale),
                        )
                    ],
                )
            context.pop(AI_PROMPT_KEY, None)
            context[AI_DECLINED_KEY] = cfg.version_token
            await self._save(session, contact, state=contact.flow_state, context=context)
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(self._t.t(locale, "ai.consent.declined"), self._reply_menu(locale))
                ],
            )
        if token == "privacy:ai:accept":
            if cfg is None or not cfg.available:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.ai_unavailable")
                )
            await ConsentRepository(session).grant(
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                policy_version=cfg.policy_version,
                provider_chain_version=cfg.provider_chain_version,
                source="privacy",
                now=self._now(),
            )
            context.pop(AI_DECLINED_KEY, None)
            await self._save(session, contact, state=contact.flow_state, context=context)
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "ai.consent.granted"), self._reply_menu(locale)
                    )
                ],
            )
        if token == "privacy:ai:revoke":
            await ConsentRepository(session).revoke_all(
                contact.customer_id, now=self._now()
            )
            if cfg is not None:
                # Явный отзыв: свободный текст не должен молча включать AI снова.
                context[AI_DECLINED_KEY] = cfg.version_token
            await self._save(session, contact, state=contact.flow_state, context=context)
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "ai.consent.revoked"), self._reply_menu(locale)
                    )
                ],
            )
        return HandlerOutcome(callback_answer=self._stale(locale))

    async def _ai_add_callback(
        self,
        session: AsyncSession,
        token: str,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        if contact.flow_state not in CATALOG_ALLOWED_STATES:
            return HandlerOutcome(callback_answer=self._stale(locale))
        parts = token.split(":")
        if len(parts) != 4 or parts[0] != "ai" or parts[1] != "add":
            return HandlerOutcome(callback_answer=self._stale(locale))
        sku = parts[2]
        try:
            units = int(parts[3])
        except ValueError:
            return HandlerOutcome(callback_answer=self._stale(locale))
        if units <= 0 or units > 99:
            return HandlerOutcome(callback_answer=self._alert(locale, INVALID_QUANTITY))
        context = self._copy_context(contact)
        try:
            view = await ProductRepository(session).get_by_sku(sku, locale)
            if view is None or not view.is_active or not view.has_all_translations:
                raise OrderFlowError(PRODUCT_UNAVAILABLE)
            raw = self._raw_cart(context)
            product_key = str(view.id)
            existing_units = 0
            for entry in raw:
                if str(entry.get("product_id")) == product_key:
                    try:
                        existing_units += int(entry.get("units", 0))
                    except (TypeError, ValueError):
                        continue
            new_units = existing_units + units
            if new_units > 99:
                raise OrderFlowError(INVALID_QUANTITY)
            new_raw = [
                entry
                for entry in raw
                if str(entry.get("product_id")) != product_key
            ]
            new_raw.append({"product_id": product_key, "units": new_units})
            error_answer = await self._apply_cart_change(
                session,
                contact,
                locale,
                context,
                new_raw,
                next_state=FlowState.CART,
            )
            if error_answer is not None:
                return HandlerOutcome(callback_answer=error_answer)
            reply = await self._cart_reply(session, locale, new_raw)
            return HandlerOutcome(callback_answer=CallbackAnswer(), replies=[reply])
        except OrderFlowError as exc:
            return HandlerOutcome(
                callback_answer=await self._callback_error(
                    session, contact, locale, context, exc
                )
            )

    async def _privacy_outcome(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        cfg = self._ai_config
        has_consent = False
        if cfg is not None and cfg.available:
            consent = await ConsentRepository(session).get_active(
                contact.customer_id,
                policy_version=cfg.policy_version,
                provider_chain_version=cfg.provider_chain_version,
            )
            has_consent = consent is not None
        providers = (
            self._localized_providers(locale)
            if cfg is not None and cfg.available
            else "—"
        )
        retention_days = cfg.retention_days if cfg is not None else 30
        text = (
            f"{self._t.t(locale, 'privacy.title')}\n\n"
            + self._t.t(
                locale,
                "privacy.text",
                active_providers=providers,
                retention_days=str(retention_days),
            )
        )
        return HandlerOutcome(
            replies=[
                Reply(
                    text,
                    privacy_inline_keyboard(
                        self._t, locale, has_consent=has_consent
                    ),
                )
            ]
        )

    # ---------- Каталог и корзина ----------

    async def _catalog_callback(
        self,
        session: AsyncSession,
        token: str,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        if contact.flow_state not in CATALOG_ALLOWED_STATES:
            return HandlerOutcome(callback_answer=self._stale(locale))
        context = self._copy_context(contact)
        try:
            if token == "catalog:open":
                return await self._catalog_outcome(session, contact, locale, context)
            if token == "cat:noop":
                return HandlerOutcome(callback_answer=CallbackAnswer())
            if token == "cart:view":
                return await self._cart_outcome(
                    session, contact, locale, context, state=FlowState.CART
                )
            if token == "cart:checkout":
                if not self._raw_cart(context):
                    raise OrderFlowError(CART_EMPTY)
                return await self._open_calendar(session, contact, locale, context)

            parts = token.split(":")
            action = parts[0]
            if len(parts) != 3:
                return HandlerOutcome(callback_answer=self._stale(locale))
            verb, sku = parts[1], parts[2]
            if action == "cat" and verb == "open":
                reply = await self._product_reply(session, locale, context, sku)
                if reply is None:
                    raise OrderFlowError(PRODUCT_UNAVAILABLE)
                await self._save(
                    session, contact, state=FlowState.BROWSING, context=context
                )
                return HandlerOutcome(
                    callback_answer=CallbackAnswer(), replies=[reply]
                )
            if action == "cat" and verb in {"inc", "dec", "add"}:
                return await self._mutate_product_cart(
                    session, contact, locale, context, sku, verb, from_cart=False
                )
            if action == "cart" and verb in {"inc", "dec"}:
                return await self._mutate_product_cart(
                    session, contact, locale, context, sku, verb, from_cart=True
                )
            return HandlerOutcome(callback_answer=self._stale(locale))
        except OrderFlowError as exc:
            return HandlerOutcome(
                callback_answer=await self._callback_error(
                    session, contact, locale, context, exc
                )
            )

    async def _mutate_product_cart(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
        sku: str,
        verb: str,
        *,
        from_cart: bool,
    ) -> HandlerOutcome:
        view = await ProductRepository(session).get_by_sku(sku, locale)
        if view is None or not view.is_active or not view.has_all_translations:
            raise OrderFlowError(PRODUCT_UNAVAILABLE)
        raw = self._raw_cart(context)
        product_key = str(view.id)
        existing_units = 0
        for entry in raw:
            if str(entry.get("product_id")) == product_key:
                try:
                    existing_units += int(entry.get("units", 0))
                except (TypeError, ValueError):
                    continue
        if verb == "dec":
            new_units = max(0, existing_units - 1)
        else:
            new_units = existing_units + 1
        if new_units > 99:
            raise OrderFlowError(INVALID_QUANTITY)

        new_raw: list[dict[str, Any]] = []
        for entry in raw:
            if str(entry.get("product_id")) == product_key:
                continue
            new_raw.append(entry)
        if new_units > 0:
            new_raw.append({"product_id": product_key, "units": new_units})

        next_state = (
            FlowState.CART if from_cart or verb == "add" else FlowState.BROWSING
        )
        error_answer = await self._apply_cart_change(
            session,
            contact,
            locale,
            context,
            new_raw,
            next_state=next_state,
        )
        if error_answer is not None:
            return HandlerOutcome(callback_answer=error_answer)

        if from_cart or verb == "add":
            reply = await self._cart_reply(session, locale, new_raw)
        else:
            reply = await self._product_reply(session, locale, context, sku)
            if reply is None:  # pragma: no cover - товар проверен выше
                raise OrderFlowError(PRODUCT_UNAVAILABLE)
        return HandlerOutcome(callback_answer=CallbackAnswer(), replies=[reply])

    async def _apply_cart_change(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
        new_raw: list[dict[str, Any]],
        *,
        next_state: FlowState,
    ) -> CallbackAnswer | None:
        booking = self._booking(session)
        draft_id = self._draft_id(context)
        if draft_id is not None:
            try:
                result = await booking.change_cart(
                    customer_id=contact.customer_id,
                    conversation_id=contact.conversation_id,
                    locale=locale,
                    raw_cart_items=new_raw,
                    existing_draft_id=draft_id,
                )
            except OrderFlowError as exc:
                return await self._callback_error(
                    session, contact, locale, context, exc
                )
            if result is not None:
                context[DRAFT_KEY] = str(result.order.id)
                context[DATE_KEY] = result.order.scheduled_date.isoformat()
            else:
                await booking.expire_order_if_overdue(draft_id)
                self._clear_draft_fields(context)
        if new_raw:
            context[CART_KEY] = [dict(item) for item in new_raw]
        else:
            context.pop(CART_KEY, None)
        await self._save(session, contact, state=next_state, context=context)
        return None

    def _units_for(self, context: dict[str, Any], product_id: uuid.UUID) -> int:
        total = 0
        for entry in self._raw_cart(context):
            if str(entry.get("product_id")) != str(product_id):
                continue
            try:
                total += max(0, int(entry.get("units", 0)))
            except (TypeError, ValueError):
                continue
        return total

    # ---------- Экраны ----------

    async def _catalog_reply(self, session: AsyncSession, locale: str) -> Reply:
        products = await ProductRepository(session).list_active(locale)
        lines = [self._t.t(locale, "catalog.title"), ""]
        buttons: list[tuple[str, str]] = []
        for product in products:
            price = format_money(product.price, locale)
            lines.append(f"{product.name} — {price} / {product.unit_label}")
            buttons.append((product.sku, f"{product.name} — {price}"))
        return Reply(
            "\n".join(lines),
            catalog_inline_keyboard(self._t, locale, buttons),
        )

    async def _product_reply(
        self,
        session: AsyncSession,
        locale: str,
        context: dict[str, Any],
        sku: str,
    ) -> Reply | None:
        view = await ProductRepository(session).get_by_sku(sku, locale)
        if view is None or not view.is_active or not view.has_all_translations:
            return None
        units = self._units_for(context, view.id)
        parts = [
            view.name,
            view.description,
            "",
            f"{format_money(view.price, locale)} / {view.unit_label}",
        ]
        if view.pack_size > 1:
            parts.append(self._t.t(locale, "catalog.pack_hint"))
        parts.extend(
            ["", f"{self._t.t(locale, 'catalog.quantity')}: {units}"]
        )
        return Reply(
            "\n".join(parts),
            product_inline_keyboard(self._t, locale, sku=view.sku, units=units),
        )

    async def _cart_reply(
        self,
        session: AsyncSession,
        locale: str,
        raw_items: list[dict[str, Any]],
    ) -> Reply:
        items = await self._booking(session).resolve_cart(locale, raw_items)
        if not items:
            text = "\n".join(
                [self._t.t(locale, "cart.title"), "", self._t.t(locale, "cart.empty")]
            )
            return Reply(text, cart_inline_keyboard(self._t, locale, []))
        lines = [self._t.t(locale, "cart.title"), ""]
        for item in items:
            lines.append(
                self._t.t(
                    locale,
                    "cart.item",
                    name=item.name,
                    qty=str(item.units),
                    unit=item.unit_label,
                    total=format_money(item.line_total, locale),
                )
            )
        subtotal = quantize_money(
            sum((item.line_total for item in items), start=ZERO)
        )
        lines.extend(
            [
                "",
                f"{self._t.t(locale, 'cart.total')}: {format_money(subtotal, locale)}",
            ]
        )
        return Reply(
            "\n".join(lines),
            cart_inline_keyboard(
                self._t,
                locale,
                [(item.sku, item.name, item.units) for item in items],
            ),
        )

    async def _cart_outcome(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
        *,
        state: FlowState,
    ) -> HandlerOutcome:
        reply = await self._cart_reply(session, locale, self._raw_cart(context))
        await self._save(session, contact, state=state, context=context)
        return HandlerOutcome(callback_answer=CallbackAnswer(), replies=[reply])

    async def _catalog_outcome(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
    ) -> HandlerOutcome:
        reply = await self._catalog_reply(session, locale)
        await self._save(
            session, contact, state=FlowState.BROWSING, context=context
        )
        return HandlerOutcome(callback_answer=CallbackAnswer(), replies=[reply])

    # ---------- Календарь ----------

    async def _calendar_callback(
        self,
        session: AsyncSession,
        token: str,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        context = self._copy_context(contact)
        if token == "cal:noop":
            return HandlerOutcome(callback_answer=CallbackAnswer())
        if contact.flow_state is not FlowState.CHOOSING_DATE:
            return HandlerOutcome(callback_answer=self._stale(locale))
        try:
            if token == "cal:close":
                return await self._cart_outcome(
                    session, contact, locale, context, state=FlowState.CART
                )
            parts = token.split(":")
            if len(parts) == 3 and parts[1] == "nav":
                year_s, month_s = parts[2].split("-", 1)
                year, month = int(year_s), int(month_s)
                if year < 2000 or not (1 <= month <= 12):
                    return HandlerOutcome(callback_answer=self._stale(locale))
                settings = await BusinessSettingsRepository(
                    session
                ).get_flow_settings()
                today = business_date(self._now(), settings.timezone)
                first = date(year, month, 1)
                min_month = date(today.year, today.month, 1)
                max_day = today + timedelta(days=settings.preorder_horizon_days)
                max_month = date(max_day.year, max_day.month, 1)
                if first < min_month or first > max_month:
                    return HandlerOutcome(callback_answer=self._stale(locale))
                return await self._open_calendar(
                    session, contact, locale, context, year=year, month=month
                )
            if len(parts) == 3 and parts[1] in {"pick", "full", "unavail"}:
                try:
                    target = date.fromisoformat(parts[2])
                except ValueError:
                    return HandlerOutcome(callback_answer=self._stale(locale))
                if parts[1] == "pick":
                    return await self._pick_date(
                        session, contact, locale, context, target
                    )
                return await self._calendar_day_alert(
                    session, contact, locale, context, target
                )
            return HandlerOutcome(callback_answer=self._stale(locale))
        except OrderFlowError as exc:
            return HandlerOutcome(
                callback_answer=await self._callback_error(
                    session, contact, locale, context, exc
                )
            )

    async def _open_calendar(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
        *,
        year: int | None = None,
        month: int | None = None,
    ) -> HandlerOutcome:
        booking = self._booking(session)
        now = self._now()
        settings = await BusinessSettingsRepository(session).get_flow_settings()
        today = business_date(now, settings.timezone)
        if year is None or month is None:
            selected = self._selected_date(context)
            anchor = selected if selected is not None and selected >= today else today
            year, month = anchor.year, anchor.month
        items = await booking.resolve_cart(locale, self._raw_cart(context))
        if not items:
            raise OrderFlowError(CART_EMPTY)
        draft = await booking.get_valid_draft(
            customer_id=contact.customer_id,
            conversation_id=contact.conversation_id,
            draft_id=self._draft_id(context),
        )
        if draft is None and self._draft_id(context) is not None:
            self._clear_draft_fields(context)
        exclude_id = draft.id if draft is not None else None
        days: set[date] = {
            day
            for week in month_calendar(year, month)
            for day in week
            if day is not None
        }
        days.add(today)
        days.add(today + timedelta(days=1))
        states = await booking.date_states(
            items,
            days,
            exclude_order_id=exclude_id,
            settings=settings,
            now=now,
        )
        parts = [
            self._t.t(locale, "calendar.title"),
            self._t.t(locale, "calendar.one_date_hint"),
        ]
        if any(item.rule.same_day_ready_stock for item in items):
            available, qty = await booking.today_juice_stock(
                items, exclude_order_id=exclude_id, settings=settings, now=now
            )
            if available:
                parts.append(
                    self._t.t(locale, "juice.today_available", qty=str(qty))
                )
            else:
                parts.append(self._t.t(locale, "juice.today_unavailable"))
        selected = self._selected_date(context)
        if selected is not None and draft is not None:
            parts.append(
                self._t.t(
                    locale,
                    "calendar.selected",
                    date=format_date(selected, locale),
                )
            )
        keyboard = calendar_inline_keyboard(
            self._t,
            locale,
            year=year,
            month=month,
            states=states,
            today=today,
            horizon_days=settings.preorder_horizon_days,
        )
        await self._save(
            session, contact, state=FlowState.CHOOSING_DATE, context=context
        )
        return HandlerOutcome(
            callback_answer=CallbackAnswer(),
            replies=[Reply("\n".join(parts), keyboard)],
        )

    async def _pick_date(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
        target: date,
    ) -> HandlerOutcome:
        raw = self._raw_cart(context)
        if not raw:
            raise OrderFlowError(CART_EMPTY)
        result = await self._booking(session).select_date(
            customer_id=contact.customer_id,
            conversation_id=contact.conversation_id,
            locale=locale,
            raw_cart_items=raw,
            target_date=target,
            existing_draft_id=self._draft_id(context),
            reset_fulfillment=True,
        )
        context[CART_KEY] = [
            {"product_id": str(item.product_id), "units": item.units}
            for item in result.items
        ]
        context[DRAFT_KEY] = str(result.order.id)
        context[DATE_KEY] = result.order.scheduled_date.isoformat()
        context.pop(FULFILLMENT_KEY, None)
        context.pop(ZONE_KEY, None)
        await self._save(
            session, contact, state=FlowState.CHOOSING_FULFILLMENT, context=context
        )
        reply = await self._fulfillment_reply(session, locale, context)
        return HandlerOutcome(callback_answer=CallbackAnswer(), replies=[reply])

    async def _calendar_day_alert(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
        target: date,
    ) -> HandlerOutcome:
        booking = self._booking(session)
        now = self._now()
        settings = await BusinessSettingsRepository(session).get_flow_settings()
        today = business_date(now, settings.timezone)
        items = await booking.resolve_cart(locale, self._raw_cart(context))
        if not items:
            raise OrderFlowError(CART_EMPTY)
        draft = await booking.get_valid_draft(
            customer_id=contact.customer_id,
            conversation_id=contact.conversation_id,
            draft_id=self._draft_id(context),
        )
        exclude_id = draft.id if draft is not None else None
        states = await booking.date_states(
            items,
            [target],
            exclude_order_id=exclude_id,
            settings=settings,
            now=now,
        )
        if settings.orders_paused:
            return HandlerOutcome(
                callback_answer=self._alert(locale, ORDERS_PAUSED)
            )
        state = states.get(target, DateState.UNAVAILABLE)
        if state is DateState.AVAILABLE:
            # Кнопка устарела: дата уже доступна, нужно открыть календарь заново.
            return HandlerOutcome(callback_answer=self._stale(locale))
        if state is DateState.FULL:
            return HandlerOutcome(
                callback_answer=self._alert(locale, DATE_FULL)
            )
        if target == today and any(item.rule.same_day_ready_stock for item in items):
            available, _qty = await booking.today_juice_stock(
                items, exclude_order_id=exclude_id, settings=settings, now=now
            )
            if not available:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, JUICE_UNAVAILABLE_TODAY)
                )
        return HandlerOutcome(callback_answer=self._alert(locale, DATE_UNAVAILABLE))

    async def _nasr_estimate(self, session: AsyncSession) -> Decimal:
        delivery = DeliveryRepository(session)
        zone = await delivery.get_active_zone("nasr_city")
        if zone is not None:
            estimate = await delivery.get_active_estimate(zone.id, now=self._now())
            if estimate is not None:
                return estimate
        return DEFAULT_NASR_CITY_ESTIMATE

    async def _fulfillment_reply(
        self,
        session: AsyncSession,
        locale: str,
        context: dict[str, Any],
    ) -> Reply:
        estimate = await self._nasr_estimate(session)
        parts: list[str] = []
        selected = self._selected_date(context)
        if selected is not None:
            parts.append(
                self._t.t(
                    locale, "calendar.selected", date=format_date(selected, locale)
                )
            )
            parts.append("")
        parts.append(self._t.t(locale, "fulfillment.title"))
        return Reply(
            "\n".join(parts),
            fulfillment_inline_keyboard(
                self._t, locale, nasr_fee=f"{estimate:.2f}"
            ),
        )

    async def _fulfillment_outcome(
        self,
        session: AsyncSession,
        contact: ContactContext,
        locale: str,
        context: dict[str, Any],
    ) -> HandlerOutcome:
        reply = await self._fulfillment_reply(session, locale, context)
        await self._save(
            session,
            contact,
            state=FlowState.CHOOSING_FULFILLMENT,
            context=context,
        )
        return HandlerOutcome(callback_answer=CallbackAnswer(), replies=[reply])

    # ---------- Способ получения и резюме ----------

    async def _fulfillment_callback(
        self,
        session: AsyncSession,
        token: str,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        context = self._copy_context(contact)
        if token == "ff:nasr" or token == "ff:outside":
            if contact.flow_state not in {
                FlowState.CHOOSING_FULFILLMENT,
                FlowState.ENTERING_LOCATION,
            }:
                return HandlerOutcome(callback_answer=self._stale(locale))
            zone_code = DELIVERY_ZONE_CODES[token.split(":", 1)[1]]
            try:
                draft = await self._draft_or_error(session, contact, context)
                zone = await DeliveryRepository(session).get_active_zone(zone_code)
                if zone is None:
                    raise OrderFlowError(FULFILLMENT_REQUIRED)
                order = await self._booking(session).set_fulfillment(
                    order_id=draft.id,
                    customer_id=contact.customer_id,
                    conversation_id=contact.conversation_id,
                    zone_code=zone_code,
                )
            except OrderFlowError as exc:
                return HandlerOutcome(
                    callback_answer=await self._callback_error(
                        session, contact, locale, context, exc
                    )
                )
            context[FULFILLMENT_KEY] = "delivery"
            context[ZONE_KEY] = str(order.delivery_zone_id or zone.id)
            await self._save(
                session,
                contact,
                state=FlowState.ENTERING_LOCATION,
                context=context,
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=self._location_prompt(locale),
            )

        if token == "ff:pickup":
            if contact.flow_state not in {
                FlowState.CHOOSING_FULFILLMENT,
                FlowState.ENTERING_LOCATION,
            }:
                return HandlerOutcome(callback_answer=self._stale(locale))
            try:
                draft = await self._draft_or_error(session, contact, context)
                order = await self._booking(session).set_fulfillment(
                    order_id=draft.id,
                    customer_id=contact.customer_id,
                    conversation_id=contact.conversation_id,
                    pickup=True,
                )
            except OrderFlowError as exc:
                return HandlerOutcome(
                    callback_answer=await self._callback_error(
                        session, contact, locale, context, exc
                    )
                )
            context[FULFILLMENT_KEY] = "pickup"
            context.pop(ZONE_KEY, None)
            replies = self._maybe_done(locale, contact)
            if not order.contact_phone:
                # Самовывоз: без телефона сразу к предпросмотру не переходим.
                await self._save(
                    session,
                    contact,
                    state=FlowState.ENTERING_PHONE,
                    context=context,
                )
                replies.extend(self._phone_prompt(locale))
                return HandlerOutcome(
                    callback_answer=CallbackAnswer(), replies=replies
                )
            settings = await BusinessSettingsRepository(session).get_flow_settings()
            await self._save(
                session,
                contact,
                state=FlowState.REVIEWING_DRAFT,
                context=context,
            )
            replies.append(await self._review_reply(session, locale, order, settings))
            return HandlerOutcome(
                callback_answer=CallbackAnswer(), replies=replies
            )

        if token == "ff:back":
            if contact.flow_state is FlowState.ENTERING_LOCATION:
                reply = await self._fulfillment_reply(session, locale, context)
                await self._save(
                    session,
                    contact,
                    state=FlowState.CHOOSING_FULFILLMENT,
                    context=context,
                )
                replies = self._maybe_done(locale, contact)
                replies.append(reply)
                return HandlerOutcome(
                    callback_answer=CallbackAnswer(), replies=replies
                )
            if contact.flow_state is FlowState.CHOOSING_FULFILLMENT:
                try:
                    return await self._open_calendar(
                        session, contact, locale, context
                    )
                except OrderFlowError as exc:
                    return HandlerOutcome(
                        callback_answer=await self._callback_error(
                            session, contact, locale, context, exc
                        )
                    )
            return HandlerOutcome(callback_answer=self._stale(locale))

        return HandlerOutcome(callback_answer=self._stale(locale))

    async def _review_callback(
        self,
        session: AsyncSession,
        token: str,
        contact: ContactContext,
        locale: str,
        *,
        bot_id: int,
    ) -> HandlerOutcome:
        if token not in {"review:submit", "review:edit", "review:location"}:
            return HandlerOutcome(callback_answer=self._stale(locale))
        if contact.flow_state is not FlowState.REVIEWING_DRAFT:
            return HandlerOutcome(callback_answer=self._stale(locale))
        context = self._copy_context(contact)
        if token == "review:edit":
            try:
                await self._draft_or_error(session, contact, context)
                return await self._cart_outcome(
                    session, contact, locale, context, state=FlowState.CART
                )
            except OrderFlowError as exc:
                return HandlerOutcome(
                    callback_answer=await self._callback_error(
                        session, contact, locale, context, exc
                    )
                )
        if token == "review:location":
            try:
                draft = await self._draft_or_error(session, contact, context)
                if draft.fulfillment_type is not FulfillmentType.DELIVERY:
                    raise OrderFlowError(STALE)
            except OrderFlowError as exc:
                return HandlerOutcome(
                    callback_answer=await self._callback_error(
                        session, contact, locale, context, exc
                    )
                )
            await self._save(
                session,
                contact,
                state=FlowState.ENTERING_LOCATION,
                context=context,
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=self._location_prompt(locale),
            )

        # review:submit
        try:
            draft = await self._draft_or_error(session, contact, context)
            if not draft.contact_phone:
                # Страховка: без телефона заказ не отправляем, просим контакт.
                await self._save(
                    session,
                    contact,
                    state=FlowState.ENTERING_PHONE,
                    context=context,
                )
                return HandlerOutcome(
                    callback_answer=CallbackAnswer(),
                    replies=self._phone_prompt(locale),
                )
            order = await self._booking(session).submit_order(
                order_id=draft.id,
                customer_id=contact.customer_id,
                conversation_id=contact.conversation_id,
                locale=locale,
            )
        except OrderFlowError as exc:
            return HandlerOutcome(
                callback_answer=await self._callback_error(
                    session, contact, locale, context, exc
                )
            )
        context.clear()
        await self._save(
            session,
            contact,
            state=FlowState.AWAITING_ADMIN_APPROVAL,
            context=context,
        )
        outbox_keys = await notify_admins_new_order(
            session,
            self._t,
            order=order,
            bot_id=bot_id,
            now=self._now(),
        )
        return HandlerOutcome(
            callback_answer=CallbackAnswer(),
            replies=[
                Reply(self._t.t(locale, "review.sent"), self._reply_menu(locale))
            ],
            outbox_keys=outbox_keys,
        )

    async def _review_reply(
        self,
        session: AsyncSession,
        locale: str,
        order: Any,
        settings: FlowSettings,
    ) -> Reply:
        items = await OrderRepository(session).get_items(order.id)
        parts = [self._t.t(locale, "review.title"), "", self._t.t(locale, "review.items")]
        for item in items:
            line = (
                f"• {item.product_name_snapshot} — {item.units} × "
                f"{item.unit_label_snapshot} — "
                f"{format_money(item.line_total, locale)}"
            )
            if item.fulfillment_mode is FulfillmentMode.READY_STOCK:
                line += f" ({self._t.t(locale, 'review.today_stock_tag')})"
            parts.append(line)
        parts.extend(
            [
                "",
                f"{self._t.t(locale, 'review.date')}: "
                f"{format_date(order.scheduled_date, locale)}",
            ]
        )
        is_delivery = order.fulfillment_type is FulfillmentType.DELIVERY
        if is_delivery:
            delivery = DeliveryRepository(session)
            zone = (
                await delivery.get_zone(order.delivery_zone_id)
                if order.delivery_zone_id is not None
                else None
            )
            pricing_mode = (
                zone.pricing_mode if zone is not None else PricingMode.NEGOTIATED
            )
            estimate: Decimal | None = None
            if pricing_mode is PricingMode.ESTIMATE and zone is not None:
                estimate = await delivery.get_active_estimate(
                    zone.id, now=self._now()
                )
                if estimate is None:
                    estimate = DEFAULT_NASR_CITY_ESTIMATE
            if estimate is not None:
                fulfillment_label = self._t.t(
                    locale, "fulfillment.nasr_city", fee=f"{estimate:.2f}"
                )
                fee_text = self._t.t(
                    locale, "review.delivery_nasr_estimate", fee=f"{estimate:.2f}"
                )
                fee_text = (
                    fee_text
                    + "\n"
                    + self._t.t(locale, "review.delivery_estimate_note")
                )
            else:
                fulfillment_label = self._t.t(
                    locale, "fulfillment.outside_nasr_city"
                )
                fee_text = self._t.t(locale, "review.delivery_negotiated")
            parts.append(
                f"{self._t.t(locale, 'review.fulfillment')}: {fulfillment_label}"
            )
            if order.delivery_lat is not None and order.delivery_lng is not None:
                parts.append(
                    self._t.t(
                        locale,
                        "review.location_line",
                        lat=f"{order.delivery_lat:.6f}",
                        lng=f"{order.delivery_lng:.6f}",
                    )
                )
            parts.extend(
                [
                    f"{self._t.t(locale, 'review.delivery_fee')}:",
                    fee_text,
                    "",
                    f"{self._t.t(locale, 'review.items')}: "
                    f"{format_money(order.subtotal, locale)}",
                    self._t.t(locale, "review.total_pending"),
                ]
            )
        else:
            parts.append(
                f"{self._t.t(locale, 'review.fulfillment')}: "
                f"{self._t.t(locale, 'fulfillment.pickup')}"
            )
            parts.append(self._t.t(locale, "fulfillment.pickup_hint"))
            if settings.pickup_address:
                parts.append(
                    self._t.t(
                        locale,
                        "fulfillment.pickup_address",
                        address=settings.pickup_address,
                    )
                )
            if settings.pickup_hours:
                parts.append(
                    self._t.t(
                        locale,
                        "fulfillment.pickup_hours",
                        hours=settings.pickup_hours,
                    )
                )
            parts.extend(
                [
                    f"{self._t.t(locale, 'review.delivery_fee')}: "
                    f"{self._t.t(locale, 'review.delivery_free')}",
                    "",
                    f"{self._t.t(locale, 'cart.total')}: "
                    + format_money(
                        order.total if order.total is not None else order.subtotal,
                        locale,
                    ),
                ]
            )
        contact_lines = self._review_contact_lines(locale, order)
        if contact_lines:
            parts.append("")
            parts.extend(contact_lines)
        parts.extend(
            [
                "",
                self._t.t(locale, "review.pay_on_receipt"),
                self._t.t(locale, "review.pending_note"),
            ]
        )
        return Reply(
            "\n".join(parts),
            review_inline_keyboard(self._t, locale, is_delivery=is_delivery),
        )

    def _review_contact_lines(self, locale: str, order: Any) -> list[str]:
        """Телефон для связи и Telegram клиента в предпросмотре заказа."""
        lines: list[str] = []
        if order.contact_phone:
            lines.append(
                self._t.t(
                    locale,
                    "review.phone",
                    phone=html.escape(str(order.contact_phone)),
                )
            )
        username = order.contact_telegram_username
        if username:
            lines.append(
                self._t.t(
                    locale,
                    "review.telegram",
                    telegram=f"@{html.escape(str(username))}",
                )
            )
        elif order.contact_telegram_user_id is not None:
            lines.append(
                self._t.t(
                    locale,
                    "contact.telegram_id",
                    id=str(order.contact_telegram_user_id),
                )
            )
        return lines

    # ---------- Язык ----------

    async def _select_language(
        self,
        session: AsyncSession,
        code: str,
        contact: ContactContext,
    ) -> HandlerOutcome:
        if code not in SUPPORTED_LOCALES:
            return HandlerOutcome(callback_answer=self._stale(contact.locale))

        onboarding = contact.language_code is None
        source = LanguageSource.ONBOARDING if onboarding else LanguageSource.SETTINGS
        await CustomerRepository(session).set_language(
            contact.customer_id, code, source=source
        )
        if onboarding:
            # Первый выбор языка: приветствие и главное меню, сценарий ещё не начат.
            await self._reset_flow(
                session,
                contact,
                clear_cart=True,
                state=FlowState.IDLE,
                reason="language_selected",
            )
            cfg = self._ai_config
            if cfg is not None and cfg.available:
                # Согласие на обработку свободного текста AI оформляется сразу
                # при выборе языка: первый же вопрос получает ответ AI.
                await ConsentRepository(session).grant(
                    customer_id=contact.customer_id,
                    conversation_id=contact.conversation_id,
                    policy_version=cfg.policy_version,
                    provider_chain_version=cfg.provider_chain_version,
                    source="language_selected",
                    now=self._now(),
                )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._welcome_text(code, contact),
                        self._reply_menu(code),
                    )
                ],
            )

        # Смена языка уже выбравшим клиентом не трогает flow_state, контекст и
        # черновик: новые сообщения и кнопки приходят на выбранном языке, а
        # текущий шаг можно продолжить.
        if contact.flow_state is FlowState.ENTERING_LOCATION:
            replies = [
                Reply(
                    self._t.t(code, "language.changed"),
                    location_request_keyboard(self._t.t(code, "location.button")),
                ),
                Reply(
                    self._t.t(code, "location.actions_hint"),
                    location_actions_inline_keyboard(self._t, code),
                ),
            ]
        elif contact.flow_state is FlowState.ENTERING_PHONE:
            replies = [
                Reply(
                    self._t.t(code, "language.changed"),
                    contact_request_keyboard(self._t.t(code, "contact.button")),
                ),
                Reply(
                    self._t.t(code, "contact.ask"),
                    contact_request_keyboard(self._t.t(code, "contact.button")),
                ),
            ]
        else:
            changed_text = self._t.t(code, "language.changed")
            if self._ai_hint_allowed(contact):
                changed_text = f"{changed_text}\n\n{self._t.t(code, 'welcome.ai_hint')}"
            replies = [
                Reply(
                    changed_text,
                    self._reply_menu(code),
                )
            ]
        return HandlerOutcome(
            callback_answer=CallbackAnswer(),
            replies=replies,
        )

    # ---------- Помощники ----------

    async def _go_idle(self, session: AsyncSession, contact: ContactContext) -> None:
        if contact.flow_state is not FlowState.IDLE:
            await ConversationRepository(session).set_language_state(
                contact.conversation_id, flow_state=FlowState.IDLE
            )

    async def _log_incoming(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        language_code: str | None,
        *,
        ticket_id: uuid.UUID | None = None,
    ) -> None:
        """Записать входящее сообщение в журнал; повтор по message_id — no-op."""
        if event.external_message_id is None:
            return
        await ConversationMessageRepository(session).log_incoming(
            conversation_id=contact.conversation_id,
            external_message_id=event.external_message_id,
            text_content=event.text,
            language_code=language_code,
            ticket_id=ticket_id,
        )

    def _language_chooser(self) -> Reply:
        locale = FALLBACK_LOCALE
        return Reply(
            self._t.t(locale, "language.choose"),
            language_inline_keyboard(self._t, locale),
        )
