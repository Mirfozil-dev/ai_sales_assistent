"""Диалоги, callback-токены, сообщения, входящие update и outbox."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models.common import (
    created_at_column,
    enum_column,
    updated_at_column,
    utc_now,
    uuid_pk,
)
from app.domain.conversations.states import FlowState, HandlingMode


class Direction(StrEnum):
    IN = "in"
    OUT = "out"


class SenderType(StrEnum):
    CUSTOMER = "customer"
    BOT = "bot"
    ADMIN = "admin"
    SYSTEM = "system"


class TelegramUpdateStatus(StrEnum):
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


class OutboundStatus(StrEnum):
    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    UNDELIVERABLE = "undeliverable"
    UNCERTAIN = "uncertain"


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("channel_type = 'telegram_bot'", name="channel_type_valid"),
        CheckConstraint("version >= 0", name="version_non_negative"),
        Index(
            "uq_conversations_channel",
            "channel_type",
            "bot_id",
            "external_chat_id",
            unique=True,
        ),
        Index("ix_conversations_customer_id", "customer_id"),
        Index("ix_conversations_handling_mode", "handling_mode"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    customer_channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customer_channels.id", ondelete="RESTRICT"), nullable=False
    )
    channel_type: Mapped[str] = mapped_column(String(32), nullable=False, default="telegram_bot")
    bot_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    external_chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    flow_state: Mapped[FlowState] = mapped_column(
        enum_column(FlowState, "flow_state"),
        nullable=False,
        default=FlowState.LANGUAGE,
        server_default=FlowState.LANGUAGE.value,
    )
    context: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    handling_mode: Mapped[HandlingMode] = mapped_column(
        enum_column(HandlingMode, "handling_mode"),
        nullable=False,
        default=HandlingMode.BOT,
        server_default=HandlingMode.BOT.value,
    )
    handling_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
    handling_lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_customer_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()


class CallbackToken(Base):
    __tablename__ = "callback_tokens"
    __table_args__ = (Index("ix_callback_tokens_expires_at", "expires_at"),)

    token: Mapped[str] = mapped_column(String(16), primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    single_use: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_column()


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    __table_args__ = (
        CheckConstraint(
            "language_code IS NULL OR language_code IN ('uz','ru','en','ar')",
            name="language_code_valid",
        ),
        Index(
            "uq_conversation_messages_incoming",
            "conversation_id",
            "external_message_id",
            unique=True,
            postgresql_where=text("direction = 'in'"),
        ),
        Index("ix_conversation_messages_conversation_created", "conversation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("support_tickets.id", ondelete="RESTRICT")
    )
    direction: Mapped[Direction] = mapped_column(
        enum_column(Direction, "direction"), nullable=False
    )
    sender_type: Mapped[SenderType] = mapped_column(
        enum_column(SenderType, "sender_type"), nullable=False
    )
    sender_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
    external_message_id: Mapped[int | None] = mapped_column(BigInteger)
    reply_to_external_message_id: Mapped[int | None] = mapped_column(BigInteger)
    text_content: Mapped[str | None] = mapped_column(Text)
    language_code: Mapped[str | None] = mapped_column(String(2))
    is_ai_generated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    delivery_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", server_default="pending"
    )
    created_at: Mapped[datetime] = created_at_column()


class TelegramUpdate(Base):
    __tablename__ = "telegram_updates"
    __table_args__ = (
        CheckConstraint("attempts >= 1", name="attempts_positive"),
        Index("ix_telegram_updates_status_lease", "status", "lease_until"),
    )

    update_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    dedup_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    status: Mapped[TelegramUpdateStatus] = mapped_column(
        enum_column(TelegramUpdateStatus, "telegram_update_status"),
        nullable=False,
        default=TelegramUpdateStatus.PROCESSING,
        server_default=TelegramUpdateStatus.PROCESSING.value,
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(255))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OutboundMessage(Base):
    __tablename__ = "outbound_messages"
    __table_args__ = (
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        Index("ix_outbound_messages_status_created", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    dedup_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(
        String(32), nullable=False, default="text", server_default="text"
    )
    text_content: Mapped[str] = mapped_column(Text, nullable=False)
    reply_markup: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[OutboundStatus] = mapped_column(
        enum_column(OutboundStatus, "outbound_status"),
        nullable=False,
        default=OutboundStatus.PENDING,
        server_default=OutboundStatus.PENDING.value,
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)
    last_error: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = created_at_column()
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
