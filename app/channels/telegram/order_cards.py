"""Карточка заказа для администратора и уведомления по заказу.

Здесь собраны HTML-тексты карточек, клавиатуры с одноразовыми токенами
критичных действий и постановка кросс-чатовых уведомлений в outbox
(администраторам — на языке администратора, клиенту — на языке заказа).
Внешних вызовов Telegram нет: сообщения доставляет ``OutboxDeliverer``
после commit-а транзакции.
"""

from __future__ import annotations

import html
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.channels.base import CALLBACK_TOKEN_PREFIX, ChannelType
from app.channels.telegram.keyboards import (
    ADMIN_MENU_BACK,
    ORDERS_LIST_CALLBACK,
)
from app.db.models.admins import AdminRole, AdminUser
from app.db.models.conversations import Conversation
from app.db.models.ordering import Order
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.callback_tokens import CallbackTokenRepository
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.customers import CustomerRepository
from app.db.repositories.outbox import OutboxRepository
from app.db.repositories.settings import BusinessSettingsRepository
from app.domain.admins.permissions import Permission, permissions_for
from app.domain.conversations.states import HandlingMode
from app.domain.ordering.state_machine import allowed_transitions
from app.domain.ordering.statuses import (
    DeliveryPricingStatus,
    FulfillmentMode,
    FulfillmentType,
    OrderStatus,
    PaymentStatus,
)
from app.i18n.formatters import format_date, format_money
from app.i18n.translator import FALLBACK_LOCALE, SUPPORTED_LOCALES, Translator
from app.services.order_admin import (
    TAKEOVER_STATUSES,
    OrderAssignee,
    OrderCardData,
    load_order_card,
)

ADMIN_TOKEN_TTL_SECONDS = 7 * 24 * 3600
FINAL_TOKEN_FALLBACK_TTL_SECONDS = 2 * 3600

DELIVERY_TARGET_BY_SHORT: dict[str, str] = {
    "nasr": "nasr_city",
    "outside": "outside_nasr_city",
    "pickup": "pickup",
}


def _esc(value: object) -> str:
    return html.escape(str(value), quote=False)


def _admin_locale(admin: AdminUser) -> str:
    return (
        admin.language_code
        if admin.language_code in SUPPORTED_LOCALES
        else FALLBACK_LOCALE
    )


def _order_locale(order: Order) -> str:
    return (
        order.language_code
        if order.language_code in SUPPORTED_LOCALES
        else FALLBACK_LOCALE
    )


def _order_admin_recipients(
    rows: list[tuple[AdminUser, AdminRole]],
) -> list[tuple[AdminUser, str]]:
    recipients: list[tuple[AdminUser, str]] = []
    for user, role in rows:
        if not user.is_active:
            continue
        perms = permissions_for(role.code)
        if (
            Permission.ORDERS_VIEW_ALL in perms
            or Permission.ORDERS_REVIEW in perms
        ):
            recipients.append((user, role.code))
    return recipients


async def _create_token(
    session: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    customer_id: uuid.UUID,
    action: str,
    payload: dict[str, Any],
    ttl_seconds: int,
    now: datetime,
) -> str:
    record = await CallbackTokenRepository(session).create(
        conversation_id=conversation_id,
        customer_id=customer_id,
        action=action,
        payload=payload,
        ttl_seconds=ttl_seconds,
        single_use=True,
        now=now,
    )
    return record.token


# ---------- Текст карточки ----------


def _admin_telegram_link(card: OrderCardData) -> str | None:
    """Ссылка на Telegram клиента по username (если профиль её содержит)."""
    if not card.contact_telegram_username:
        return None
    safe_username = html.escape(card.contact_telegram_username, quote=True)
    link = f'<a href="https://t.me/{safe_username}">@{safe_username}</a>'
    if card.contact_telegram_first_name:
        link = f"{link} ({_esc(card.contact_telegram_first_name)})"
    return link


