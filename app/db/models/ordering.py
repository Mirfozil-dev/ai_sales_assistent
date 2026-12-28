"""Заказы, позиции, история статусов, заметки и обращения поддержки."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models.common import (
    created_at_column,
    enum_column,
    updated_at_column,
    uuid_pk,
)
from app.domain.ordering.statuses import (
    ActorType,
    DeliveryPricingStatus,
    FulfillmentMode,
    FulfillmentType,
    OrderStatus,
    PaymentStatus,
)


class SupportTicketStatus(StrEnum):
    OPEN = "open"
    ASSIGNED = "assigned"
    WAITING_CUSTOMER = "waiting_customer"
    CLOSED = "closed"


_ACTIVE_ORDER_STATUSES = (
    "'awaiting_customer_acceptance','confirmed','in_preparation',"
    "'ready','out_for_delivery','completed'"
)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("language_code IN ('uz','ru','en','ar')", name="language_code_valid"),
        CheckConstraint("channel_type = 'telegram_bot'", name="channel_type_valid"),
        CheckConstraint("currency = 'EGP'", name="currency_egp"),
        CheckConstraint("subtotal >= 0", name="subtotal_non_negative"),
        CheckConstraint(
            "delivery_fee IS NULL OR delivery_fee >= 0", name="delivery_fee_non_negative"
        ),
        CheckConstraint("total IS NULL OR total >= 0", name="total_non_negative"),
        CheckConstraint("version >= 0", name="version_non_negative"),
        CheckConstraint(
            "contact_phone IS NULL OR length(contact_phone) BETWEEN 7 AND 16",
            name="contact_phone_length",
        ),
        CheckConstraint(
            "delivery_lat IS NULL OR (delivery_lat BETWEEN -90 AND 90)",
            name="delivery_lat_range",
        ),
        CheckConstraint(
            "delivery_lng IS NULL OR (delivery_lng BETWEEN -180 AND 180)",
            name="delivery_lng_range",
        ),
        CheckConstraint(
            "(delivery_lat IS NULL AND delivery_lng IS NULL) "
            "OR (delivery_lat IS NOT NULL AND delivery_lng IS NOT NULL)",
            name="delivery_coordinates_pair",
        ),
        CheckConstraint(
            "delivery_fee IS NULL OR total = subtotal + delivery_fee",
            name="total_matches_fee",
        ),
        CheckConstraint(
            "fulfillment_type IS NOT NULL OR ("
            "delivery_zone_id IS NULL AND delivery_zone_name IS NULL "
            "AND delivery_lat IS NULL AND delivery_lng IS NULL "
            "AND delivery_location_accuracy_m IS NULL "
            "AND delivery_pricing_status IS NULL AND delivery_fee IS NULL AND total IS NULL "
            "AND delivery_fee_reason IS NULL AND delivery_fee_set_by_admin_id IS NULL "
            "AND delivery_quoted_at IS NULL)",
            name="unset_fulfillment_fields_null",
        ),
        CheckConstraint(
            "fulfillment_type IS DISTINCT FROM 'pickup' OR ("
            "delivery_zone_id IS NULL AND delivery_zone_name IS NULL "
            "AND delivery_lat IS NULL AND delivery_lng IS NULL "
            "AND delivery_location_accuracy_m IS NULL "
            "AND delivery_pricing_status = 'pickup_free' "
            "AND delivery_fee = 0.00 AND total = subtotal "
            "AND delivery_fee_set_by_admin_id IS NULL "
            "AND delivery_quoted_at IS NULL AND delivery_fee_reason IS NULL)",
            name="pickup_fields_consistent",
        ),
        CheckConstraint(
            "fulfillment_type IS DISTINCT FROM 'delivery' OR ("
            "delivery_zone_id IS NOT NULL AND delivery_zone_name IS NOT NULL "
            "AND delivery_pricing_status IS NOT NULL "
            "AND (status IN ('draft','expired') "
            "OR (delivery_lat IS NOT NULL AND delivery_lng IS NOT NULL)))",
            name="delivery_fields_required",
        ),
        CheckConstraint(
            "fulfillment_type IS DISTINCT FROM 'delivery' "
            "OR delivery_pricing_status IS DISTINCT FROM 'pending_admin_quote' OR ("
            "delivery_fee IS NULL AND total IS NULL "
            "AND delivery_fee_reason IS NULL AND delivery_fee_set_by_admin_id IS NULL "
            "AND delivery_quoted_at IS NULL)",
            name="pending_quote_fields_null",
        ),
        CheckConstraint(
            "fulfillment_type IS DISTINCT FROM 'delivery' "
            "OR delivery_pricing_status IS DISTINCT FROM 'admin_quote' OR ("
            "delivery_fee IS NOT NULL AND delivery_fee >= 0 "
            "AND total IS NOT NULL AND total = subtotal + delivery_fee "
            "AND delivery_fee_reason IS NOT NULL "
            "AND length(btrim(delivery_fee_reason)) > 0 "
            "AND delivery_fee_set_by_admin_id IS NOT NULL "
            "AND delivery_quoted_at IS NOT NULL)",
            name="admin_quote_fields_required",
        ),
        CheckConstraint(
            "status IS DISTINCT FROM 'out_for_delivery' "
            "OR fulfillment_type = 'delivery'",
            name="out_for_delivery_only_delivery",
        ),
        CheckConstraint(
            "fulfillment_type IS NOT NULL OR status IN ('draft','expired')",
            name="fulfillment_required_after_draft",
        ),
        CheckConstraint(
            f"status NOT IN ({_ACTIVE_ORDER_STATUSES}) OR ("
            "fulfillment_type = 'delivery' AND delivery_pricing_status = 'admin_quote' "
            "AND delivery_fee IS NOT NULL AND total IS NOT NULL) OR ("
            "fulfillment_type = 'pickup' AND delivery_pricing_status = 'pickup_free' "
            "AND delivery_fee = 0.00 AND total IS NOT NULL)",
            name="quote_required_from_acceptance",
        ),
        Index("ix_orders_customer_created", "customer_id", "created_at"),
        Index("ix_orders_status_created", "status", "created_at"),
        Index("ix_orders_assigned_status", "assigned_admin_id", "status"),
        Index(
            "ix_orders_scheduled_status_reservation",
            "scheduled_date",
            "status",
            "reservation_expires_at",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    public_number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False
    )
    language_code: Mapped[str] = mapped_column(String(2), nullable=False)
    channel_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="telegram_bot", server_default="telegram_bot"
    )
    status: Mapped[OrderStatus] = mapped_column(
        enum_column(OrderStatus, "order_status"),
        nullable=False,
        default=OrderStatus.DRAFT,
        server_default=OrderStatus.DRAFT.value,
    )
    payment_status: Mapped[PaymentStatus] = mapped_column(
        enum_column(PaymentStatus, "payment_status"),
        nullable=False,
        default=PaymentStatus.UNPAID,
        server_default=PaymentStatus.UNPAID.value,
    )
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="EGP", server_default="EGP"
    )
    # Снимок контакта клиента на момент оформления: телефон для связи и
    # Telegram-профиль, чтобы администратор видел, кто оформил заказ.
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    contact_telegram_user_id: Mapped[int | None] = mapped_column(BigInteger)
    contact_telegram_username: Mapped[str | None] = mapped_column(String(64))
    contact_telegram_first_name: Mapped[str | None] = mapped_column(String(255))
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    delivery_fee: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    total: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    scheduled_date: Mapped[date] = mapped_column(Date, nullable=False)
    fulfillment_type: Mapped[FulfillmentType | None] = mapped_column(
        enum_column(FulfillmentType, "fulfillment_type")
    )
    delivery_zone_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("delivery_zones.id", ondelete="RESTRICT")
    )
    delivery_zone_name: Mapped[str | None] = mapped_column(String(255))
    delivery_lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    delivery_lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    delivery_location_accuracy_m: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    delivery_pricing_status: Mapped[DeliveryPricingStatus | None] = mapped_column(
        enum_column(DeliveryPricingStatus, "delivery_pricing_status")
    )
    delivery_fee_set_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
    delivery_quoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_fee_reason: Mapped[str | None] = mapped_column(Text)
    reservation_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    customer_responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assigned_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        UniqueConstraint(
            "order_id", "product_id", "fulfillment_mode", name="uq_order_items_order_product_mode"
        ),
        CheckConstraint("units > 0", name="units_positive"),
        CheckConstraint("pack_size_snapshot > 0", name="pack_size_snapshot_positive"),
        CheckConstraint(
            "qty_pieces = units * pack_size_snapshot", name="qty_pieces_matches_units"
        ),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        CheckConstraint("line_total >= 0", name="line_total_non_negative"),
        CheckConstraint("line_total = units * unit_price", name="line_total_matches_units"),
        CheckConstraint("currency = 'EGP'", name="currency_egp"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    product_name_snapshot: Mapped[str] = mapped_column(String(255), nullable=False)
    unit_label_snapshot: Mapped[str] = mapped_column(String(128), nullable=False)
    units: Mapped[int] = mapped_column(Integer, nullable=False)
    pack_size_snapshot: Mapped[int] = mapped_column(Integer, nullable=False)
    qty_pieces: Mapped[int] = mapped_column(Integer, nullable=False)
    fulfillment_mode: Mapped[FulfillmentMode] = mapped_column(
        enum_column(FulfillmentMode, "item_fulfillment_mode"), nullable=False
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="EGP", server_default="EGP"
    )


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"
    __table_args__ = (Index("ix_order_status_history_order_created", "order_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    from_status: Mapped[OrderStatus | None] = mapped_column(
        enum_column(OrderStatus, "from_order_status")
    )
    to_status: Mapped[OrderStatus] = mapped_column(
        enum_column(OrderStatus, "to_order_status"), nullable=False
    )
    actor_type: Mapped[ActorType] = mapped_column(
        enum_column(ActorType, "actor_type"), nullable=False
    )
    actor_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
    actor_customer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT")
    )
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_column()


class PaymentStatusHistory(Base):
    __tablename__ = "payment_status_history"
    __table_args__ = (
        CheckConstraint(
            "amount IS NULL OR amount >= 0", name="amount_non_negative"
        ),
        Index("ix_payment_status_history_order_created", "order_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    from_status: Mapped[PaymentStatus | None] = mapped_column(
        enum_column(PaymentStatus, "from_payment_status")
    )
    to_status: Mapped[PaymentStatus] = mapped_column(
        enum_column(PaymentStatus, "to_payment_status"), nullable=False
    )
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    actor_admin_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_at_column()


class OrderNote(Base):
    __tablename__ = "order_notes"
    __table_args__ = (Index("ix_order_notes_order_created", "order_id", "created_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    author_admin_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT"), nullable=False
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_at_column()


class SupportTicket(Base):
    __tablename__ = "support_tickets"
    __table_args__ = (
        CheckConstraint("version >= 0", name="version_non_negative"),
        Index(
            "uq_support_tickets_open_per_conversation",
            "conversation_id",
            unique=True,
            postgresql_where=text("status <> 'closed'"),
        ),
        Index("ix_support_tickets_customer_status", "customer_id", "status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    public_number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT")
    )
    status: Mapped[SupportTicketStatus] = mapped_column(
        enum_column(SupportTicketStatus, "support_ticket_status"),
        nullable=False,
        default=SupportTicketStatus.OPEN,
        server_default=SupportTicketStatus.OPEN.value,
    )
    assigned_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
