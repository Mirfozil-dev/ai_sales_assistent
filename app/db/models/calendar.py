"""Календарь по датам (без времени и слотов), ёмкость и остаток сока на сегодня."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Time,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models.common import (
    created_at_column,
    updated_at_column,
    uuid_pk,
)


class PreorderCalendar(Base):
    __tablename__ = "preorder_calendar"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    order_deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(255))
    updated_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()


class PreorderTimeSlot(Base):
    """Зарезервирована под будущие слоты; в MVP не используется и не заполняется."""

    __tablename__ = "preorder_time_slots"
    __table_args__ = (
        CheckConstraint("max_orders >= 0", name="max_orders_non_negative"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    date: Mapped[date] = mapped_column(
        Date, ForeignKey("preorder_calendar.date", ondelete="RESTRICT"), nullable=False
    )
    start_local: Mapped[time] = mapped_column(Time(timezone=False), nullable=False)
    end_local: Mapped[time] = mapped_column(Time(timezone=False), nullable=False)
    start_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    max_orders: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()


class DailyCapacity(Base):
    __tablename__ = "daily_capacity"
    __table_args__ = (
        CheckConstraint("max_orders >= 0", name="max_orders_non_negative"),
        CheckConstraint("version >= 0", name="version_non_negative"),
    )

    date: Mapped[date] = mapped_column(
        Date, ForeignKey("preorder_calendar.date", ondelete="RESTRICT"), primary_key=True
    )
    max_orders: Mapped[int] = mapped_column(Integer, nullable=False)
    is_closed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    updated_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
    updated_at: Mapped[datetime] = updated_at_column()


class DailyProductCapacity(Base):
    __tablename__ = "daily_product_capacities"
    __table_args__ = (
        CheckConstraint("max_qty >= 0", name="max_qty_non_negative"),
    )

    date: Mapped[date] = mapped_column(
        Date, ForeignKey("preorder_calendar.date", ondelete="RESTRICT"), primary_key=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), primary_key=True
    )
    max_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
    updated_at: Mapped[datetime] = updated_at_column()


class ProductDailyStock(Base):
    """Открытый администратором остаток сока на сегодняшнюю бизнес-дату."""

    __tablename__ = "product_daily_stock"
    __table_args__ = (
        CheckConstraint("available_qty >= 0", name="available_qty_non_negative"),
        CheckConstraint("version >= 0", name="version_non_negative"),
        Index("ix_product_daily_stock_date_available", "date", "is_available"),
    )

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), primary_key=True
    )
    available_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    is_available: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    updated_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
    updated_at: Mapped[datetime] = updated_at_column()