def build_admin_card_text(
    translator: Translator, locale: str, card: OrderCardData
) -> str:
    order = card.order
    lines: list[str] = [
        translator.t(
            locale, "admin.order.card_title", number=_esc(order.public_number)
        ),
        translator.t(
            locale,
            "admin.order.status",
            status=translator.t(locale, f"order.status.{order.status.value}"),
        ),
        translator.t(
            locale,
            "admin.order.payment",
            status=translator.t(locale, f"payment.{order.payment_status.value}"),
        ),
        "",
        f"{translator.t(locale, 'review.date')}: "
        f"{format_date(order.scheduled_date, locale)}",
    ]
    for item in card.items:
        name = _esc(item.product_name_snapshot)
        unit = _esc(item.unit_label_snapshot)
        line_total = format_money(item.line_total, locale)
        if item.pack_size_snapshot > 1 or item.qty_pieces != item.units:
            line = translator.t(
                locale,
                "admin.order.item_line_pieces",
                name=name,
                units=item.units,
                unit=unit,
                qty=item.qty_pieces,
                total=line_total,
            )
        else:
            line = translator.t(
                locale,
                "admin.order.item_line",
                name=name,
                units=item.units,
                unit=unit,
                total=line_total,
            )
        lines.append(line)
    lines.append(
        translator.t(
            locale,
            "admin.order.subtotal",
            subtotal=format_money(order.subtotal, locale),
        )
    )
    lines.append("")

    if order.fulfillment_type is FulfillmentType.DELIVERY:
        if card.zone_code == "nasr_city":
            fulfillment_label = translator.t(
                locale, "admin.order.fulfillment.nasr_city"
            )
        else:
            fulfillment_label = translator.t(
                locale, "admin.order.fulfillment.outside_nasr_city"
            )
        lines.append(
            f"{translator.t(locale, 'review.fulfillment')}: {fulfillment_label}"
        )
        if card.zone_name:
            lines.append(
                translator.t(locale, "admin.order.zone", zone=_esc(card.zone_name))
            )
        if card.estimate is not None:
            lines.append(
                translator.t(
                    locale,
                    "admin.order.estimate",
                    fee=format_money(card.estimate, locale),
                )
            )
        if order.delivery_lat is not None and order.delivery_lng is not None:
            lat = f"{order.delivery_lat:.6f}"
            lng = f"{order.delivery_lng:.6f}"
            lines.append(translator.t(locale, "admin.order.location"))
            lines.append(
                translator.t(locale, "review.location_line", lat=lat, lng=lng)
            )
            map_url = f"https://maps.google.com/?q={lat},{lng}"
            lines.append(
                f'<a href="{map_url}">'
                f"{_esc(translator.t(locale, 'admin.order.open_map'))}</a>"
            )
        if (
            order.delivery_pricing_status is DeliveryPricingStatus.ADMIN_QUOTE
            and order.delivery_fee is not None
        ):
            lines.append(
                f"{translator.t(locale, 'review.delivery_fee')}: "
                f"{format_money(order.delivery_fee, locale)}"
            )
            if order.delivery_fee_reason:
                lines.append(
                    translator.t(
                        locale,
                        "admin.order.fee_reason",
                        reason=_esc(order.delivery_fee_reason),
                    )
                )
        else:
            lines.append(translator.t(locale, "admin.order.fee_pending"))
    else:
        lines.append(
            f"{translator.t(locale, 'review.fulfillment')}: "
            f"{translator.t(locale, 'admin.order.fulfillment.pickup')}"
        )

    contact_lines: list[str] = []
    if card.contact_phone:
        contact_lines.append(
            translator.t(
                locale, "admin.order.phone", phone=_esc(card.contact_phone)
            )
        )
    telegram_link = _admin_telegram_link(card)
    if telegram_link is not None:
        contact_lines.append(
            translator.t(
                locale, "admin.order.telegram", telegram=telegram_link
            )
        )
    elif card.contact_telegram_user_id is not None:
        contact_lines.append(
            translator.t(
                locale,
                "contact.telegram_id",
                id=str(card.contact_telegram_user_id),
            )
        )
    if contact_lines:
        lines.append("")
        lines.append(translator.t(locale, "admin.order.contact"))
        lines.extend(contact_lines)

    if order.total is not None:
        lines.append(
            translator.t(
                locale, "admin.order.total", total=format_money(order.total, locale)
            )
        )
    if card.assigned_admin_name:
        lines.append(
            translator.t(
                locale, "admin.order.assigned", name=_esc(card.assigned_admin_name)
            )
        )
    if card.notes:
        lines.append("")
        lines.append(translator.t(locale, "admin.order.notes"))
        for note in card.notes:
            lines.append(f"• {_esc(note.body)}")
    return "\n".join(lines)


