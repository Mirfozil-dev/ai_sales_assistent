"""Сервис поддержки: тикеты, human takeover, сессии ответа и relay-ответы.

Права и активность администратора перепроверяются по БД на каждое действие.
Изменения выполняются под ``SELECT … FOR UPDATE`` (сначала диалог, затем
тикет — единый порядок блокировок) в транзакции webhook; внешних вызовов
Telegram здесь нет, исходящие сообщения ставятся в outbox. Все действия
администраторов пишутся в ``admin_audit_log``.
"""

from __future__ import annotations

import html
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.admins import AdminReplySession, AdminUser
from app.db.models.common import utc_now
from app.db.models.conversations import (
    Conversation,
    ConversationMessage,
    Direction,
    SenderType,
)
from app.db.models.ordering import SupportTicket, SupportTicketStatus
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.conversations import (
    ConversationMessageRepository,
    ConversationRepository,
)
from app.db.repositories.customers import CustomerRepository
from app.db.repositories.outbox import OutboxRepository
from app.db.repositories.support import (
    AdminReplySessionRepository,
    SupportTicketRepository,
)
from app.domain.admins.permissions import Permission, permissions_for
from app.domain.common.timeutils import business_timezone
from app.domain.conversations.states import FlowState, HandlingMode
from app.i18n.translator import SUPPORTED_LOCALES

TICKET_NOT_FOUND = "ticket_not_found"
TICKET_FORBIDDEN = "ticket_forbidden"
TICKET_CLOSED = "ticket_closed"
TICKET_TAKEN = "ticket_taken"
TICKET_REPLY_INVALID = "ticket_reply_invalid"
TICKET_REPLY_SESSION_REQUIRED = "ticket_reply_session_required"
TICKET_REPLY_SESSION_EXPIRED = "ticket_reply_session_expired"
TICKET_REPLY_CONFLICT = "ticket_reply_conflict"

REPLY_SESSION_TTL_SECONDS = 15 * 60
MAX_REPLY_LENGTH = 4096
CARD_MESSAGES_LIMIT = 6
PREVIEW_LENGTH = 400

Clock = Callable[[], datetime]


