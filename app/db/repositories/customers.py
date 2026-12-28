"""Клиенты, языковые предпочтения и привязка к Telegram-чату."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.common import utc_now
from app.db.models.customers import (
    Customer,
    CustomerChannel,
    CustomerLanguagePreference,
    LanguageSource,
)


class CustomerRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, customer_id: uuid.UUID) -> Customer | None:
        return await self.session.get(Customer, customer_id)

    async def upsert_customer(
        self,
        *,
        telegram_user_id: int,
        username: str | None,
        first_name: str | None,
    ) -> Customer:
        now = utc_now()
        stmt = (
            pg_insert(Customer)
            .values(
                id=uuid.uuid4(),
                telegram_user_id=telegram_user_id,
                username=username,
                first_name=first_name,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=[Customer.telegram_user_id],
                set_={
                    "username": username,
                    "first_name": first_name,
                    "updated_at": now,
                },
            )
            .returning(Customer.id)
        )
        customer_id = (await self.session.execute(stmt)).scalar_one()
        customer = (
            await self.session.execute(
                select(Customer)
                .where(Customer.id == customer_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        return customer

    async def ensure_customer(
        self,
        *,
        telegram_user_id: int,
        first_name: str | None = None,
    ) -> Customer:
        """Найти или создать клиента, не перезаписывая существующие данные."""
        now = utc_now()
        await self.session.execute(
            pg_insert(Customer)
            .values(
                id=uuid.uuid4(),
                telegram_user_id=telegram_user_id,
                username=None,
                first_name=first_name,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=[Customer.telegram_user_id])
        )
        return (
            await self.session.execute(
                select(Customer)
                .where(Customer.telegram_user_id == telegram_user_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()

    async def upsert_channel(
        self,
        *,
        customer_id: uuid.UUID,
        channel_type: str,
        bot_id: int,
        external_chat_id: int,
        external_user_id: int,
    ) -> CustomerChannel:
        now = utc_now()
        stmt = (
            pg_insert(CustomerChannel)
            .values(
                id=uuid.uuid4(),
                customer_id=customer_id,
                channel_type=channel_type,
                bot_id=bot_id,
                external_chat_id=external_chat_id,
                external_user_id=external_user_id,
                created_at=now,
                last_seen_at=now,
            )
            .on_conflict_do_update(
                index_elements=[
                    CustomerChannel.channel_type,
                    CustomerChannel.bot_id,
                    CustomerChannel.external_chat_id,
                ],
                set_={
                    "customer_id": customer_id,
                    "external_user_id": external_user_id,
                    "last_seen_at": now,
                },
            )
            .returning(CustomerChannel.id)
        )
        channel_id = (await self.session.execute(stmt)).scalar_one()
        channel = (
            await self.session.execute(
                select(CustomerChannel)
                .where(CustomerChannel.id == channel_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        return channel

    async def get_language_code(self, customer_id: uuid.UUID) -> str | None:
        return (
            await self.session.execute(
                select(CustomerLanguagePreference.language_code).where(
                    CustomerLanguagePreference.customer_id == customer_id
                )
            )
        ).scalar_one_or_none()

    async def set_language(
        self,
        customer_id: uuid.UUID,
        language_code: str,
        *,
        source: LanguageSource,
        now: datetime | None = None,
    ) -> None:
        moment = now or utc_now()
        stmt = pg_insert(CustomerLanguagePreference).values(
            customer_id=customer_id,
            language_code=language_code,
            source=source,
            set_at=moment,
            updated_at=moment,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[CustomerLanguagePreference.customer_id],
            set_={
                "language_code": stmt.excluded.language_code,
                "source": stmt.excluded.source,
                "set_at": stmt.excluded.set_at,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        await self.session.execute(stmt)
        await self.session.execute(
            update(Customer).where(Customer.id == customer_id).values(updated_at=moment)
        )
