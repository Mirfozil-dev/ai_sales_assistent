"""Клиенты, язык, согласия и каналы."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models.common import (
    created_at_column,
    enum_column,
    updated_at_column,
    utc_now,
    uuid_pk,
)


class LanguageSource(StrEnum):
    ONBOARDING = "onboarding"
    SETTINGS = "settings"


class ConsentType(StrEnum):
    AI_PROCESSING = "ai_processing"


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[uuid.UUID] = uuid_pk()
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    username: Mapped[str | None] = mapped_column(String(64))
    first_name: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()


class CustomerLanguagePreference(Base):
    __tablename__ = "customer_language_preferences"
    __table_args__ = (
        CheckConstraint(
            "language_code IN ('uz','ru','en','ar')",
            name="language_code_valid",
        ),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), primary_key=True
    )
    language_code: Mapped[str] = mapped_column(String(2), nullable=False)
    source: Mapped[LanguageSource] = mapped_column(
        enum_column(LanguageSource, "language_source"), nullable=False
    )
    set_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = updated_at_column()


class CustomerConsent(Base):
    __tablename__ = "customer_consents"
    __table_args__ = (
        CheckConstraint("consent_type = 'ai_processing'", name="consent_type_valid"),
        Index(
            "uq_customer_consents_active",
            "customer_id",
            "consent_type",
            "policy_version",
            "provider_chain_version",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    consent_type: Mapped[ConsentType] = mapped_column(
        enum_column(ConsentType, "consent_type"), nullable=False
    )
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_chain_version: Mapped[str] = mapped_column(String(64), nullable=False)
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)


class CustomerChannel(Base):
    __tablename__ = "customer_channels"
    __table_args__ = (
        CheckConstraint("channel_type = 'telegram_bot'", name="channel_type_valid"),
        Index(
            "uq_customer_channels_channel",
            "channel_type",
            "bot_id",
            "external_chat_id",
            unique=True,
        ),
        Index("ix_customer_channels_customer_id", "customer_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    channel_type: Mapped[str] = mapped_column(String(32), nullable=False)
    bot_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    external_chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    external_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = created_at_column()
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
