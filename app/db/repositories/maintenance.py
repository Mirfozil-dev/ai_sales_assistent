"""Уборка технических строк и служебные запросы для ``/internal/tick``.

Ретенция касается только переписки и служебных таблиц. Заказы, история
статусов/оплаты, аудит, тикеты и настройки не удаляются: это бизнес-данные.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.admins import AdminReplySession, BusinessSetting
from app.db.models.ai import AiInteraction, AiUsageMinute
from app.db.models.conversations import (
    CallbackToken,
    ConversationMessage,
    OutboundMessage,
    OutboundStatus,
    TelegramUpdate,
)
from app.db.models.ordering import Order
from app.domain.ordering.statuses import RESERVING_ORDER_STATUSES

# Дата последней отправленной дневной сводки (бизнес-дата в формате ISO).
DAILY_SUMMARY_SETTING_KEY = "maintenance.daily_summary_date"


@dataclass(frozen=True, slots=True)
class CleanupCounts:
    conversation_messages: int = 0
    outbound_messages: int = 0
    telegram_updates: int = 0
    callback_tokens: int = 0
    ai_interactions: int = 0
    ai_usage_minute: int = 0
    admin_reply_sessions: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "conversation_messages": self.conversation_messages,
            "outbound_messages": self.outbound_messages,
            "telegram_updates": self.telegram_updates,
            "callback_tokens": self.callback_tokens,
            "ai_interactions": self.ai_interactions,
            "ai_usage_minute": self.ai_usage_minute,
            "admin_reply_sessions": self.admin_reply_sessions,
        }


@dataclass(frozen=True, slots=True)
class SummaryMetrics:
    orders_created: int = 0
    active_bookings: int = 0
    outbox_failed: int = 0
    outbox_undeliverable: int = 0
    outbox_uncertain: int = 0
    db_size_bytes: int = 0


class MaintenanceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_pending_outbox_keys(
        self, *, before: datetime, limit: int
    ) -> list[str]:
        """Ключи зависших ``pending``-сообщений (не ``sending``/``uncertain``)."""
        rows = (
            await self.session.execute(
                select(OutboundMessage.dedup_key)
                .where(
                    OutboundMessage.status == OutboundStatus.PENDING,
                    OutboundMessage.created_at <= before,
                )
                .order_by(OutboundMessage.created_at, OutboundMessage.dedup_key)
                .limit(limit)
            )
        ).scalars()
        return list(rows)

    async def cleanup(
        self,
        *,
        now: datetime,
        retention_days: int,
        token_grace_days: int = 1,
        minute_retention_days: int = 1,
        reply_session_grace_days: int = 1,
    ) -> CleanupCounts:
        """Удалить устаревшую переписку и отработавшие технические строки.

        ``pending`` в outbox не удаляется: его сначала добирает доставка.
        Остальные строки старше ретенции (включая древние ``sending``, которые
        уже не могут быть активной отправкой) удаляются вместе с перепиской;
        ``pending``-строки старше ретенции удалит следующий tick после добора.
        """
        retention_cutoff = now - timedelta(days=retention_days)
        token_cutoff = now - timedelta(days=token_grace_days)
        minute_cutoff = now - timedelta(days=minute_retention_days)
        session_cutoff = now - timedelta(days=reply_session_grace_days)

        deleted_messages = await self._delete(
            delete(ConversationMessage).where(
                ConversationMessage.created_at < retention_cutoff
            )
        )
        deleted_outbound = await self._delete(
            delete(OutboundMessage).where(
                OutboundMessage.created_at < retention_cutoff,
                OutboundMessage.status != OutboundStatus.PENDING,
            )
        )
        deleted_updates = await self._delete(
            delete(TelegramUpdate).where(TelegramUpdate.received_at < retention_cutoff)
        )
        deleted_tokens = await self._delete(
            delete(CallbackToken).where(CallbackToken.expires_at < token_cutoff)
        )
        deleted_ai = await self._delete(
            delete(AiInteraction).where(AiInteraction.created_at < retention_cutoff)
        )
        deleted_minutes = await self._delete(
            delete(AiUsageMinute).where(AiUsageMinute.minute_start < minute_cutoff)
        )
        deleted_sessions = await self._delete(
            delete(AdminReplySession).where(AdminReplySession.expires_at < session_cutoff)
        )
        return CleanupCounts(
            conversation_messages=deleted_messages,
            outbound_messages=deleted_outbound,
            telegram_updates=deleted_updates,
            callback_tokens=deleted_tokens,
            ai_interactions=deleted_ai,
            ai_usage_minute=deleted_minutes,
            admin_reply_sessions=deleted_sessions,
        )

    async def get_daily_summary_date(self) -> date | None:
        row = await self.session.get(BusinessSetting, DAILY_SUMMARY_SETTING_KEY)
        if row is None or not isinstance(row.value, dict):
            return None
        raw = row.value.get("date")
        if not isinstance(raw, str):
            return None
        try:
            return date.fromisoformat(raw)
        except ValueError:
            return None

    async def claim_daily_summary(self, *, day: date, now: datetime) -> bool:
        """Атомарно занять отправку сводки на дату ``day``.

        Возвращает ``True`` только одному вызову на бизнес-дату: параллельные
        или повторные tick не пришлют сводку дважды.
        """
        day_iso = day.isoformat()
        statement = (
            pg_insert(BusinessSetting)
            .values(
                key=DAILY_SUMMARY_SETTING_KEY,
                value={"date": day_iso, "sent_at": now.isoformat()},
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=[BusinessSetting.key],
                set_={"value": {"date": day_iso, "sent_at": now.isoformat()}, "updated_at": now},
                where=BusinessSetting.value["date"].astext != day_iso,
            )
            .returning(BusinessSetting.key)
        )
        claimed = (await self.session.execute(statement)).scalar_one_or_none()
        return claimed is not None

    async def summary_metrics(
        self, *, day_start: datetime, day_end: datetime, now: datetime
    ) -> SummaryMetrics:
        orders_created = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Order)
                    .where(Order.created_at >= day_start, Order.created_at < day_end)
                )
            ).scalar_one()
            or 0
        )
        active_bookings = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Order)
                    .where(
                        Order.status.in_(tuple(RESERVING_ORDER_STATUSES)),
                        Order.reservation_expires_at.is_not(None),
                        Order.reservation_expires_at > now,
                    )
                )
            ).scalar_one()
            or 0
        )
        outbox_rows = (
            await self.session.execute(
                select(OutboundMessage.status, func.count())
                .where(
                    OutboundMessage.status.in_(
                        (
                            OutboundStatus.FAILED,
                            OutboundStatus.UNDELIVERABLE,
                            OutboundStatus.UNCERTAIN,
                        )
                    )
                )
                .group_by(OutboundMessage.status)
            )
        ).all()
        outbox_counts = {status: int(count) for status, count in outbox_rows}
        db_size_bytes = int(
            (
                await self.session.execute(
                    select(func.pg_database_size(func.current_database()))
                )
            ).scalar_one()
            or 0
        )
        return SummaryMetrics(
            orders_created=orders_created,
            active_bookings=active_bookings,
            outbox_failed=outbox_counts.get(OutboundStatus.FAILED, 0),
            outbox_undeliverable=outbox_counts.get(OutboundStatus.UNDELIVERABLE, 0),
            outbox_uncertain=outbox_counts.get(OutboundStatus.UNCERTAIN, 0),
            db_size_bytes=db_size_bytes,
        )

    async def _delete(self, statement: Any) -> int:
        result = await self.session.execute(statement)
        return int(result.rowcount or 0)
