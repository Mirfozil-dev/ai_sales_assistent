"""Репозиторий зон доставки и активного ориентира (не финальной цены)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.common import utc_now
from app.db.models.delivery import DeliveryTariff, DeliveryZone


class DeliveryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_zone(self, zone_id: uuid.UUID) -> DeliveryZone | None:
        return await self.session.get(DeliveryZone, zone_id)

    async def get_active_zone(self, code: str) -> DeliveryZone | None:
        return (
            await self.session.execute(
                select(DeliveryZone).where(
                    DeliveryZone.code == code,
                    DeliveryZone.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()

    async def get_active_estimate(
        self,
        zone_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> Decimal | None:
        """Вернуть ``Decimal`` активного ориентира или ``None``."""
        moment = now or utc_now()
        tariff = (
            await self.session.execute(
                select(DeliveryTariff)
                .where(
                    DeliveryTariff.zone_id == zone_id,
                    DeliveryTariff.is_active.is_(True),
                    DeliveryTariff.valid_from <= moment,
                    or_(
                        DeliveryTariff.valid_to.is_(None),
                        DeliveryTariff.valid_to >= moment,
                    ),
                )
                .order_by(DeliveryTariff.valid_from.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return tariff.fee if tariff is not None else None