async def build_admin_card_keyboard(
    session: AsyncSession,
    translator: Translator,
    locale: str,
    *,
    card: OrderCardData,
    actor_admin_id: uuid.UUID,
    role_code: str,
    conversation_id: uuid.UUID,
    customer_id: uuid.UUID,
    now: datetime,
) -> dict[str, Any]:
    """Клавиатура карточки: критичные действия — одноразовые токены ``t:<token>``."""
    order = card.order
    perms = permissions_for(role_code)
    base_payload: dict[str, Any] = {
        "order_id": str(order.id),
        "version": order.version,
    }

    async def token_button(
        label_key: str, action: str, extra: dict[str, Any] | None = None
    ) -> dict[str, str]:
        payload = dict(base_payload)
        if extra:
            payload.update(extra)
        token = await _create_token(
            session,
            conversation_id=conversation_id,
            customer_id=customer_id,
            action=action,
            payload=payload,
            ttl_seconds=ADMIN_TOKEN_TTL_SECONDS,
            now=now,
        )
        return {
            "text": translator.t(locale, label_key),
            "callback_data": f"{CALLBACK_TOKEN_PREFIX}{token}",
        }

    buttons: list[dict[str, str]] = []
    order_id = str(order.id)
    # После отправки финальных условий изменение — только через «Пересмотреть».
    editable = order.status is OrderStatus.PENDING_ADMIN_APPROVAL

    if order.status is OrderStatus.PENDING_ADMIN_APPROVAL and Permission.ORDERS_REVIEW in perms:
        buttons.append(await token_button("admin.order.approve", "order.approve"))
        buttons.append(await token_button("admin.order.reject", "order.reject"))
    if (
        order.status is OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE
        and Permission.ORDERS_REVIEW in perms
    ):
        buttons.append(await token_button("admin.order.revise", "order.revise"))

    if Permission.ORDERS_UPDATE_STATUS in perms:
        for target in admin_advance_targets(order, role_code):
            label_key = _advance_label_key(target, order)
            buttons.append(
                await token_button(
                    label_key, "order.advance", {"target": target.value}
                )
            )

    if Permission.ORDERS_ASSIGN in perms and order.status in TAKEOVER_STATUSES:
        buttons.append(
            {
                "text": translator.t(
                    locale,
                    "admin.order.assign"
                    if order.assigned_admin_id is None
                    else "admin.order.reassign",
                ),
                "callback_data": f"adm:order:assign:{order_id}",
            }
        )
        if order.assigned_admin_id != actor_admin_id:
            buttons.append(
                await token_button("admin.order.takeover", "order.takeover")
            )

    if (
        Permission.ORDERS_OVERRIDE_DELIVERY in perms
        and editable
        and order.fulfillment_type is FulfillmentType.DELIVERY
    ):
        buttons.append(
            {
                "text": translator.t(locale, "admin.delivery.set_fee"),
                "callback_data": f"adm:order:quote:{order_id}",
            }
        )
        buttons.append(
            {
                "text": translator.t(locale, "admin.order.change_delivery"),
                "callback_data": f"adm:order:delivery:{order_id}",
            }
        )

    has_view = (
        Permission.ORDERS_VIEW_ALL in perms
        or Permission.ORDERS_VIEW_ASSIGNED in perms
    )
    if has_view:
        buttons.append(
            {
                "text": translator.t(locale, "admin.order.note"),
                "callback_data": f"adm:order:note:{order_id}",
            }
        )

    if (
        Permission.ORDERS_MARK_PAID in perms
        and order.status
        in {
            OrderStatus.READY,
            OrderStatus.OUT_FOR_DELIVERY,
            OrderStatus.COMPLETED,
        }
        and order.payment_status is PaymentStatus.UNPAID
    ):
        buttons.append(await token_button("admin.order.mark_paid", "order.mark_paid"))

    if (
        Permission.ORDERS_REFUND in perms
        and order.payment_status is PaymentStatus.PAID
    ):
        buttons.append(await token_button("admin.order.refund", "order.refund"))

    cancellable = {
        OrderStatus.PENDING_ADMIN_APPROVAL,
        OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
        OrderStatus.CONFIRMED,
        OrderStatus.IN_PREPARATION,
        OrderStatus.READY,
    }
    if Permission.ORDERS_CANCEL in perms and order.status in cancellable:
        buttons.append(await token_button("admin.order.cancel", "order.cancel"))

    rows = [buttons[index : index + 2] for index in range(0, len(buttons), 2)]
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.order.refresh"),
                "callback_data": f"adm:order:view:{order_id}",
            },
            {
                "text": translator.t(locale, "common.back"),
                "callback_data": ORDERS_LIST_CALLBACK,
            },
        ]
    )
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": ADMIN_MENU_BACK,
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_advance_targets(order: Order, role_code: str) -> list[OrderStatus]:
    advance_targets = {
        OrderStatus.IN_PREPARATION,
        OrderStatus.READY,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.COMPLETED,
    }
    return [
        target
        for target in allowed_transitions(
            order.status,
            actor=role_code,
            fulfillment_type=order.fulfillment_type,
        )
        if target in advance_targets
    ]


