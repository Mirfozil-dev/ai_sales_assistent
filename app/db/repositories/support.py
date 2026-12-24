"""Обращения поддержки и сессии ответа администратора."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.admins import AdminReplySession
from app.db.models.conversations import Conversation
from app.db.models.ordering import SupportTicket, SupportTicketStatus


class SupportTicketRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(
        self, ticket_id: uuid.UUID, *, for_update: bool = False
    ) -> SupportTicket | None:
        stmt = select(SupportTicket).where(SupportTicket.id == ticket_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (
            await self.session.execute(
                stmt.execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

    async def get_open_for_conversation(
        self, conversation_id: uuid.UUID, *, for_update: bool = False
    ) -> SupportTicket | None:
        """Открытый (не закрытый) тикет диалога: частичный уникальный индекс."""
        stmt = select(SupportTicket).where(
            SupportTicket.conversation_id == conversation_id,
            SupportTicket.status != SupportTicketStatus.CLOSED,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (
            await self.session.execute(
                stmt.execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

    async def list_active(
        self,
        *,
        assigned_admin_id: uuid.UUID | None = None,
        limit: int = 15,
    ) -> list[SupportTicket]:
        """Незакрытые тикеты; Operator получает только назначенные ему."""
        stmt = select(SupportTicket).where(
            SupportTicket.status != SupportTicketStatus.CLOSED
        )
        if assigned_admin_id is not None:
            stmt = stmt.where(SupportTicket.assigned_admin_id == assigned_admin_id)
        stmt = stmt.order_by(
            SupportTicket.updated_at.desc(), SupportTicket.id.desc()
        ).limit(limit)
        return list((await self.session.execute(stmt)).scalars().all())

    async def lock_conversation(
        self, conversation_id: uuid.UUID
    ) -> Conversation | None:
        return (
            await self.session.execute(
                select(Conversation)
                .where(Conversation.id == conversation_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

    async def delete_reply_sessions_for_ticket(self, ticket_id: uuid.UUID) -> None:
        await self.session.execute(
            delete(AdminReplySession).where(AdminReplySession.ticket_id == ticket_id)
        )


class AdminReplySessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(
        self, admin_user_id: uuid.UUID, *, for_update: bool = False
    ) -> AdminReplySession | None:
        stmt = select(AdminReplySession).where(
            AdminReplySession.admin_user_id == admin_user_id
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (
            await self.session.execute(
                stmt.execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

    async def upsert(
        self,
        *,
        admin_user_id: uuid.UUID,
        ticket_id: uuid.UUID,
        created_at: datetime,
        expires_at: datetime,
    ) -> AdminReplySession:
        """Одна активная сессия на администратора: новая заменяет старую."""
        stmt = (
            pg_insert(AdminReplySession)
            .values(
                admin_user_id=admin_user_id,
                ticket_id=ticket_id,
                created_at=created_at,
                expires_at=expires_at,
            )
            .on_conflict_do_update(
                index_elements=[AdminReplySession.admin_user_id],
                set_={
                    "ticket_id": ticket_id,
                    "created_at": created_at,
                    "expires_at": expires_at,
                },
            )
        )
        await self.session.execute(stmt)
        session = await self.get(admin_user_id)
        assert session is not None  # noqa: S101 - строка только что записана
        return session

    async def delete(self, admin_user_id: uuid.UUID) -> None:
        await self.session.execute(
            delete(AdminReplySession).where(
                AdminReplySession.admin_user_id == admin_user_id
            )
        )
