"""Идемпотентная регистрация входящих update и lease обработки.

Сценарии для ``telegram_updates``:
- новый ``update_id``/``dedup_key`` → ``processing`` с lease;
- уже ``done`` → дубль, не обрабатываем;
- ``processing`` с живым lease → дубль, не обрабатываем;
- ``failed`` или истёкший lease → новая попытка (``attempts += 1``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import case, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.common import utc_now
from app.db.models.conversations import TelegramUpdate, TelegramUpdateStatus

MAX_ERROR_LENGTH = 255


@dataclass(frozen=True, slots=True)
class UpdateClaim:
    acquired: bool
    update_id: int
    attempts: int
    reason: str | None = None


class TelegramUpdateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def claim(
        self,
        update_id: int,
        dedup_key: str,
        *,
        lease_seconds: int,
        now: datetime | None = None,
    ) -> UpdateClaim:
        """Атомарно занять update для обработки или вернуть признак дубля."""
        moment = now or utc_now()
        lease_until = moment + timedelta(seconds=lease_seconds)

        inserted_id = (
            await self.session.execute(
                pg_insert(TelegramUpdate)
                .values(
                    update_id=update_id,
                    dedup_key=dedup_key,
                    status=TelegramUpdateStatus.PROCESSING,
                    attempts=1,
                    lease_until=lease_until,
                    received_at=moment,
                )
                .on_conflict_do_nothing()
                .returning(TelegramUpdate.update_id)
            )
        ).scalar_one_or_none()
        if inserted_id is not None:
            return UpdateClaim(acquired=True, update_id=inserted_id, attempts=1)

        existing = (
            await self.session.execute(
                select(TelegramUpdate)
                .where(
                    or_(
                        TelegramUpdate.update_id == update_id,
                        TelegramUpdate.dedup_key == dedup_key,
                    )
                )
                .order_by(
                    case((TelegramUpdate.update_id == update_id, 0), else_=1),
                    TelegramUpdate.update_id,
                )
                .limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if existing is None:  # pragma: no cover - гонка с откатом чужой транзакции
            return UpdateClaim(acquired=False, update_id=update_id, attempts=0, reason="conflict")

        if existing.status is TelegramUpdateStatus.DONE:
            return UpdateClaim(
                acquired=False,
                update_id=existing.update_id,
                attempts=existing.attempts,
                reason="done",
            )
        if (
            existing.status is TelegramUpdateStatus.PROCESSING
            and existing.lease_until is not None
            and existing.lease_until > moment
        ):
            return UpdateClaim(
                acquired=False,
                update_id=existing.update_id,
                attempts=existing.attempts,
                reason="in_progress",
            )

        existing.status = TelegramUpdateStatus.PROCESSING
        existing.attempts += 1
        existing.lease_until = lease_until
        existing.last_error = None
        existing.processed_at = None
        await self.session.flush()
        return UpdateClaim(
            acquired=True,
            update_id=existing.update_id,
            attempts=existing.attempts,
            reason="retry",
        )

    async def mark_done(
        self, update_id: int, *, now: datetime | None = None
    ) -> None:
        moment = now or utc_now()
        await self.session.execute(
            update(TelegramUpdate)
            .where(TelegramUpdate.update_id == update_id)
            .values(
                status=TelegramUpdateStatus.DONE,
                processed_at=moment,
                lease_until=None,
                last_error=None,
            )
        )

    async def mark_failed(self, update_id: int, error_code: str) -> None:
        """Пометить неудачную попытку. Пишем только код ошибки, без текстов и секретов."""
        await self.session.execute(
            update(TelegramUpdate)
            .where(TelegramUpdate.update_id == update_id)
            .values(
                status=TelegramUpdateStatus.FAILED,
                lease_until=None,
                last_error=error_code[:MAX_ERROR_LENGTH],
            )
        )
