"""Outbox исходящих сообщений: уникальный dedup_key и статусы доставки."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.common import utc_now
from app.db.models.conversations import OutboundMessage, OutboundStatus

MAX_ERROR_LENGTH = 255


class OutboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def enqueue(
        self,
        *,
        conversation_id: uuid.UUID,
        dedup_key: str,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        kind: str = "text",
    ) -> tuple[OutboundMessage, bool]:
        """Создать исходящее сообщение или вернуть уже созданное с тем же dedup_key."""
        now = utc_now()
        inserted_id = (
            await self.session.execute(
                pg_insert(OutboundMessage)
                .values(
                    id=uuid.uuid4(),
                    dedup_key=dedup_key,
                    conversation_id=conversation_id,
                    kind=kind,
                    text_content=text,
                    reply_markup=reply_markup,
                    status=OutboundStatus.PENDING,
                    attempts=0,
                    created_at=now,
                )
                .on_conflict_do_nothing(index_elements=[OutboundMessage.dedup_key])
                .returning(OutboundMessage.id)
            )
        ).scalar_one_or_none()
        if inserted_id is not None:
            message = await self.session.get(OutboundMessage, inserted_id)
            assert message is not None
            return message, True
        message = (
            await self.session.execute(
                select(OutboundMessage)
                .where(OutboundMessage.dedup_key == dedup_key)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        return message, False

    async def list_for_update(self, update_id: int) -> list[OutboundMessage]:
        """Все исходящие, привязанные к попытке обработки update (``update:<id>:<n>``)."""
        prefix = f"update:{update_id}:"
        rows = (
            await self.session.execute(
                select(OutboundMessage)
                .where(OutboundMessage.dedup_key.like(f"{prefix}%"))
                .order_by(OutboundMessage.dedup_key)
                .execution_options(populate_existing=True)
            )
        ).scalars()
        return list(rows)

    async def list_for_keys(self, keys: Sequence[str]) -> list[OutboundMessage]:
        """Исходящие с указанными ``dedup_key`` (ответы update и уведомления)."""
        if not keys:
            return []
        rows = (
            await self.session.execute(
                select(OutboundMessage)
                .where(OutboundMessage.dedup_key.in_(list(keys)))
                .order_by(OutboundMessage.dedup_key)
                .execution_options(populate_existing=True)
            )
        ).scalars()
        return list(rows)

    async def list_stale_menu_messages(
        self,
        conversation_id: uuid.UUID,
        *,
        exclude_keys: Sequence[str] = (),
    ) -> list[OutboundMessage]:
        """Доставленные сообщения-меню с inline-кнопками, ещё не удалённые.

        Меню — ответы обработчика (``update:<id>:<n>``) с ``inline_keyboard``;
        служебные уведомления (заказы, тикеты) имеют другие ключи и не
        считаются навигационным меню, поэтому не затрагиваются.
        """
        stmt = (
            select(OutboundMessage)
            .where(
                OutboundMessage.conversation_id == conversation_id,
                OutboundMessage.status == OutboundStatus.SENT,
                OutboundMessage.telegram_message_id.is_not(None),
                OutboundMessage.deleted_at.is_(None),
                OutboundMessage.dedup_key.like("update:%"),
                OutboundMessage.reply_markup.has_key("inline_keyboard"),
            )
            .order_by(OutboundMessage.created_at, OutboundMessage.dedup_key)
            .execution_options(populate_existing=True)
        )
        if exclude_keys:
            stmt = stmt.where(OutboundMessage.dedup_key.not_in(list(exclude_keys)))
        rows = (await self.session.execute(stmt)).scalars()
        return list(rows)

    async def mark_deleted(
        self,
        message_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> None:
        await self.session.execute(
            update(OutboundMessage)
            .where(OutboundMessage.id == message_id)
            .values(deleted_at=now or utc_now())
        )

    async def mark_deleted_by_telegram_message(
        self,
        conversation_id: uuid.UUID,
        telegram_message_id: int,
        *,
        now: datetime | None = None,
    ) -> int:
        """Пометить удалённым сообщение бота по его ``telegram_message_id``."""
        result = await self.session.execute(
            update(OutboundMessage)
            .where(
                OutboundMessage.conversation_id == conversation_id,
                OutboundMessage.telegram_message_id == telegram_message_id,
                OutboundMessage.deleted_at.is_(None),
            )
            .values(deleted_at=now or utc_now())
        )
        return int(result.rowcount or 0)

    async def mark_sending(self, message_id: uuid.UUID) -> int | None:
        """Перевести pending → sending и вернуть номер попытки; иначе None."""
        attempts = (
            await self.session.execute(
                update(OutboundMessage)
                .where(
                    OutboundMessage.id == message_id,
                    OutboundMessage.status == OutboundStatus.PENDING,
                )
                .values(
                    status=OutboundStatus.SENDING,
                    attempts=OutboundMessage.attempts + 1,
                    last_error=None,
                )
                .returning(OutboundMessage.attempts)
            )
        ).scalar_one_or_none()
        return attempts

    async def mark_sent(
        self,
        message_id: uuid.UUID,
        *,
        telegram_message_id: int,
        now: datetime | None = None,
    ) -> None:
        moment = now or utc_now()
        await self.session.execute(
            update(OutboundMessage)
            .where(OutboundMessage.id == message_id)
            .values(
                status=OutboundStatus.SENT,
                telegram_message_id=telegram_message_id,
                sent_at=moment,
                last_error=None,
            )
        )

    async def mark_status(
        self,
        message_id: uuid.UUID,
        status: OutboundStatus,
        *,
        error_code: str | None = None,
    ) -> None:
        await self.session.execute(
            update(OutboundMessage)
            .where(OutboundMessage.id == message_id)
            .values(
                status=status,
                last_error=error_code[:MAX_ERROR_LENGTH] if error_code else None,
            )
        )
