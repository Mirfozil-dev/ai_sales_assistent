"""Состояние системы для раздела ``/admin`` → «Состояние системы».

Только чтение: сервис собирает снимок для владельца/администратора
(право ``settings.manage``) — активные AI-провайдеры, остаток дневного
бюджета, открытые предохранители, последние ошибки AI без текста,
ошибки outbox, размер БД, активные брони, заказы за бизнес-сутки и
переключатель ``orders_paused``. Секреты провайдеров и тексты сообщений
в снимок не попадают.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.guard import ALL_PROVIDERS_KEY, STATUS_OK
from app.config import Settings
from app.db.models.ai import AiInteraction, AiRuntimeState, AiUsageDaily
from app.db.models.common import utc_now
from app.db.models.conversations import OutboundMessage, OutboundStatus
from app.db.models.ordering import Order
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.settings import BusinessSettingsRepository
from app.domain.admins.permissions import Permission, has_permission
from app.domain.common.timeutils import business_date
from app.domain.ordering.statuses import RESERVING_ORDER_STATUSES

HEALTH_FORBIDDEN = "health_forbidden"

# Бесплатный лимит Neon Free по хранилищу — 1 ГБ; показываем заполнение от него.
NEON_STORAGE_LIMIT_BYTES = 1024 * 1024 * 1024
RECENT_AI_ERRORS_LIMIT = 5

Clock = Callable[[], datetime]


class HealthAdminError(ValueError):
    """Ошибка доступа к разделу состояния системы."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True, slots=True)
class HealthConfig:
    """Несекретные параметры AI/лимитов из ``Settings`` для снимка здоровья."""

    timezone: str = "Africa/Cairo"
    ai_enabled: bool = True
    provider_chain: tuple[str, ...] = ("gemini", "cloudflare", "openrouter")
    configured_providers: tuple[str, ...] = ()
    provider_chain_version: str = "v2"
    ai_daily_request_limit: int = 60
    ai_rpm_limit: int = 8
    ai_total_timeout_ms: int = 7000
    ai_customer_daily_limit: int = 20
    ai_customer_cooldown_seconds: int = 3
    ai_alert_window_seconds: int = 900

    @classmethod
    def from_settings(cls, settings: Settings) -> HealthConfig:
        return cls(
            timezone=settings.timezone or "Africa/Cairo",
            ai_enabled=settings.ai_enabled,
            provider_chain=settings.ai_providers,
            configured_providers=settings.configured_ai_providers(),
            provider_chain_version=settings.ai_provider_chain_version,
            ai_daily_request_limit=max(1, settings.ai_daily_request_limit),
            ai_rpm_limit=max(1, settings.ai_rpm_limit),
            ai_total_timeout_ms=max(1, settings.ai_total_timeout_ms),
            ai_customer_daily_limit=max(1, settings.ai_customer_daily_limit),
            ai_customer_cooldown_seconds=max(0, settings.ai_customer_cooldown_seconds),
            ai_alert_window_seconds=max(1, settings.ai_alert_window_seconds),
        )


@dataclass(frozen=True, slots=True)
class ProviderHealth:
    provider: str
    configured: bool
    active: bool
    requests: int
    failures: int
    daily_limit: int
    remaining: int


@dataclass(frozen=True, slots=True)
class OpenBreaker:
    provider: str
    open_until: datetime
    reason: str | None


@dataclass(frozen=True, slots=True)
class AiErrorView:
    provider: str
    model: str
    status: str
    error_code: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class HealthSnapshot:
    generated_at: datetime
    timezone: str
    orders_paused: bool
    active_bookings: int
    orders_today: int
    db_size_bytes: int
    db_limit_bytes: int
    outbox_failed: int
    outbox_undeliverable: int
    outbox_uncertain: int
    ai_enabled: bool
    chain_version: str
    ai_rpm_limit: int
    ai_total_timeout_ms: int
    ai_customer_daily_limit: int
    ai_customer_cooldown_seconds: int
    ai_alert_window_seconds: int
    active_providers: tuple[str, ...]
    providers: tuple[ProviderHealth, ...]
    open_breakers: tuple[OpenBreaker, ...]
    recent_errors: tuple[AiErrorView, ...]


