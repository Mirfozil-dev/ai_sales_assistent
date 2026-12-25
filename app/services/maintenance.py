"""Идемпотентная уборка по ``POST /internal/tick``.

Что делает tick (вызывается редко, вручную или внешним планировщиком):
1. добирает зависшие ``pending``-сообщения outbox (никогда не повторяет
   ``uncertain``) и доставляет их через ``OutboxDeliverer``;
2. переводит просроченные брони/черновики в ``expired`` (освобождая ёмкость);
3. удаляет переписку и технические строки старше ретенции;
4. при первом вызове после смены бизнес-даты (``Africa/Cairo``) отправляет
   администраторам дневную сводку — каждому на его языке.

Заказы, история, аудит, тикеты и настройки не удаляются. Корректность
основных сценариев не зависит от вызова tick: истечение броней ленивое,
а outbox доставляется в рамках webhook.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.channels.base import MessagingPort, OutboundMessage
from app.channels.telegram.keyboards import ADMIN_HEALTH_CALLBACK
from app.db.models.common import utc_now
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.maintenance import (
    CleanupCounts,
    MaintenanceRepository,
    SummaryMetrics,
)
from app.db.repositories.orders import OrderRepository
from app.db.repositories.settings import BusinessSettingsRepository
from app.domain.common.timeutils import business_date
from app.i18n.translator import Translator, get_translator
from app.services.ai_alerts import admin_recipients
from app.services.health_admin import NEON_STORAGE_LIMIT_BYTES
from app.services.outbox import DeliveryReport, OutboxDeliverer

logger = logging.getLogger(__name__)

# Зависшее pending-сообщение считаем брошенным, если webhook не доставил его
# за это время (обычный ответ укладывается в секунды).
OUTBOX_PENDING_GRACE_SECONDS = 300
OUTBOX_BATCH_SIZE = 20
DEFAULT_TIMEZONE = "Africa/Cairo"

Clock = Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class DailySummary:
    business_date: date
    timezone: str
    metrics: SummaryMetrics
    db_limit_bytes: int = NEON_STORAGE_LIMIT_BYTES


@dataclass(frozen=True, slots=True)
class TickReport:
    expired_orders: int = 0
    outbox_attempted: int = 0
    outbox: DeliveryReport = DeliveryReport()
    cleanup: CleanupCounts = CleanupCounts()
    daily_summary: DailySummary | None = None
    daily_summary_recipients: int = 0

    def actions(self) -> list[dict[str, Any]]:
        """Краткий отчёт для HTTP-ответа: только счётчики, без идентификаторов."""
        summary_action: dict[str, Any] = {
            "action": "daily_summary",
            "sent": self.daily_summary is not None,
            "date": (
                self.daily_summary.business_date.isoformat()
                if self.daily_summary is not None
                else None
            ),
            "recipients": self.daily_summary_recipients,
        }
        return [
            {"action": "expire_orders", "count": self.expired_orders},
            {
                "action": "retry_outbox",
                "attempted": self.outbox_attempted,
                "sent": self.outbox.sent,
                "failed": self.outbox.failed,
                "undeliverable": self.outbox.undeliverable,
                "uncertain": self.outbox.uncertain,
                "skipped": self.outbox.skipped,
            },
            {"action": "cleanup", **self.cleanup.as_dict()},
            summary_action,
        ]


class MaintenanceService:
    """Уборка по tick; все шаги идемпотентны и не требуют фонового worker-а."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        messaging: MessagingPort | None = None,
        clock: Clock = utc_now,
        retention_days: int = 30,
        outbox_grace_seconds: int = OUTBOX_PENDING_GRACE_SECONDS,
        outbox_batch_size: int = OUTBOX_BATCH_SIZE,
        translator: Translator | None = None,
        bootstrap_owner_telegram_id: int = 0,
        default_timezone: str = DEFAULT_TIMEZONE,
        db_limit_bytes: int = NEON_STORAGE_LIMIT_BYTES,
    ) -> None:
        self._session_factory = session_factory
        self._messaging = messaging
        self._clock = clock
        self._retention_days = max(1, retention_days)
        self._outbox_grace_seconds = max(0, outbox_grace_seconds)
        self._outbox_batch_size = max(1, outbox_batch_size)
        self._translator = translator
        self._bootstrap_owner_telegram_id = bootstrap_owner_telegram_id
        self._default_timezone = default_timezone
        self._db_limit_bytes = max(1, db_limit_bytes)

    async def run_tick(
        self, *, now: datetime | None = None, request_id: str | None = None
    ) -> TickReport:
        moment = now or self._clock()
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        pending_before = moment - timedelta(seconds=self._outbox_grace_seconds)

        outbox_report = DeliveryReport()
        attempted = 0
        if self._messaging is not None:
            async with self._session_factory() as session:
                keys = await MaintenanceRepository(session).list_pending_outbox_keys(
                    before=pending_before, limit=self._outbox_batch_size
                )
            if keys:
                attempted = len(keys)
                try:
                    deliverer = OutboxDeliverer(self._session_factory, self._messaging)
                    outbox_report = await deliverer.deliver_keys(keys)
                except Exception as exc:  # noqa: BLE001 - сбой добора не должен срывать уборку
                    logger.warning(
                        "outbox_retry_failed",
                        extra={"error_type": type(exc).__name__},
                    )

        expired_ids: list[uuid.UUID] = []
        summary: DailySummary | None = None
        async with self._session_factory() as session:
            expired_ids = await OrderRepository(session).expire_overdue(moment)
            repository = MaintenanceRepository(session)
            cleanup = await repository.cleanup(
                now=moment, retention_days=self._retention_days
            )
            if self._messaging is not None:
                summary = await self._claim_and_build_summary(
                    session, repository, now=moment
                )
            await session.commit()

        recipients = 0
        if summary is not None:
            recipients = await self._send_daily_summary(summary, moment=moment)

        report = TickReport(
            expired_orders=len(expired_ids),
            outbox_attempted=attempted,
            outbox=outbox_report,
            cleanup=cleanup,
            daily_summary=summary,
            daily_summary_recipients=recipients,
        )
        logger.info(
            "internal_tick_completed",
            extra={
                "request_id": request_id,
                "expired_orders": report.expired_orders,
                "outbox_attempted": report.outbox_attempted,
                "outbox_sent": outbox_report.sent,
            },
        )
        return report

    async def _claim_and_build_summary(
        self,
        session: AsyncSession,
        repository: MaintenanceRepository,
        *,
        now: datetime,
    ) -> DailySummary | None:
        """Занять сводку на текущую бизнес-дату и посчитать её метрики."""
        try:
            flow = await BusinessSettingsRepository(session).get_flow_settings()
            tz_name = flow.timezone or self._default_timezone
            zone = ZoneInfo(tz_name)
        except Exception:  # noqa: BLE001 - некорректный пояс не должен ломать tick
            tz_name = self._default_timezone
            zone = ZoneInfo(tz_name)

        today = business_date(now, zone)
        previous = await repository.get_daily_summary_date()
        claimed = await repository.claim_daily_summary(day=today, now=now)
        if not claimed:
            return None
        # После смены бизнес-даты подводим итог завершившегося дня;
        # при самом первом вызове — текущего дня.
        summary_date = today - timedelta(days=1) if previous is not None else today
        day_start_local = datetime(
            summary_date.year, summary_date.month, summary_date.day, tzinfo=zone
        )
        day_start = day_start_local.astimezone(UTC)
        day_end = (day_start_local + timedelta(days=1)).astimezone(UTC)
        metrics = await repository.summary_metrics(
            day_start=day_start, day_end=day_end, now=now
        )
        return DailySummary(
            business_date=summary_date,
            timezone=tz_name,
            metrics=metrics,
            db_limit_bytes=self._db_limit_bytes,
        )

    async def _send_daily_summary(
        self, summary: DailySummary, *, moment: datetime
    ) -> int:
        """Отправить сводку активным Owner/Admin; сбой одному не мешает другим."""
        messaging = self._messaging
        if messaging is None:  # pragma: no cover - вызывается только с messaging
            return 0
        translator = self._translator or get_translator()
        try:
            async with self._session_factory() as session:
                rows = await AdminUserRepository(session).list_with_roles()
        except Exception as exc:  # noqa: BLE001 - сводка не должна срывать tick
            logger.warning(
                "daily_summary_recipients_failed",
                extra={"error_type": type(exc).__name__},
            )
            return 0
        recipients = admin_recipients(rows, self._bootstrap_owner_telegram_id)
        if not recipients:
            return 0
        metrics = summary.metrics
        db_mb = metrics.db_size_bytes / (1024 * 1024)
        limit_mb = summary.db_limit_bytes / (1024 * 1024)
        day_text = summary.business_date.strftime("%d.%m.%Y")
        day_iso = summary.business_date.isoformat()
        sent = 0
        for chat_id, locale in recipients.items():
            text = translator.t(
                locale,
                "admin.daily_summary.text",
                date=day_text,
                tz=summary.timezone,
                orders=str(metrics.orders_created),
                bookings=str(metrics.active_bookings),
                failed=str(metrics.outbox_failed),
                undeliverable=str(metrics.outbox_undeliverable),
                uncertain=str(metrics.outbox_uncertain),
                db_mb=f"{db_mb:.1f}",
                limit_mb=f"{limit_mb:.0f}",
            )
            keyboard = {
                "inline_keyboard": [
                    [
                        {
                            "text": translator.t(locale, "admin.health"),
                            "callback_data": ADMIN_HEALTH_CALLBACK,
                        }
                    ]
                ]
            }
            try:
                await messaging.send_text(
                    OutboundMessage(
                        chat_id=chat_id,
                        text=text,
                        kind="text",
                        reply_markup=keyboard,
                        dedup_key=f"maintenance:daily_summary:{day_iso}:{chat_id}",
                    )
                )
                sent += 1
            except Exception as exc:  # noqa: BLE001 - сбой одному не мешает другим
                logger.warning(
                    "daily_summary_notify_failed",
                    extra={"error_type": type(exc).__name__},
                )
        return sent