def _advance_label_key(target: OrderStatus, order: Order) -> str:
    if target is OrderStatus.IN_PREPARATION:
        return "admin.order.advance.in_preparation"
    if target is OrderStatus.READY:
        return "admin.order.advance.ready"
    if target is OrderStatus.OUT_FOR_DELIVERY:
        return "admin.order.advance.out_for_delivery"
    if order.fulfillment_type is FulfillmentType.PICKUP:
        return "admin.order.advance.completed_pickup"
    return "admin.order.advance.completed_delivery"


async def render_assign_picker(
    session: AsyncSession,
    translator: Translator,
    *,
    card: OrderCardData,
    locale: str,
    options: list[OrderAssignee],
    conversation_id: uuid.UUID,
    customer_id: uuid.UUID,
    now: datetime,
) -> tuple[str, dict[str, Any]]:
    """Экран выбора исполнителя: по одноразовому токену на каждого кандидата."""
    order = card.order
    lines = [
        translator.t(
            locale,
            "admin.order.assign_title",
            number=_esc(order.public_number),
        )
    ]
    if card.assigned_admin_name:
        lines.append(
            translator.t(
                locale,
                "admin.order.assigned",
                name=_esc(card.assigned_admin_name),
            )
        )
    rows: list[list[dict[str, str]]] = []
    for option in options:
        token = await _create_token(
            session,
            conversation_id=conversation_id,
            customer_id=customer_id,
            action="order.assign",
            payload={
                "order_id": str(order.id),
                "version": order.version,
                "assignee_admin_id": str(option.admin_id),
            },
            ttl_seconds=ADMIN_TOKEN_TTL_SECONDS,
            now=now,
        )
        role_label = translator.t(locale, f"admin.role.{option.role_code}")
        rows.append(
            [
                {
                    "text": f"{option.display_name} — {role_label}",
                    "callback_data": f"{CALLBACK_TOKEN_PREFIX}{token}",
                }
            ]
        )
    rows.append(
        [
            {
                "text": translator.t(locale, "common.cancel"),
                "callback_data": f"adm:order:view:{order.id}",
            }
        ]
    )
    return "\n".join(lines), {"inline_keyboard": rows}


async def render_admin_card(
    session: AsyncSession,
    translator: Translator,
    *,
    card: OrderCardData,
    actor_admin_id: uuid.UUID,
    role_code: str,
    locale: str,
    conversation_id: uuid.UUID,
    customer_id: uuid.UUID,
    now: datetime,
    prefix: str | None = None,
) -> tuple[str, dict[str, Any]]:
    text = build_admin_card_text(translator, locale, card)
    if prefix:
        text = f"{prefix}\n\n{text}"
    keyboard = await build_admin_card_keyboard(
        session,
        translator,
        locale,
        card=card,
        actor_admin_id=actor_admin_id,
        role_code=role_code,
        conversation_id=conversation_id,
        customer_id=customer_id,
        now=now,
    )
    return text, keyboard


# ---------- Финальные условия клиента ----------


