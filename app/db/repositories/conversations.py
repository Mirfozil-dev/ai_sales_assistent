"""Диалоги, их lease и журнал входящих сообщений."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.common import utc_now
from app.db.models.conversations import (
    Conversation,
    ConversationMessage,
    Direction,
    SenderType,
)
from app.domain.conversations.states import FlowState, HandlingMode


class ConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_or_create(
        self,
        *,
        customer_id: uuid.UUID,
        customer_channel_id: uuid.UUID,
        channel_type: str,
        bot_id: int,
        external_chat_id: int,
    ) -> Conversation:
        now = utc_now()
        stmt = (
            pg_insert(Conversation)
            .values(
                id=uuid.uuid4(),
                customer_id=customer_id,
                customer_channel_id=customer_channel_id,
                channel_type=channel_type,
                bot_id=bot_id,
                external_chat_id=external_chat_id,
                flow_state=FlowState.LANGUAGE,
                context={},
                version=0,
                handling_mode=HandlingMode.BOT,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    Conversation.channel_type,
                    Conversation.bot_id,
                    Conversation.external_chat_id,
                ]
            )
            .returning(Conversation.id)
        )
        inserted_id = (await self.session.execute(stmt)).scalar_one_or_none()
        query = select(Conversation).where(
            Conversation.channel_type == channel_type,
            Conversation.bot_id == bot_id,
            Conversation.external_chat_id == external_chat_id,
        )
        if inserted_id is not None:
            query = select(Conversation).where(Conversation.id == inserted_id)
        conversation = (
            await self.session.execute(query.execution_options(populate_existing=True))
        ).scalar_one()
        return conversation

    async def get(self, conversation_id: uuid.UUID) -> Conversation | None:
        return await self.session.get(Conversation, conversation_id)

    async def acquire_lease(
        self,
        conversation_id: uuid.UUID,
        *,
        lease_seconds: int,
        now: datetime | None = None,
    ) -> bool:
        """Атомарно взять lease диалога; False — lease уже занят живым запросом."""
        moment = now or utc_now()
        lease_until = moment + timedelta(seconds=lease_seconds)
        result = await self.session.execute(
            update(Conversation)
            .where(
                Conversation.id == conversation_id,
                or_(
                    Conversation.handling_lease_until.is_(None),
                    Conversation.handling_lease_until < moment,
                ),
            )
            .values(handling_lease_until=lease_until, updated_at=moment)
            .returning(Conversation.id)
        )
        return result.scalar_one_or_none() is not None

    async def release_lease(self, conversation_id: uuid.UUID) -> None:
        await self.session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(handling_lease_until=None)
        )

    async def touch_last_customer_message(
        self,
        conversation_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> None:
        moment = now or utc_now()
        await self.session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(last_customer_message_at=moment, updated_at=moment)
        )

    async def set_language_state(
        self,
        conversation_id: uuid.UUID,
        *,
        flow_state: FlowState,
        now: datetime | None = None,
    ) -> None:
        """Перевести диалог в новое состояние и увеличить версию."""
        moment = now or utc_now()
        await self.session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(
                flow_state=flow_state,
                version=Conversation.version + 1,
                updated_at=moment,
            )
        )

    async def save_flow(
        self,
        conversation_id: uuid.UUID,
        *,
        flow_state: FlowState,
        context: dict[str, object],
        now: datetime | None = None,
    ) -> None:
        """Атомарно сохранить состояние шага и JSON-контекст (корзина/черновик)."""
        moment = now or utc_now()
        await self.session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(
                flow_state=flow_state,
                context=context,
                version=Conversation.version + 1,
                updated_at=moment,
            )
        )


class ConversationMessageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def log_incoming(
        self,
        *,
        conversation_id: uuid.UUID,
        external_message_id: int | None,
        text_content: str | None,
        language_code: str | None,
        ticket_id: uuid.UUID | None = None,
    ) -> None:
        """Записать входящее сообщение; повтор по (conversation, message_id) — no-op."""
        if external_message_id is None:
            return
        stmt = (
            pg_insert(ConversationMessage)
            .values(
                id=uuid.uuid4(),
                conversation_id=conversation_id,
                ticket_id=ticket_id,
                direction=Direction.IN,
                sender_type=SenderType.CUSTOMER,
                external_message_id=external_message_id,
                text_content=text_content,
                language_code=language_code,
                is_ai_generated=False,
                delivery_status="received",
                created_at=utc_now(),
            )
            .on_conflict_do_nothing()
        )
        await self.session.execute(stmt)

    async def list_for_ticket(
        self, ticket_id: uuid.UUID, *, limit: int = 6
    ) -> list[ConversationMessage]:
        """Последние сообщения тикета в хронологическом порядке."""
        rows = list(
            (
                await self.session.execute(
                    select(ConversationMessage)
                    .where(ConversationMessage.ticket_id == ticket_id)
                    .order_by(
                        ConversationMessage.created_at.desc(),
                        ConversationMessage.id.desc(),
                    )
                    .limit(limit)
                    .execution_options(populate_existing=True)
                )
            )
            .scalars()
            .all()
        )
        rows.reverse()
        return rows

    async def set_delivery_status(
        self, message_id: uuid.UUID, *, status: str
    ) -> None:
        await self.session.execute(
            update(ConversationMessage)
            .where(ConversationMessage.id == message_id)
            .values(delivery_status=status[:32])
        )
