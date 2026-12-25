"""Сервис управления администраторами: RBAC, защита последнего owner, аудит.

Все проверки выполняются на сервере по актуальной записи ``admin_users`` и
роли из БД, а не по данным из callback. Изменения пишутся в
``admin_audit_log`` с before/after. Commit делает webhook.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.admins import AdminRole, AdminUser
from app.db.models.common import utc_now
from app.db.repositories.admin_users import AdminUserRepository
from app.domain.admins.permissions import Permission, RoleCode, has_permission

ADMIN_LANGUAGES: tuple[str, ...] = ("uz", "ru", "en", "ar")
CREATE_ROLES: tuple[str, ...] = (RoleCode.ADMIN.value, RoleCode.OPERATOR.value)
ALL_ROLES: tuple[str, ...] = (
    RoleCode.OWNER.value,
    RoleCode.ADMIN.value,
    RoleCode.OPERATOR.value,
)
MAX_NAME_LENGTH = 100
MAX_TELEGRAM_ID = 9_223_372_036_854_775_807

ADMIN_NOT_FOUND = "admin_not_found"
ADMIN_FORBIDDEN = "admin_forbidden"
ADMIN_ALREADY_EXISTS = "admin_already_exists"
ADMIN_INVALID_TELEGRAM_ID = "admin_invalid_telegram_id"
ADMIN_INVALID_NAME = "admin_invalid_name"
ADMIN_INVALID_ROLE = "admin_invalid_role"
ADMIN_INVALID_LANGUAGE = "admin_invalid_language"
ADMIN_LAST_OWNER = "admin_last_owner"

Clock = Callable[[], datetime]


class AdminError(ValueError):
    """Ошибка управления администраторами; код переводит канальный слой."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True, slots=True)
class AdminRecord:
    user: AdminUser
    role_code: str


def validate_telegram_id(raw: int) -> int:
    if isinstance(raw, bool) or raw <= 0 or raw > MAX_TELEGRAM_ID:
        raise AdminError(ADMIN_INVALID_TELEGRAM_ID)
    return raw


def validate_display_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned or len(cleaned) > MAX_NAME_LENGTH:
        raise AdminError(ADMIN_INVALID_NAME)
    return cleaned


def snapshot(user: AdminUser, role_code: str) -> dict[str, Any]:
    return {
        "telegram_user_id": user.telegram_user_id,
        "display_name": user.display_name,
        "role": role_code,
        "language_code": user.language_code,
        "is_active": user.is_active,
    }