class SupportError(ValueError):
    """Ошибка действия с обращением; код переводит канальный слой."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True, slots=True)
class SupportActor:
    user: AdminUser
    role_code: str
    permissions: frozenset[Permission]

    @property
    def is_supervisor(self) -> bool:
        """Owner/Admin видят и ведут все обращения; Operator — только назначенные."""
        return Permission.ORDERS_VIEW_ALL in self.permissions


@dataclass(frozen=True, slots=True)
class TicketMessageView:
    sender_type: str
    sender_name: str | None
    text: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class TicketCardData:
    ticket: SupportTicket
    conversation: Conversation
    assigned_admin_name: str | None
    client_language: str | None
    messages: list[TicketMessageView]


@dataclass(frozen=True, slots=True)
class TicketSummary:
    ticket: SupportTicket
    assigned_admin_name: str | None


@dataclass(frozen=True, slots=True)
class OpenedTicket:
    ticket: SupportTicket
    notify: bool


@dataclass(frozen=True, slots=True)
class ReplyConflict:
    ticket_number: str
    ticket_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class SentReply:
    ticket: SupportTicket
    message: ConversationMessage
    outbox_key: str


def generate_ticket_number(
    now: datetime, *, timezone: str = "Africa/Cairo"
) -> str:
    local = now.astimezone(business_timezone(timezone))
    return f"T{local.strftime('%y%m%d')}-{uuid.uuid4().hex[:8].upper()}"


def ticket_snapshot(
    ticket: SupportTicket, conversation: Conversation | None = None
) -> dict[str, object]:
    data: dict[str, object] = {
        "public_number": ticket.public_number,
        "status": ticket.status.value,
        "version": ticket.version,
        "assigned_admin_id": (
            str(ticket.assigned_admin_id)
            if ticket.assigned_admin_id is not None
            else None
        ),
    }
    if conversation is not None:
        data["handling_mode"] = conversation.handling_mode.value
        data["handling_by_admin_id"] = (
            str(conversation.handling_by_admin_id)
            if conversation.handling_by_admin_id is not None
            else None
        )
    return data


class SupportService:
    def __init__(self, session: AsyncSession, *, clock: Clock = utc_now) -> None:
        self.session = session
        self._clock = clock
        self._tickets = SupportTicketRepository(session)
        self._sessions = AdminReplySessionRepository(session)

    def _now(self) -> datetime:
        return self._clock()

    # ---------- Права и блокировки ----------

    async def _require_actor(self, actor_admin_id: uuid.UUID) -> SupportActor:
        row = await AdminUserRepository(self.session).get_with_role(actor_admin_id)
        if row is None or not row[0].is_active:
            raise SupportError(TICKET_FORBIDDEN)
        perms = permissions_for(row[1].code)
        if Permission.SUPPORT_HANDLE not in perms:
            raise SupportError(TICKET_FORBIDDEN)
        return SupportActor(user=row[0], role_code=row[1].code, permissions=perms)

    @staticmethod
    def _require_access(actor: SupportActor, ticket: SupportTicket) -> None:
        if actor.is_supervisor:
            return
        if ticket.assigned_admin_id == actor.user.id:
            return
        raise SupportError(TICKET_FORBIDDEN)

    @staticmethod
    def _require_open(ticket: SupportTicket) -> None:
        if ticket.status is SupportTicketStatus.CLOSED:
            raise SupportError(TICKET_CLOSED)

    @staticmethod
    def _require_assignee(actor: SupportActor, ticket: SupportTicket) -> None:
        """Первый назначенный ведёт тикет; остальные видят актуальный статус."""
        if (
            ticket.assigned_admin_id is not None
            and ticket.assigned_admin_id != actor.user.id
        ):
            raise SupportError(TICKET_TAKEN)

    async def _lock_ticket(
        self, ticket_id: uuid.UUID
    ) -> tuple[SupportTicket, Conversation]:
        """Заблокировать диалог, затем тикет (единый порядок блокировок)."""
        ticket = await self._tickets.get(ticket_id)
        if ticket is None:
            raise SupportError(TICKET_NOT_FOUND)
        conversation = await self._tickets.lock_conversation(ticket.conversation_id)
        if conversation is None:  # pragma: no cover - FK гарантирует связь
            raise SupportError(TICKET_NOT_FOUND)
        locked = await self._tickets.get(ticket_id, for_update=True)
        if locked is None:  # pragma: no cover - строки не удаляются
            raise SupportError(TICKET_NOT_FOUND)
        return locked, conversation

    async def _audit(
        self,
        *,
        actor_id: uuid.UUID | None,
        action: str,
        ticket: SupportTicket,
        before: dict[str, object] | None,
        after: dict[str, object],
        request_id: str | None,
        now: datetime,
    ) -> None:
        await AdminUserRepository(self.session).add_audit(
            admin_user_id=actor_id,
            action=action,
            entity_type="support_ticket",
            entity_id=str(ticket.id),
            before=before,
            after=after,
            request_id=request_id,
            now=now,
        )

    # ---------- Клиентская сторона ----------

    async def open_ticket_for_client(
        self,
        *,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        order_id: uuid.UUID | None = None,
        request_id: str | None = None,
    ) -> OpenedTicket:
        """Создать/открыть обращение и перевести диалог в ``human``."""
        moment = self._now()
        conversation = await self._tickets.lock_conversation(conversation_id)
        if conversation is None:  # pragma: no cover - диалог создан webhook-ом
            raise SupportError(TICKET_NOT_FOUND)
        ticket = await self._tickets.get_open_for_conversation(
            conversation_id, for_update=True
        )
        if ticket is None:
            ticket = SupportTicket(
                id=uuid.uuid4(),
                public_number=generate_ticket_number(moment),
                customer_id=customer_id,
                conversation_id=conversation_id,
                order_id=order_id,
                status=SupportTicketStatus.OPEN,
                assigned_admin_id=None,
                version=0,
                created_at=moment,
                updated_at=moment,
            )
            self.session.add(ticket)
            conversation.handling_mode = HandlingMode.HUMAN
            conversation.handling_by_admin_id = None
            conversation.updated_at = moment
            await self.session.flush()
            await self._audit(
                actor_id=None,
                action="support.ticket.create",
                ticket=ticket,
                before=None,
                after=ticket_snapshot(ticket, conversation),
                request_id=request_id,
                now=moment,
            )
            return OpenedTicket(ticket=ticket, notify=True)

        if conversation.handling_mode is HandlingMode.HUMAN:
            # Клиент уже в диалоге с оператором: тот же тикет, без нового шума.
            return OpenedTicket(ticket=ticket, notify=False)

        before = ticket_snapshot(ticket, conversation)
        conversation.handling_mode = HandlingMode.HUMAN
        conversation.handling_by_admin_id = ticket.assigned_admin_id
        conversation.updated_at = moment
        ticket.status = (
            SupportTicketStatus.ASSIGNED
            if ticket.assigned_admin_id is not None
            else SupportTicketStatus.OPEN
        )
        ticket.version += 1
        ticket.updated_at = moment
        await self.session.flush()
        await self._audit(
            actor_id=None,
            action="support.ticket.reopen",
            ticket=ticket,
            before=before,
            after=ticket_snapshot(ticket, conversation),
            request_id=request_id,
            now=moment,
        )
        return OpenedTicket(ticket=ticket, notify=True)

    async def get_open_ticket_for_conversation(
        self, conversation_id: uuid.UUID
    ) -> SupportTicket | None:
        return await self._tickets.get_open_for_conversation(conversation_id)

    async def record_customer_activity(
        self, ticket: SupportTicket
    ) -> SupportTicket:
        """Входящее сообщение клиента в human: вернуть тикет в работу."""
        moment = self._now()
        if ticket.status is SupportTicketStatus.CLOSED:
            return ticket
        if ticket.status is SupportTicketStatus.WAITING_CUSTOMER:
            ticket.status = (
                SupportTicketStatus.ASSIGNED
                if ticket.assigned_admin_id is not None
                else SupportTicketStatus.OPEN
            )
        ticket.version += 1
        ticket.updated_at = moment
        await self.session.flush()
        return ticket

    # ---------- Административная сторона: чтение ----------

    async def list_tickets(
        self, *, actor_admin_id: uuid.UUID, limit: int = 15
    ) -> list[TicketSummary]:
        actor = await self._require_actor(actor_admin_id)
        assigned_filter = None if actor.is_supervisor else actor.user.id
        tickets = await self._tickets.list_active(
            assigned_admin_id=assigned_filter, limit=limit
        )
        admins = AdminUserRepository(self.session)
        summaries: list[TicketSummary] = []
        for ticket in tickets:
            name: str | None = None
            if ticket.assigned_admin_id is not None:
                assigned = await admins.get_by_id(ticket.assigned_admin_id)
                name = assigned.display_name if assigned is not None else None
            summaries.append(TicketSummary(ticket=ticket, assigned_admin_name=name))
        return summaries

    async def get_card(
        self, *, actor_admin_id: uuid.UUID, ticket_id: uuid.UUID
    ) -> TicketCardData:
        actor = await self._require_actor(actor_admin_id)
        ticket = await self._tickets.get(ticket_id)
        if ticket is None:
            raise SupportError(TICKET_NOT_FOUND)
        self._require_access(actor, ticket)
        conversation = await ConversationRepository(self.session).get(
            ticket.conversation_id
        )
        if conversation is None:  # pragma: no cover - FK гарантирует связь
            raise SupportError(TICKET_NOT_FOUND)
        admins = AdminUserRepository(self.session)
        assigned_name: str | None = None
        if ticket.assigned_admin_id is not None:
            assigned = await admins.get_by_id(ticket.assigned_admin_id)
            assigned_name = assigned.display_name if assigned is not None else None
        client_language = await CustomerRepository(self.session).get_language_code(
            ticket.customer_id
        )
        rows = await ConversationMessageRepository(self.session).list_for_ticket(
            ticket.id, limit=CARD_MESSAGES_LIMIT
        )
        admin_names: dict[uuid.UUID, str] = {}
        for row in rows:
            if row.sender_admin_id is not None and row.sender_admin_id not in admin_names:
                sender = await admins.get_by_id(row.sender_admin_id)
                admin_names[row.sender_admin_id] = (
                    sender.display_name if sender is not None else "?"
                )
        messages = [
            TicketMessageView(
                sender_type=row.sender_type.value,
                sender_name=(
                    admin_names.get(row.sender_admin_id)
                    if row.sender_admin_id is not None
                    else None
                ),
                text=row.text_content,
                created_at=row.created_at,
            )
            for row in rows
        ]
        return TicketCardData(
            ticket=ticket,
            conversation=conversation,
            assigned_admin_name=assigned_name,
            client_language=client_language,
            messages=messages,
        )

    # ---------- Административная сторона: действия ----------

    async def take_dialog(
        self,
        *,
        actor_admin_id: uuid.UUID,
        ticket_id: uuid.UUID,
        request_id: str | None = None,
    ) -> SupportTicket:
        actor = await self._require_actor(actor_admin_id)
        ticket, conversation = await self._lock_ticket(ticket_id)
        if not actor.is_supervisor and ticket.assigned_admin_id != actor.user.id:
            raise SupportError(TICKET_FORBIDDEN)
        self._require_open(ticket)
        if (
            ticket.assigned_admin_id is not None
            and ticket.assigned_admin_id != actor.user.id
        ):
            raise SupportError(TICKET_TAKEN)
        if (
            ticket.assigned_admin_id == actor.user.id
            and conversation.handling_mode is HandlingMode.HUMAN
            and conversation.handling_by_admin_id == actor.user.id
        ):
            return ticket
        moment = self._now()
        before = ticket_snapshot(ticket, conversation)
        ticket.assigned_admin_id = actor.user.id
        ticket.status = SupportTicketStatus.ASSIGNED
        ticket.version += 1
        ticket.updated_at = moment
        ticket.closed_at = None
        conversation.handling_mode = HandlingMode.HUMAN
        conversation.handling_by_admin_id = actor.user.id
        conversation.updated_at = moment
        await self.session.flush()
        await self._audit(
            actor_id=actor.user.id,
            action="support.ticket.assign",
            ticket=ticket,
            before=before,
            after=ticket_snapshot(ticket, conversation),
            request_id=request_id,
            now=moment,
        )
        return ticket

    async def return_to_bot(
        self,
        *,
        actor_admin_id: uuid.UUID,
        ticket_id: uuid.UUID,
        request_id: str | None = None,
    ) -> SupportTicket:
        actor = await self._require_actor(actor_admin_id)
        ticket, conversation = await self._lock_ticket(ticket_id)
        self._require_access(actor, ticket)
        self._require_open(ticket)
        moment = self._now()
        before = ticket_snapshot(ticket, conversation)
        conversation.handling_mode = HandlingMode.BOT
        conversation.handling_by_admin_id = None
        conversation.flow_state = FlowState.IDLE
        conversation.updated_at = moment
        ticket.status = SupportTicketStatus.WAITING_CUSTOMER
        ticket.version += 1
        ticket.updated_at = moment
        await self._tickets.delete_reply_sessions_for_ticket(ticket.id)
        await self.session.flush()
        await self._audit(
            actor_id=actor.user.id,
            action="support.ticket.return_to_bot",
            ticket=ticket,
            before=before,
            after=ticket_snapshot(ticket, conversation),
            request_id=request_id,
            now=moment,
        )
        return ticket

    async def close_ticket(
        self,
        *,
        actor_admin_id: uuid.UUID,
        ticket_id: uuid.UUID,
        request_id: str | None = None,
    ) -> SupportTicket:
        actor = await self._require_actor(actor_admin_id)
        ticket, conversation = await self._lock_ticket(ticket_id)
        self._require_access(actor, ticket)
        self._require_open(ticket)
        moment = self._now()
        before = ticket_snapshot(ticket, conversation)
        conversation.handling_mode = HandlingMode.BOT
        conversation.handling_by_admin_id = None
        conversation.flow_state = FlowState.IDLE
        conversation.updated_at = moment
        ticket.status = SupportTicketStatus.CLOSED
        ticket.closed_at = moment
        ticket.version += 1
        ticket.updated_at = moment
        await self._tickets.delete_reply_sessions_for_ticket(ticket.id)
        await self.session.flush()
        await self._audit(
            actor_id=actor.user.id,
            action="support.ticket.close",
            ticket=ticket,
            before=before,
            after=ticket_snapshot(ticket, conversation),
            request_id=request_id,
            now=moment,
        )
        return ticket

    # ---------- Сессии ответа и relay ----------

    async def get_pending_conflict(
        self,
        *,
        actor_admin_id: uuid.UUID,
        ticket_id: uuid.UUID,
    ) -> ReplyConflict | None:
        """Активная сессия ответа на другой тикет (нужно подтверждение замены)."""
        actor = await self._require_actor(actor_admin_id)
        ticket = await self._tickets.get(ticket_id)
        if ticket is None:
            raise SupportError(TICKET_NOT_FOUND)
        self._require_access(actor, ticket)
        self._require_open(ticket)
        existing = await self._sessions.get(actor.user.id)
        if (
            existing is None
            or existing.ticket_id == ticket.id
            or existing.expires_at <= self._now()
        ):
            return None
        other = await self._tickets.get(existing.ticket_id)
        if other is None:  # pragma: no cover - FK гарантирует связь
            return ReplyConflict(ticket_number="?", ticket_id=existing.ticket_id)
        return ReplyConflict(
            ticket_number=other.public_number, ticket_id=other.id
        )

    async def start_reply_session(
        self,
        *,
        actor_admin_id: uuid.UUID,
        ticket_id: uuid.UUID,
        force: bool = False,
    ) -> AdminReplySession:
        actor = await self._require_actor(actor_admin_id)
        ticket, _conversation = await self._lock_ticket(ticket_id)
        self._require_access(actor, ticket)
        self._require_assignee(actor, ticket)
        self._require_open(ticket)
        moment = self._now()
        existing = await self._sessions.get(actor.user.id, for_update=True)
        if (
            existing is not None
            and existing.ticket_id != ticket.id
            and existing.expires_at > moment
            and not force
        ):
            raise SupportError(TICKET_REPLY_CONFLICT)
        return await self._sessions.upsert(
            admin_user_id=actor.user.id,
            ticket_id=ticket.id,
            created_at=moment,
            expires_at=moment + timedelta(seconds=REPLY_SESSION_TTL_SECONDS),
        )

    async def cancel_reply_session(
        self, *, actor_admin_id: uuid.UUID
    ) -> None:
        actor = await self._require_actor(actor_admin_id)
        await self._sessions.delete(actor.user.id)

    async def send_reply(
        self,
        *,
        actor_admin_id: uuid.UUID,
        ticket_id: uuid.UUID,
        text: str,
        dedup_seed: str | None = None,
        request_id: str | None = None,
    ) -> SentReply:
        """Relay-ответ клиенту: запись в outbox и ``conversation_messages``."""
        actor = await self._require_actor(actor_admin_id)
        clean = (text or "").strip()
        if not clean or len(clean) > MAX_REPLY_LENGTH:
            raise SupportError(TICKET_REPLY_INVALID)
        ticket, conversation = await self._lock_ticket(ticket_id)
        self._require_access(actor, ticket)
        self._require_assignee(actor, ticket)
        self._require_open(ticket)
        moment = self._now()
        session = await self._sessions.get(actor.user.id, for_update=True)
        if session is None or session.ticket_id != ticket.id:
            raise SupportError(TICKET_REPLY_SESSION_REQUIRED)
        if session.expires_at <= moment:
            await self._sessions.delete(actor.user.id)
            raise SupportError(TICKET_REPLY_SESSION_EXPIRED)
        if conversation.handling_mode is not HandlingMode.HUMAN:
            await self._sessions.delete(actor.user.id)
            raise SupportError(TICKET_REPLY_SESSION_EXPIRED)
        client_language = await CustomerRepository(self.session).get_language_code(
            ticket.customer_id
        )
        if client_language not in SUPPORTED_LOCALES:
            client_language = None
        before = ticket_snapshot(ticket, conversation)
        message = ConversationMessage(
            id=uuid.uuid4(),
            conversation_id=ticket.conversation_id,
            ticket_id=ticket.id,
            direction=Direction.OUT,
            sender_type=SenderType.ADMIN,
            sender_admin_id=actor.user.id,
            text_content=clean,
            language_code=client_language,
            is_ai_generated=False,
            delivery_status="pending",
            created_at=moment,
        )
        self.session.add(message)
        await self.session.flush()
        outbox_key = (
            f"support:ticket:{ticket.id}:reply:{dedup_seed or message.id}"
        )
        await OutboxRepository(self.session).enqueue(
            conversation_id=ticket.conversation_id,
            dedup_key=outbox_key,
            text=html.escape(clean, quote=False),
        )
        ticket.status = SupportTicketStatus.WAITING_CUSTOMER
        ticket.version += 1
        ticket.updated_at = moment
        await self._sessions.delete(actor.user.id)
        await self.session.flush()
        after = ticket_snapshot(ticket, conversation)
        after["message_id"] = str(message.id)
        after["sender_admin_id"] = str(actor.user.id)
        after["outbox_key"] = outbox_key
        await self._audit(
            actor_id=actor.user.id,
            action="support.ticket.reply",
            ticket=ticket,
            before=before,
            after=after,
            request_id=request_id,
            now=moment,
        )
        return SentReply(ticket=ticket, message=message, outbox_key=outbox_key)
