"""Карточка тикета для администратора и уведомления поддержки.

Тексты карточки и уведомлений строятся на языке администратора; внешних
вызовов Telegram нет — сообщения ставятся в outbox и доставляются webhook-ом.
Уведомления о новых обращениях и сообщениях клиента получают Owner/Admin
с правом ``support.handle``; Operator — только по назначенным ему тикетам.
"""

from __future__ import annotations

import html
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.channels.telegram.order_cards import admin_conversation
from app.db.models.admins import AdminRole, AdminUser
from app.db.models.ordering import SupportTicket
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.outbox import OutboxRepository
from app.domain.admins.permissions import Permission, permissions_for
from app.i18n.translator import FALLBACK_LOCALE, SUPPORTED_LOCALES, Translator
from app.services.support import PREVIEW_LENGTH, TicketCardData, TicketMessageView

CONTENT_LOCATION = "location"
CONTENT_OTHER = "other"


def _esc(value: object) -> str:
    return html.escape(str(value), quote=False)


def _admin_locale(admin: AdminUser) -> str:
    return (
        admin.language_code
        if admin.language_code in SUPPORTED_LOCALES
        else FALLBACK_LOCALE
    )


def _truncate(text: str, limit: int = PREVIEW_LENGTH) -> str:
    clean = text.strip()
    if len(clean) <= limit:
        return clean
    return f"{clean[:limit]}…"


def _sender_label(
    translator: Translator, locale: str, message: TicketMessageView
) -> str:
    kind = message.sender_type
    if kind == "customer":
        return translator.t(locale, "admin.tickets.sender.customer")
    if kind == "admin":
        return translator.t(
            locale,
            "admin.tickets.sender.admin",
            name=_esc(message.sender_name or "?"),
        )
    if kind == "bot":
        return translator.t(locale, "admin.tickets.sender.bot")
    return translator.t(locale, "admin.tickets.sender.system")


def build_ticket_card_text(
    translator: Translator, locale: str, card: TicketCardData
) -> str:
    ticket = card.ticket
    lines: list[str] = [
        translator.t(
            locale,
            "admin.tickets.card_title",
            number=_esc(ticket.public_number),
        ),
        translator.t(
            locale,
            "admin.tickets.status",
            status=translator.t(
                locale, f"admin.tickets.status.{ticket.status.value}"
            ),
        ),
    ]
    if card.assigned_admin_name is not None:
        lines.append(
            translator.t(
                locale,
                "admin.tickets.assigned",
                name=_esc(card.assigned_admin_name),
            )
        )
    else:
        lines.append(translator.t(locale, "admin.tickets.unassigned"))
    if card.client_language in SUPPORTED_LOCALES:
        lines.append(
            translator.t(
                locale,
                "admin.tickets.client_language",
                language=translator.t(locale, f"language.{card.client_language}"),
            )
        )
    lines.append("")
    lines.append(translator.t(locale, "admin.tickets.messages_title"))
    if not card.messages:
        lines.append(translator.t(locale, "admin.tickets.no_messages"))
    for message in card.messages:
        if message.text and message.text.strip():
            body = _esc(_truncate(message.text))
        else:
            body = translator.t(locale, "support.client_non_text")
        lines.append(f"{_sender_label(translator, locale, message)}: {body}")
    return "\n".join(lines)


def _support_admin_recipients(
    rows: list[tuple[AdminUser, AdminRole]],
    *,
    assigned_admin_id: uuid.UUID | None = None,
) -> list[tuple[AdminUser, str]]:
    recipients: list[tuple[AdminUser, str]] = []
    for user, role in rows:
        if not user.is_active:
            continue
        perms = permissions_for(role.code)
        if Permission.SUPPORT_HANDLE not in perms:
            continue
        if Permission.ORDERS_VIEW_ALL in perms or user.id == assigned_admin_id:
            recipients.append((user, role.code))
    return recipients


def _ticket_keyboard(translator: Translator, locale: str, ticket: SupportTicket) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {
                    "text": translator.t(locale, "admin.tickets.open"),
                    "callback_data": f"adm:ticket:view:{ticket.id}",
                }
            ]
        ]
    }


async def notify_admins_new_ticket(
    session: AsyncSession,
    translator: Translator,
    *,
    ticket: SupportTicket,
    bot_id: int,
    now: datetime,
) -> list[str]:
    """Уведомить Owner/Admin с правом поддержки о новом/открытом обращении."""
    rows = await AdminUserRepository(session).list_with_roles()
    recipients = _support_admin_recipients(rows, assigned_admin_id=None)
    if not recipients:
        return []
    outbox = OutboxRepository(session)
    keys: list[str] = []
    for admin, _role_code in recipients:
        conversation = await admin_conversation(session, admin=admin, bot_id=bot_id)
        locale = _admin_locale(admin)
        text = translator.t(
            locale,
            "admin.tickets.new_ticket",
            number=_esc(ticket.public_number),
        )
        key = (
            f"support:ticket:{ticket.id}:opened:v{ticket.version}:admin:{admin.id}"
        )
        await outbox.enqueue(
            conversation_id=conversation.id,
            dedup_key=key,
            text=text,
            reply_markup=_ticket_keyboard(translator, locale, ticket),
        )
        keys.append(key)
    return keys


async def notify_admins_client_message(
    session: AsyncSession,
    translator: Translator,
    *,
    ticket: SupportTicket,
    text: str | None,
    content_kind: str,
    external_message_id: int | None,
    bot_id: int,
    now: datetime,
) -> list[str]:
    """Переслать администраторам сообщение клиента из human-диалога."""
    rows = await AdminUserRepository(session).list_with_roles()
    recipients = _support_admin_recipients(
        rows, assigned_admin_id=ticket.assigned_admin_id
    )
    if not recipients:
        return []
    outbox = OutboxRepository(session)
    keys: list[str] = []
    anchor = (
        f"m{external_message_id}"
        if external_message_id is not None
        else f"v{ticket.version}"
    )
    for admin, _role_code in recipients:
        conversation = await admin_conversation(session, admin=admin, bot_id=bot_id)
        locale = _admin_locale(admin)
        if text is not None and text.strip():
            preview = _esc(_truncate(text))
        elif content_kind == CONTENT_LOCATION:
            preview = translator.t(locale, "support.client_location")
        else:
            preview = translator.t(locale, "support.client_non_text")
        body = translator.t(
            locale,
            "admin.tickets.message_from_client",
            number=_esc(ticket.public_number),
            text=preview,
        )
        key = f"support:ticket:{ticket.id}:msg:{anchor}:admin:{admin.id}"
        await outbox.enqueue(
            conversation_id=conversation.id,
            dedup_key=key,
            text=body,
            reply_markup=_ticket_keyboard(translator, locale, ticket),
        )
        keys.append(key)
    return keys


__all__ = [
    "CONTENT_LOCATION",
    "CONTENT_OTHER",
    "build_ticket_card_text",
    "notify_admins_client_message",
    "notify_admins_new_ticket",
]