def build_final_terms_text(
    translator: Translator,
    locale: str,
    card: OrderCardData,
    *,
    pickup_address: str | None = None,
    pickup_hours: str | None = None,
) -> str:
    order = card.order
    lines: list[str] = [
        translator.t(locale, "final.title"),
        translator.t(
            locale, "final.number", number=_esc(order.public_number)
        ),
        "",
        f"{translator.t(locale, 'review.date')}: "
        f"{format_date(order.scheduled_date, locale)}",
    ]
    for item in card.items:
        line = (
            f"• {_esc(item.product_name_snapshot)} — {item.units} × "
            f"{_esc(item.unit_label_snapshot)} — "
            f"{format_money(item.line_total, locale)}"
        )
        if item.fulfillment_mode is FulfillmentMode.READY_STOCK:
            line += f" ({translator.t(locale, 'review.today_stock_tag')})"
        lines.append(line)
    lines.append(
        f"{translator.t(locale, 'review.items')}: "
        f"{format_money(order.subtotal, locale)}"
    )
    if order.fulfillment_type is FulfillmentType.DELIVERY:
        if card.zone_code == "nasr_city":
            label = translator.t(locale, "admin.order.fulfillment.nasr_city")
        else:
            label = translator.t(locale, "admin.order.fulfillment.outside_nasr_city")
        lines.append(f"{translator.t(locale, 'review.fulfillment')}: {label}")
        fee = order.delivery_fee
        lines.append(
            f"{translator.t(locale, 'review.delivery_fee')}: "
            + (
                format_money(fee, locale)
                if fee is not None
                else translator.t(locale, "admin.order.fee_pending")
            )
        )
    else:
        lines.append(
            f"{translator.t(locale, 'review.fulfillment')}: "
            f"{translator.t(locale, 'fulfillment.pickup')}"
        )
        if pickup_address:
            lines.append(
                translator.t(
                    locale, "fulfillment.pickup_address", address=_esc(pickup_address)
                )
            )
        if pickup_hours:
            lines.append(
                translator.t(
                    locale, "fulfillment.pickup_hours", hours=_esc(pickup_hours)
                )
            )
        lines.append(
            f"{translator.t(locale, 'review.delivery_fee')}: "
            f"{translator.t(locale, 'review.delivery_free')}"
        )
    if order.total is not None:
        lines.append(
            f"{translator.t(locale, 'cart.total')}: "
            f"{format_money(order.total, locale)}"
        )
    lines.extend(["", translator.t(locale, "review.pay_on_receipt")])
    return "\n".join(lines)


async def build_final_terms_keyboard(
    session: AsyncSession,
    translator: Translator,
    *,
    order: Order,
    locale: str,
    now: datetime,
) -> dict[str, Any]:
    if order.reservation_expires_at is not None:
        ttl = int(
            (order.reservation_expires_at - now).total_seconds()
        )
    else:
        ttl = FINAL_TOKEN_FALLBACK_TTL_SECONDS
    ttl = max(1, ttl)
    payload = {"order_id": str(order.id), "version": order.version}
    accept = await _create_token(
        session,
        conversation_id=order.conversation_id,
        customer_id=order.customer_id,
        action="order.accept",
        payload=payload,
        ttl_seconds=ttl,
        now=now,
    )
    decline = await _create_token(
        session,
        conversation_id=order.conversation_id,
        customer_id=order.customer_id,
        action="order.decline",
        payload=payload,
        ttl_seconds=ttl,
        now=now,
    )
    return {
        "inline_keyboard": [
            [
                {
                    "text": translator.t(locale, "final.accept"),
                    "callback_data": f"{CALLBACK_TOKEN_PREFIX}{accept}",
                },
                {
                    "text": translator.t(locale, "final.decline"),
                    "callback_data": f"{CALLBACK_TOKEN_PREFIX}{decline}",
                },
            ]
        ]
    }


# ---------- Кросс-чатовые уведомления ----------


