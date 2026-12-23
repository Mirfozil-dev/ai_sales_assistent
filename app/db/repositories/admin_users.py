"""Администраторы и bootstrap Owner из BOOTSTRAP_OWNER_TELEGRAM_ID."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.admins import AdminRole, AdminUser
from app.db.models.common import utc_now


class AdminUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_telegram_id(self, telegram_user_id: int) -> AdminUser | None:
        return (
            await self.session.execute(
                select(AdminUser).where(AdminUser.telegram_user_id == telegram_user_id)
            )
        ).scalar_one_or_none()

    async def get_role_by_code(self, code: str) -> AdminRole | None:
        return (
            await self.session.execute(select(AdminRole).where(AdminRole.code == code))
        ).scalar_one_or_none()

    async def ensure_bootstrap_owner(
        self,
        telegram_user_id: int,
        *,
        display_name: str = "Owner",
        language_code: str = "ru",
    ) -> AdminUser | None:
        """Создать первого Owner, если его ещё нет; существующего не меняем.

        ``telegram_user_id <= 0`` — заглушка локальной разработки, bootstrap не выполняется.
        """
        if telegram_user_id <= 0:
            return None
        existing = await self.get_by_telegram_id(telegram_user_id)
        if existing is not None:
            return existing

        owner_role = await self.get_role_by_code("owner")
        if owner_role is None:
            raise RuntimeError("Роль owner не засеяна в admin_roles")

        now = utc_now()
        await self.session.execute(
            pg_insert(AdminUser)
            .values(
                id=uuid.uuid4(),
                telegram_user_id=telegram_user_id,
                role_id=owner_role.id,
                display_name=display_name[:255],
                language_code=language_code,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=[AdminUser.telegram_user_id])
        )
        return await self.get_by_telegram_id(telegram_user_id)