class HealthAdminService:
    """Снимок состояния системы; права перепроверяются по БД на каждый вызов."""

    def __init__(
        self,
        session: AsyncSession,
        config: HealthConfig | None = None,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self.session = session
        self._config = config or HealthConfig()
        self._clock = clock

    async def _require_actor(self, actor_admin_id: uuid.UUID) -> None:
        record = await AdminUserRepository(self.session).get_with_role(actor_admin_id)
        if (
            record is None
            or not record[0].is_active
            or not has_permission(record[1].code, Permission.SETTINGS_MANAGE)
        ):
            raise HealthAdminError(HEALTH_FORBIDDEN)

    async def snapshot(self, *, actor_admin_id: uuid.UUID) -> HealthSnapshot:
        await self._require_actor(actor_admin_id)
        now = self._clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)

        flow = await BusinessSettingsRepository(self.session).get_flow_settings()
        tz_name = flow.timezone or self._config.timezone or "Africa/Cairo"
        zone = ZoneInfo(tz_name)
        day = business_date(now, zone)
        day_start_local = datetime(day.year, day.month, day.day, tzinfo=zone)
        day_start = day_start_local.astimezone(UTC)
        day_end = (day_start_local + timedelta(days=1)).astimezone(UTC)

        usage_rows = (
            await self.session.execute(
                select(AiUsageDaily).where(AiUsageDaily.usage_date == day)
            )
        ).scalars().all()
        usage_by_provider = {row.provider: row for row in usage_rows}

        runtime_rows = (
            await self.session.execute(
                select(AiRuntimeState)
                .where(
                    AiRuntimeState.provider != ALL_PROVIDERS_KEY,
                    AiRuntimeState.open_until.is_not(None),
                    AiRuntimeState.open_until > now,
                )
                .order_by(AiRuntimeState.provider)
                .execution_options(populate_existing=True)
            )
        ).scalars().all()
        open_breakers = tuple(
            OpenBreaker(
                provider=row.provider,
                open_until=row.open_until,
                reason=row.reason,
            )
            for row in runtime_rows
            if row.open_until is not None
        )

        configured = frozenset(self._config.configured_providers)
        limit = max(1, self._config.ai_daily_request_limit)
        providers: list[ProviderHealth] = []
        for provider in self._config.provider_chain:
            usage = usage_by_provider.get(provider)
            requests = int(usage.requests) if usage is not None else 0
            failures = int(usage.failures) if usage is not None else 0
            is_configured = provider in configured
            providers.append(
                ProviderHealth(
                    provider=provider,
                    configured=is_configured,
                    active=self._config.ai_enabled and is_configured,
                    requests=requests,
                    failures=failures,
                    daily_limit=limit,
                    remaining=max(0, limit - requests),
                )
            )
        active_providers = (
            tuple(item.provider for item in providers if item.active)
            if self._config.ai_enabled
            else ()
        )

        error_rows = (
            await self.session.execute(
                select(AiInteraction)
                .where(
                    (AiInteraction.status != STATUS_OK)
                    | (AiInteraction.error_code.is_not(None))
                )
                .order_by(AiInteraction.created_at.desc(), AiInteraction.id.desc())
                .limit(RECENT_AI_ERRORS_LIMIT)
            )
        ).scalars().all()
        recent_errors = tuple(
            AiErrorView(
                provider=row.provider,
                model=row.model,
                status=row.status,
                error_code=row.error_code,
                created_at=row.created_at,
            )
            for row in error_rows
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
        )
        orders_today = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Order)
                    .where(Order.created_at >= day_start, Order.created_at < day_end)
                )
            ).scalar_one()
        )

        return HealthSnapshot(
            generated_at=now,
            timezone=tz_name,
            orders_paused=flow.orders_paused,
            active_bookings=active_bookings,
            orders_today=orders_today,
            db_size_bytes=db_size_bytes,
            db_limit_bytes=NEON_STORAGE_LIMIT_BYTES,
            outbox_failed=outbox_counts.get(OutboundStatus.FAILED, 0),
            outbox_undeliverable=outbox_counts.get(OutboundStatus.UNDELIVERABLE, 0),
            outbox_uncertain=outbox_counts.get(OutboundStatus.UNCERTAIN, 0),
            ai_enabled=self._config.ai_enabled,
            chain_version=self._config.provider_chain_version,
            ai_rpm_limit=self._config.ai_rpm_limit,
            ai_total_timeout_ms=self._config.ai_total_timeout_ms,
            ai_customer_daily_limit=self._config.ai_customer_daily_limit,
            ai_customer_cooldown_seconds=max(
                0, self._config.ai_customer_cooldown_seconds
            ),
            ai_alert_window_seconds=self._config.ai_alert_window_seconds,
            active_providers=active_providers,
            providers=tuple(providers),
            open_breakers=open_breakers,
            recent_errors=recent_errors,
        )


__all__ = [
    "AiErrorView",
    "HEALTH_FORBIDDEN",
    "HealthAdminError",
    "HealthAdminService",
    "HealthConfig",
    "HealthSnapshot",
    "NEON_STORAGE_LIMIT_BYTES",
    "OpenBreaker",
    "ProviderHealth",
    "RECENT_AI_ERRORS_LIMIT",
]