async def admin_conversation(
    session: AsyncSession, *, admin: AdminUser, bot_id: int
) -> Conversation:
    """Найти/создать личный диалог администратора с ботом (без lease)."""
    customers = CustomerRepository(session)
    customer = await customers.ensure_customer(
        telegram_user_id=admin.telegram_user_id, first_name=admin.display_name
    )
    channel_type = ChannelType.TELEGRAM_BOT.value
    channel = await customers.upsert_channel(
        customer_id=customer.id,
        channel_type=channel_type,
        bot_id=bot_id,
        external_chat_id=admin.telegram_user_id,
        external_user_id=admin.telegram_user_id,
    )
    return await ConversationRepository(session).get_or_create(
        customer_id=customer.id,
        customer_channel_id=channel.id,
        channel_type=channel_type,
        bot_id=bot_id,
        external_chat_id=admin.telegram_user_id,
    )


async def _client_conversation(
    session: AsyncSession, order: Order
) -> Conversation | None:
    conversation = await ConversationRepository(session).get(order.conversation_id)
    if conversation is None:
        return None
    if conversation.handling_mode is HandlingMode.HUMAN:
        # В human-режиме бот не отправляет клиенту автоматических сообщений.
        return None
    return conversation


async def notify_admins_new_order(
    session: AsyncSession,
    translator: Translator,
    *,
    order: Order,
    bot_id: int,
    now: datetime,
) -> list[str]:
    rows = await AdminUserRepository(session).list_with_roles()
    recipients = _order_admin_recipients(rows)
    if not recipients:
        return []
    card = await load_order_card(session, order, now=now)
    outbox = OutboxRepository(session)
    keys: list[str] = []
    for admin, role_code in recipients:
        conversation = await admin_conversation(session, admin=admin, bot_id=bot_id)
        locale = _admin_locale(admin)
        prefix = translator.t(
            locale, "admin.order.new", number=_esc(order.public_number)
        )
        text, keyboard = await render_admin_card(
            session,
            translator,
            card=card,
            actor_admin_id=admin.id,
            role_code=role_code,
            locale=locale,
            conversation_id=conversation.id,
            customer_id=conversation.customer_id,
            now=now,
            prefix=prefix,
        )
        key = f"order:{order.id}:submitted:v{order.version}:admin:{admin.id}"
        await outbox.enqueue(
            conversation_id=conversation.id,
            dedup_key=key,
            text=text,
            reply_markup=keyboard,
        )
        keys.append(key)
    return keys


async def notify_admin_assigned(
    session: AsyncSession,
    translator: Translator,
    *,
    order: Order,
    assignee: AdminUser,
    role_code: str,
    bot_id: int,
    now: datetime,
) -> list[str]:
    """Уведомить исполнителя о назначении заказа (карточка на его языке)."""
    conversation = await admin_conversation(session, admin=assignee, bot_id=bot_id)
    locale = _admin_locale(assignee)
    card = await load_order_card(session, order, now=now)
    prefix = translator.t(
        locale, "admin.order.assigned_to_you", number=_esc(order.public_number)
    )
    text, keyboard = await render_admin_card(
        session,
        translator,
        card=card,
        actor_admin_id=assignee.id,
        role_code=role_code,
        locale=locale,
        conversation_id=conversation.id,
        customer_id=conversation.customer_id,
        now=now,
        prefix=prefix,
    )
    key = f"order:{order.id}:assigned:v{order.version}:admin:{assignee.id}"
    await OutboxRepository(session).enqueue(
        conversation_id=conversation.id,
        dedup_key=key,
        text=text,
        reply_markup=keyboard,
    )
    return [key]


async def notify_client_final_terms(
    session: AsyncSession,
    translator: Translator,
    *,
    order: Order,
    now: datetime,
) -> list[str]:
    conversation = await _client_conversation(session, order)
    if conversation is None:
        return []
    locale = _order_locale(order)
    card = await load_order_card(session, order, now=now)
    settings = await BusinessSettingsRepository(session).get_flow_settings()
    text = build_final_terms_text(
        translator,
        locale,
        card,
        pickup_address=settings.pickup_address,
        pickup_hours=settings.pickup_hours,
    )
    keyboard = await build_final_terms_keyboard(
        session, translator, order=order, locale=locale, now=now
    )
    key = f"order:{order.id}:final:v{order.version}"
    await OutboxRepository(session).enqueue(
        conversation_id=conversation.id,
        dedup_key=key,
        text=text,
        reply_markup=keyboard,
    )
    return [key]


