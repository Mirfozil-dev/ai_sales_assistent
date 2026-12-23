"""Короткие непрозрачные callback-токены для inline-кнопок.

``callback_data`` = ``'t:' + token`` (≤ 64 байт). Токен привязан к диалогу,
клиенту, действию и сроку; критичные действия одноразовые.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.common import utc_now
from app.db.models.conversations import CallbackToken

TOKEN_BYTES = 12  # token_urlsafe(12) → 16 символов
TOKEN_MAX_LENGTH = 16


@dataclass(frozen=True, slots=True)
class ConsumedToken:
    token: str
    conversation_id: uuid.UUID
    customer_id: uuid.UUID
    action: str
    payload: dict[str, Any]


class CallbackTokenRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        conversation_id: uuid.UUID,
        customer_id: uuid.UUID,
        action: str,
        payload: dict[str, Any] | None = None,
        ttl_seconds: int,
        single_use: bool = True,
        now: datetime | None = None,
    ) -> CallbackToken:
        moment = now or utc_now()
        expires_at = moment + timedelta(seconds=ttl_seconds)
        last_error: IntegrityError | None = None
        for _ in range(5):
            token = secrets.token_urlsafe(TOKEN_BYTES)
            assert len(token) <= TOKEN_MAX_LENGTH
            try:
                async with self.session.begin_nested():
                    record = CallbackToken(
                        token=token,
                        conversation_id=conversation_id,
                        customer_id=customer_id,
                        action=action,
                        payload=payload or {},
                        single_use=single_use,
                        expires_at=expires_at,
                        created_at=moment,
                    )
                    self.session.add(record)
                    await self.session.flush()
                return record
            except IntegrityError as exc:  # коллизия токена — пробуем ещё раз
                last_error = exc
        raise RuntimeError("Не удалось сгенерировать уникальный callback-токен") from last_error

    async def find_valid(
        self,
        token: str,
        *,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        action: str | None = None,
        now: datetime | None = None,
    ) -> CallbackToken | None:
        """Найти действующий токен без его использования (для проверки действия)."""
        moment = now or utc_now()
        stmt = select(CallbackToken).where(
            CallbackToken.token == token,
            CallbackToken.customer_id == customer_id,
            CallbackToken.conversation_id == conversation_id,
            CallbackToken.expires_at > moment,
            or_(CallbackToken.single_use.is_(False), CallbackToken.consumed_at.is_(None)),
        )
        if action is not None:
            stmt = stmt.where(CallbackToken.action == action)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def consume(
        self,
        token: str,
        *,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        action: str | None = None,
        now: datetime | None = None,
    ) -> ConsumedToken | None:
        """Атомарно проверить и погасить токен; None — недействителен/устарел/чужой."""
        moment = now or utc_now()
        conditions = [
            CallbackToken.token == token,
            CallbackToken.customer_id == customer_id,
            CallbackToken.conversation_id == conversation_id,
            CallbackToken.expires_at > moment,
            or_(CallbackToken.single_use.is_(False), CallbackToken.consumed_at.is_(None)),
        ]
        if action is not None:
            conditions.append(CallbackToken.action == action)
        row = (
            await self.session.execute(
                update(CallbackToken)
                .where(*conditions)
                .values(
                    consumed_at=case(
                        (CallbackToken.single_use.is_(True), moment),
                        else_=CallbackToken.consumed_at,
                    )
                )
                .returning(
                    CallbackToken.token,
                    CallbackToken.conversation_id,
                    CallbackToken.customer_id,
                    CallbackToken.action,
                    CallbackToken.payload,
                )
            )
        ).one_or_none()
        if row is None:
            return None
        return ConsumedToken(
            token=row.token,
            conversation_id=row.conversation_id,
            customer_id=row.customer_id,
            action=row.action,
            payload=dict(row.payload or {}),
        )
