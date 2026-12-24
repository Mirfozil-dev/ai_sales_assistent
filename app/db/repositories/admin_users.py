"""Администраторы, роли и журнал административных действий."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.admins import AdminAuditLog, AdminRole, AdminUser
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

    async def get_by_id(self, admin_id: uuid.UUID) -> AdminUser | None:
        return await self.session.get(
            AdminUser, admin_id, populate_existing=True
        )

    async def get_role_by_code(self, code: str) -> AdminRole | None:
        return (
            await self.session.execute(select(AdminRole).where(AdminRole.code == code))
        ).scalar_one_or_none()

    async def get_with_role(
        self, admin_id: uuid.UUID
    ) -> tuple[AdminUser, AdminRole] | None:
        row = (
            await self.session.execute(
                select(AdminUser, AdminRole)
                .join(AdminRole, AdminRole.id == AdminUser.role_id)
                .where(AdminUser.id == admin_id)
                .execution_options(populate_existing=True)
            )
        ).one_or_none()
        return (row[0], row[1]) if row is not None else None

    async def get_with_role_by_telegram_id(
        self, telegram_user_id: int, *, active_only: bool = False
    ) -> tuple[AdminUser, AdminRole] | None:
        stmt = (
            select(AdminUser, AdminRole)
            .join(AdminRole, AdminRole.id == AdminUser.role_id)
            .where(AdminUser.telegram_user_id == telegram_user_id)
        )
        if active_only:
            stmt = stmt.where(AdminUser.is_active.is_(True))
        row = (
            await self.session.execute(
                stmt.execution_options(populate_existing=True)
            )
        ).one_or_none()
        return (row[0], row[1]) if row is not None else None

    async def list_with_roles(self) -> list[tuple[AdminUser, AdminRole]]:
        rows = (
            await self.session.execute(
                select(AdminUser, AdminRole)
                .join(AdminRole, AdminRole.id == AdminUser.role_id)
                .order_by(AdminUser.created_at, AdminUser.id)
            )
        ).all()
        return [(row[0], row[1]) for row in rows]

    async def lock_active_owner_rows(self) -> list[AdminUser]:
        """Заблокировать активных owner-ов для проверки «последний owner»."""
        return list(
            (
                await self.session.execute(
                    select(AdminUser)
                    .join(AdminRole, AdminRole.id == AdminUser.role_id)
                    .where(
                        AdminRole.code == "owner",
                        AdminUser.is_active.is_(True),
                    )
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            )
            .scalars()
            .all()
        )

    async def add_audit(
        self,
        *,
        admin_user_id: uuid.UUID | None,
        action: str,
        entity_type: str,
        entity_id: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        request_id: str | None = None,
        now=None,
    ) -> AdminAuditLog:
        entry = AdminAuditLog(
            admin_user_id=admin_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before=before,
            after=after,
            request_id=request_id,
            created_at=now or utc_now(),
        )
        self.session.add(entry)
        await self.session.flush()
        return entry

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