async def _notify_client_text(
    session: AsyncSession,
    *,
    order: Order,
    key: str,
    text: str,
) -> list[str]:
    conversation = await _client_conversation(session, order)
    if conversation is None:
        return []
    await OutboxRepository(session).enqueue(
        conversation_id=conversation.id,
        dedup_key=key,
        text=text,
    )
    return [key]


async def notify_client_rejected(
    session: AsyncSession,
    translator: Translator,
    *,
    order: Order,
    reason: str,
) -> list[str]:
    locale = _order_locale(order)
    text = translator.t(
        locale,
        "final.rejected",
        number=_esc(order.public_number),
        reason=_esc(reason),
    )
    return await _notify_client_text(
        session,
        order=order,
        key=f"order:{order.id}:rejected:v{order.version}",
        text=text,
    )


async def notify_client_cancelled(
    session: AsyncSession,
    translator: Translator,
    *,
    order: Order,
    reason: str,
) -> list[str]:
    locale = _order_locale(order)
    text = translator.t(
        locale,
        "order.cancelled_by_admin",
        number=_esc(order.public_number),
        reason=_esc(reason),
    )
    return await _notify_client_text(
        session,
        order=order,
        key=f"order:{order.id}:cancelled:v{order.version}",
        text=text,
    )


async def notify_client_terms_updated(
    session: AsyncSession,
    translator: Translator,
    *,
    order: Order,
) -> list[str]:
    locale = _order_locale(order)
    text = translator.t(
        locale, "final.terms_updated", number=_esc(order.public_number)
    )
    return await _notify_client_text(
        session,
        order=order,
        key=f"order:{order.id}:terms_updated:v{order.version}",
        text=text,
    )


async def notify_client_status_changed(
    session: AsyncSession,
    translator: Translator,
    *,
    order: Order,
) -> list[str]:
    locale = _order_locale(order)
    text = translator.t(
        locale,
        "order.status_changed",
        number=_esc(order.public_number),
        status=translator.t(locale, f"order.status.{order.status.value}"),
    )
    return await _notify_client_text(
        session,
        order=order,
        key=(
            f"order:{order.id}:status:{order.status.value}:v{order.version}"
        ),
        text=text,
    )


async def notify_admins_customer_response(
    session: AsyncSession,
    translator: Translator,
    *,
    order: Order,
    accepted: bool,
    bot_id: int,
) -> list[str]:
    rows = await AdminUserRepository(session).list_with_roles()
    recipients = _order_admin_recipients(rows)
    if not recipients:
        return []
    outbox = OutboxRepository(session)
    keys: list[str] = []
    event_key = "admin.order.customer_accepted" if accepted else "admin.order.customer_declined"
    event_code = "accepted" if accepted else "declined"
    for admin, _role_code in recipients:
        conversation = await admin_conversation(session, admin=admin, bot_id=bot_id)
        locale = _admin_locale(admin)
        status_label = translator.t(locale, f"order.status.{order.status.value}")
        text = translator.t(
            locale,
            event_key,
            number=_esc(order.public_number),
            status=status_label,
        )
        key = (
            f"order:{order.id}:customer_response:{event_code}"
            f":v{order.version}:admin:{admin.id}"
        )
        await outbox.enqueue(
            conversation_id=conversation.id,
            dedup_key=key,
            text=text,
            reply_markup={
                "inline_keyboard": [
                    [
                        {
                            "text": translator.t(locale, "admin.order.open"),
                            "callback_data": f"adm:order:view:{order.id}",
                        }
                    ]
                ]
            },
        )
        keys.append(key)
    return keys


__all__ = [
    "ADMIN_TOKEN_TTL_SECONDS",
    "DELIVERY_TARGET_BY_SHORT",
    "FINAL_TOKEN_FALLBACK_TTL_SECONDS",
    "admin_conversation",
    "build_admin_card_keyboard",
    "build_admin_card_text",
    "build_final_terms_keyboard",
    "build_final_terms_text",
    "notify_admin_assigned",
    "notify_admins_customer_response",
    "notify_admins_new_order",
    "notify_client_cancelled",
    "notify_client_final_terms",
    "notify_client_rejected",
    "notify_client_status_changed",
    "notify_client_terms_updated",
    "render_admin_card",
    "render_assign_picker",
]