class AdminService:
    def __init__(self, session: AsyncSession, *, clock: Clock = utc_now) -> None:
        self.session = session
        self.repo = AdminUserRepository(session)
        self._clock = clock

    async def _require_actor(self, actor_admin_id: uuid.UUID) -> AdminRecord:
        record = await self.repo.get_with_role(actor_admin_id)
        if (
            record is None
            or not record[0].is_active
            or not has_permission(record[1].code, Permission.ADMINS_MANAGE)
        ):
            raise AdminError(ADMIN_FORBIDDEN)
        return AdminRecord(user=record[0], role_code=record[1].code)

    async def _get_target(self, target_admin_id: uuid.UUID) -> AdminRecord:
        record = await self.repo.get_with_role(target_admin_id)
        if record is None:
            raise AdminError(ADMIN_NOT_FOUND)
        return AdminRecord(user=record[0], role_code=record[1].code)

    async def _audit(
        self,
        *,
        actor_id: uuid.UUID,
        action: str,
        target_id: uuid.UUID,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        request_id: str | None,
    ) -> None:
        await self.repo.add_audit(
            admin_user_id=actor_id,
            action=action,
            entity_type="admin_user",
            entity_id=str(target_id),
            before=before,
            after=after,
            request_id=request_id,
            now=self._clock(),
        )

    async def create_admin(
        self,
        *,
        actor_admin_id: uuid.UUID,
        telegram_user_id: int,
        display_name: str,
        role_code: str,
        language_code: str,
        request_id: str | None = None,
    ) -> AdminRecord:
        actor = await self._require_actor(actor_admin_id)
        validate_telegram_id(telegram_user_id)
        clean_name = validate_display_name(display_name)
        if role_code not in CREATE_ROLES:
            raise AdminError(ADMIN_INVALID_ROLE)
        if language_code not in ADMIN_LANGUAGES:
            raise AdminError(ADMIN_INVALID_LANGUAGE)

        existing = await self.repo.get_by_telegram_id(telegram_user_id)
        if existing is not None:
            raise AdminError(ADMIN_ALREADY_EXISTS)
        role: AdminRole | None = await self.repo.get_role_by_code(role_code)
        if role is None:
            raise AdminError(ADMIN_INVALID_ROLE)

        now = self._clock()
        user = AdminUser(
            telegram_user_id=telegram_user_id,
            role_id=role.id,
            display_name=clean_name,
            language_code=language_code,
            is_active=True,
            created_by_admin_id=actor.user.id,
            created_at=now,
            updated_at=now,
            deactivated_at=None,
        )
        self.session.add(user)
        await self.session.flush()
        await self._audit(
            actor_id=actor.user.id,
            action="admin.create",
            target_id=user.id,
            before=None,
            after=snapshot(user, role.code),
            request_id=request_id,
        )
        return AdminRecord(user=user, role_code=role.code)

    async def set_role(
        self,
        *,
        actor_admin_id: uuid.UUID,
        target_admin_id: uuid.UUID,
        role_code: str,
        request_id: str | None = None,
    ) -> AdminRecord:
        actor = await self._require_actor(actor_admin_id)
        target = await self._get_target(target_admin_id)
        if role_code not in ALL_ROLES:
            raise AdminError(ADMIN_INVALID_ROLE)
        if role_code == target.role_code:
            return target
        role = await self.repo.get_role_by_code(role_code)
        if role is None:
            raise AdminError(ADMIN_INVALID_ROLE)

        if target.role_code == RoleCode.OWNER.value and target.user.is_active:
            owners = await self.repo.lock_active_owner_rows()
            if len(owners) <= 1 and any(row.id == target.user.id for row in owners):
                raise AdminError(ADMIN_LAST_OWNER)

        before = snapshot(target.user, target.role_code)
        target.user.role_id = role.id
        target.user.updated_at = self._clock()
        await self.session.flush()
        await self._audit(
            actor_id=actor.user.id,
            action="admin.update_role",
            target_id=target.user.id,
            before=before,
            after=snapshot(target.user, role.code),
            request_id=request_id,
        )
        return AdminRecord(user=target.user, role_code=role.code)

    async def set_active(
        self,
        *,
        actor_admin_id: uuid.UUID,
        target_admin_id: uuid.UUID,
        active: bool,
        request_id: str | None = None,
    ) -> AdminRecord:
        actor = await self._require_actor(actor_admin_id)
        target = await self._get_target(target_admin_id)
        if target.user.is_active == active:
            return target

        if (
            not active
            and target.role_code == RoleCode.OWNER.value
            and target.user.is_active
        ):
            owners = await self.repo.lock_active_owner_rows()
            if len(owners) <= 1 and any(row.id == target.user.id for row in owners):
                raise AdminError(ADMIN_LAST_OWNER)

        now = self._clock()
        before = snapshot(target.user, target.role_code)
        target.user.is_active = active
        target.user.deactivated_at = None if active else now
        target.user.updated_at = now
        await self.session.flush()
        await self._audit(
            actor_id=actor.user.id,
            action="admin.activate" if active else "admin.deactivate",
            target_id=target.user.id,
            before=before,
            after=snapshot(target.user, target.role_code),
            request_id=request_id,
        )
        return target

    async def set_name(
        self,
        *,
        actor_admin_id: uuid.UUID,
        target_admin_id: uuid.UUID,
        display_name: str,
        request_id: str | None = None,
    ) -> AdminRecord:
        actor = await self._require_actor(actor_admin_id)
        target = await self._get_target(target_admin_id)
        clean_name = validate_display_name(display_name)
        if clean_name == target.user.display_name:
            return target

        before = snapshot(target.user, target.role_code)
        target.user.display_name = clean_name
        target.user.updated_at = self._clock()
        await self.session.flush()
        await self._audit(
            actor_id=actor.user.id,
            action="admin.update_name",
            target_id=target.user.id,
            before=before,
            after=snapshot(target.user, target.role_code),
            request_id=request_id,
        )
        return target

    async def set_language(
        self,
        *,
        actor_admin_id: uuid.UUID,
        target_admin_id: uuid.UUID,
        language_code: str,
        request_id: str | None = None,
    ) -> AdminRecord:
        actor = await self._require_actor(actor_admin_id)
        target = await self._get_target(target_admin_id)
        if language_code not in ADMIN_LANGUAGES:
            raise AdminError(ADMIN_INVALID_LANGUAGE)
        if language_code == target.user.language_code:
            return target

        before = snapshot(target.user, target.role_code)
        target.user.language_code = language_code
        target.user.updated_at = self._clock()
        await self.session.flush()
        await self._audit(
            actor_id=actor.user.id,
            action="admin.update_language",
            target_id=target.user.id,
            before=before,
            after=snapshot(target.user, target.role_code),
            request_id=request_id,
        )
        return target

    async def set_own_language(
        self,
        *,
        actor_admin_id: uuid.UUID,
        language_code: str,
        request_id: str | None = None,
    ) -> AdminRecord:
        """Сменить язык интерфейса самому администратору (любая активная роль).

        В отличие от ``set_language`` (управление администраторами, только
        Owner), доступно любому активному администратору: Admin/Operator
        тоже могут переключить свой интерфейс, например на узбекский.
        """
        record = await self.repo.get_with_role(actor_admin_id)
        if record is None or not record[0].is_active:
            raise AdminError(ADMIN_FORBIDDEN)
        actor = AdminRecord(user=record[0], role_code=record[1].code)
        if language_code not in ADMIN_LANGUAGES:
            raise AdminError(ADMIN_INVALID_LANGUAGE)
        if language_code == actor.user.language_code:
            return actor

        before = snapshot(actor.user, actor.role_code)
        actor.user.language_code = language_code
        actor.user.updated_at = self._clock()
        await self.session.flush()
        await self._audit(
            actor_id=actor.user.id,
            action="admin.update_language",
            target_id=actor.user.id,
            before=before,
            after=snapshot(actor.user, actor.role_code),
            request_id=request_id,
        )
        return actor
