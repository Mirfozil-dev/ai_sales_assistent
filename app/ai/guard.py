"""Предохранитель и учёт AI: лимиты, пауза провайдера, журнал.

Вызывается цепочкой ``AIChain`` только вне транзакции обработчика: каждая
операция открывает собственную короткую сессию. Текст сообщения не пишется
ни в журнал, ни в ``ai_runtime_state``.

Лимиты:
- ``AI_DAILY_REQUEST_LIMIT`` / ``AI_RPM_LIMIT`` — на провайдера (атомарные
  upsert в ``ai_usage_daily`` / ``ai_usage_minute``);
- per-customer — число extract-вызовов в бизнес-день и пауза между ними
  (по журналу ``ai_interactions``, без хранения текста);
- предохранитель ``ai_runtime_state[provider].open_until``: временная ошибка
  или пустой ответ открывают короткое окно, 429 — длинное окно квоты;
- когда открыты все настроенные провайдеры, уведомление (лог и notifier)
  отправляется один раз на окно ``AI_ALERT_WINDOW_SECONDS``; дедупликация —
  строка ``ai_runtime_state['__all__'].last_notified_at``.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.base import AIRequestContext
from app.config import Settings
from app.db.models.ai import (
    AiInteraction,
    AiRuntimeState,
    AiUsageDaily,
    AiUsageMinute,
)
from app.domain.common.timeutils import business_date, utc_now

logger = logging.getLogger(__name__)

STATUS_OK = "ok"
STATUS_EMPTY = "empty"
STATUS_ERROR = "error"
STATUS_INVALID = "invalid"

ALL_PROVIDERS_KEY = "__all__"

ProviderNotifier = Callable[[tuple[str, ...]], Awaitable[None]]


class AiUsageGuard:
    """Проверяет лимиты/предохранитель до вызова и пишет метаданные после."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        *,
        clock: Callable[[], datetime] = utc_now,
        breaker_seconds: int = 60,
        rate_limit_breaker_seconds: int = 900,
        notifier: ProviderNotifier | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._daily_limit = max(1, settings.ai_daily_request_limit)
        self._rpm_limit = max(1, settings.ai_rpm_limit)
        self._customer_daily_limit = max(1, settings.ai_customer_daily_limit)
        self._customer_cooldown = timedelta(
            seconds=max(0, settings.ai_customer_cooldown_seconds)
        )
        self._alert_window = timedelta(seconds=max(1, settings.ai_alert_window_seconds))
        self._chain_version = settings.ai_provider_chain_version
        self._configured_providers = frozenset(settings.configured_ai_providers())
        self._timezone = settings.timezone or "Africa/Cairo"
        self._clock = clock
        self._breaker = timedelta(seconds=max(1, breaker_seconds))
        self._rate_limit_breaker = timedelta(seconds=max(1, rate_limit_breaker_seconds))
        self._notifier = notifier
        self._models = {
            "gemini": settings.gemini_model,
            "cloudflare": settings.cloudflare_model,
            "openrouter": settings.openrouter_model,
            "groq": settings.groq_model,
        }

    def _now(self) -> datetime:
        return self._clock()

    def _model_for(self, provider: str) -> str:
        return self._models.get(provider) or "unknown"

    def _day_start_utc(self, day: date) -> datetime:
        local = datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(self._timezone))
        return local.astimezone(UTC)

    async def _customer_allowed(
        self, session: AsyncSession, context: AIRequestContext, now: datetime
    ) -> bool:
        """Per-customer лимит extract-вызовов в день и cooldown против спама."""
        day = business_date(now, self._timezone)
        day_start = self._day_start_utc(day)
        today_count = (
            await session.execute(
                select(func.count())
                .select_from(AiInteraction)
                .where(
                    AiInteraction.customer_id == context.customer_id,
                    AiInteraction.purpose == "extract",
                    AiInteraction.created_at >= day_start,
                )
            )
        ).scalar_one()
        if int(today_count) >= self._customer_daily_limit:
            return False
        if self._customer_cooldown.total_seconds() > 0:
            last_at = (
                await session.execute(
                    select(func.max(AiInteraction.created_at)).where(
                        AiInteraction.customer_id == context.customer_id,
                        AiInteraction.purpose == "extract",
                    )
                )
            ).scalar_one_or_none()
            if last_at is not None and now - last_at < self._customer_cooldown:
                return False
        return True

    async def before(
        self, provider: str, operation: str, context: AIRequestContext
    ) -> bool:
        now = self._now()
        day = business_date(now, self._timezone)
        minute = now.replace(second=0, microsecond=0)
        async with self._session_factory() as session:
            runtime = await session.get(AiRuntimeState, provider)
            if runtime is not None and runtime.open_until is not None:
                if runtime.open_until > now:
                    await session.rollback()
                    return False
            if (
                operation == "extract"
                and not context.attempt_state.get("customer_checked")
            ):
                # Per-customer лимит/пауза проверяются один раз на сообщение:
                # fallback на следующего провайдера — часть того же запроса.
                if not await self._customer_allowed(session, context, now):
                    await session.rollback()
                    return False
                context.attempt_state["customer_checked"] = True
            daily_stmt = (
                pg_insert(AiUsageDaily)
                .values(
                    provider=provider,
                    usage_date=day,
                    requests=1,
                    input_tokens=0,
                    output_tokens=0,
                    failures=0,
                )
                .on_conflict_do_update(
                    index_elements=[AiUsageDaily.provider, AiUsageDaily.usage_date],
                    set_={"requests": AiUsageDaily.requests + 1},
                    where=AiUsageDaily.requests < self._daily_limit,
                )
                .returning(AiUsageDaily.requests)
            )
            if (await session.execute(daily_stmt)).scalar_one_or_none() is None:
                await session.rollback()
                return False
            minute_stmt = (
                pg_insert(AiUsageMinute)
                .values(provider=provider, minute_start=minute, requests=1)
                .on_conflict_do_update(
                    index_elements=[AiUsageMinute.provider, AiUsageMinute.minute_start],
                    set_={"requests": AiUsageMinute.requests + 1},
                    where=AiUsageMinute.requests < self._rpm_limit,
                )
                .returning(AiUsageMinute.requests)
            )
            if (await session.execute(minute_stmt)).scalar_one_or_none() is None:
                await session.rollback()
                return False
            await session.commit()
            return True

    async def after(
        self,
        provider: str,
        operation: str,
        context: AIRequestContext,
        *,
        model: str,
        status: str,
        latency_ms: int,
        error_code: str | None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        now = self._now()
        day = business_date(now, self._timezone)
        safe_in = input_tokens if isinstance(input_tokens, int) and input_tokens > 0 else 0
        safe_out = (
            output_tokens if isinstance(output_tokens, int) and output_tokens > 0 else 0
        )
        failures_inc = 0 if status == STATUS_OK else 1
        notify_providers: tuple[str, ...] | None = None

        async with self._session_factory() as session:
            session.add(
                AiInteraction(
                    id=uuid.uuid4(),
                    customer_id=context.customer_id,
                    conversation_id=context.conversation_id,
                    provider=provider,
                    model=model or self._model_for(provider),
                    provider_chain_version=self._chain_version,
                    purpose=operation,
                    status=status,
                    latency_ms=max(0, int(latency_ms)),
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    error_code=error_code,
                    consent_id=context.consent_id,
                    created_at=now,
                )
            )
            # Токены и счётчик ошибок дописываются к строке, созданной в before;
            # если after вызван напрямую (без before), строка создаётся с requests=0.
            await session.execute(
                pg_insert(AiUsageDaily)
                .values(
                    provider=provider,
                    usage_date=day,
                    requests=0,
                    input_tokens=safe_in,
                    output_tokens=safe_out,
                    failures=failures_inc,
                )
                .on_conflict_do_update(
                    index_elements=[AiUsageDaily.provider, AiUsageDaily.usage_date],
                    set_={
                        "failures": AiUsageDaily.failures + failures_inc,
                        "input_tokens": AiUsageDaily.input_tokens + safe_in,
                        "output_tokens": AiUsageDaily.output_tokens + safe_out,
                    },
                )
            )

            if status == STATUS_OK:
                clear = (
                    pg_insert(AiRuntimeState)
                    .values(
                        provider=provider,
                        open_until=None,
                        last_notified_at=None,
                        reason=None,
                        updated_at=now,
                    )
                    .on_conflict_do_update(
                        index_elements=[AiRuntimeState.provider],
                        set_={"open_until": None, "reason": None, "updated_at": now},
                    )
                )
                await session.execute(clear)
            elif status in {STATUS_ERROR, STATUS_EMPTY}:
                window = (
                    self._rate_limit_breaker
                    if error_code == "rate_limited"
                    else self._breaker
                )
                open_until = now + window
                reason = (error_code or status)[:255]
                state = (
                    pg_insert(AiRuntimeState)
                    .values(
                        provider=provider,
                        open_until=open_until,
                        reason=reason,
                        updated_at=now,
                    )
                    .on_conflict_do_update(
                        index_elements=[AiRuntimeState.provider],
                        set_={
                            "open_until": open_until,
                            "reason": reason,
                            "updated_at": now,
                        },
                    )
                )
                await session.execute(state)
                notify_providers = await self._maybe_mark_all_open(session, now)
            await session.commit()

        if notify_providers is not None and self._notifier is not None:
            try:
                await self._notifier(notify_providers)
            except Exception as exc:  # noqa: BLE001 - сбой уведомления не ломает бота
                logger.warning(
                    "ai_alert_notify_failed",
                    extra={"error_type": type(exc).__name__},
                )

    async def _maybe_mark_all_open(
        self, session: AsyncSession, now: datetime
    ) -> tuple[str, ...] | None:
        """Одно уведомление на окно, когда открыты все настроенные провайдеры."""
        if not self._configured_providers:
            return None
        rows = (
            await session.execute(
                select(AiRuntimeState).where(AiRuntimeState.provider != ALL_PROVIDERS_KEY)
            )
        ).scalars().all()
        active = {
            row.provider: row
            for row in rows
            if row.open_until is not None and row.open_until > now
        }
        if not self._configured_providers.issubset(active.keys()):
            return None
        marker = await session.get(AiRuntimeState, ALL_PROVIDERS_KEY)
        if (
            marker is not None
            and marker.last_notified_at is not None
            and now - marker.last_notified_at < self._alert_window
        ):
            return None
        providers = tuple(sorted(self._configured_providers))
        reasons = sorted(
            {str(active[name].reason or "error") for name in providers}
        )
        logger.warning(
            "ai_providers_unavailable",
            extra={"fields": list(providers), "reasons": reasons},
        )
        upsert = (
            pg_insert(AiRuntimeState)
            .values(
                provider=ALL_PROVIDERS_KEY,
                last_notified_at=now,
                reason="all_providers_open",
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=[AiRuntimeState.provider],
                set_={"last_notified_at": now, "updated_at": now},
            )
        )
        await session.execute(upsert)
        return providers

    async def active_open_providers(self, now: datetime | None = None) -> tuple[str, ...]:
        moment = now or self._now()
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    select(AiRuntimeState.provider).where(
                        AiRuntimeState.provider != ALL_PROVIDERS_KEY,
                        AiRuntimeState.open_until.is_not(None),
                        AiRuntimeState.open_until > moment,
                    )
                )
            ).scalars().all()
        return tuple(sorted(rows))

    async def reset(self, provider: str) -> None:
        """Сбросить предохранитель (используется тестами и админкой позже)."""
        async with self._session_factory() as session:
            await session.execute(
                update(AiRuntimeState)
                .where(AiRuntimeState.provider == provider)
                .values(open_until=None, reason=None, updated_at=self._now())
            )
            await session.commit()
