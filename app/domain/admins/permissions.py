"""RBAC: коды прав и матрица ролей (owner / admin / operator).

Права проверяются на каждое действие по ``admin_users`` и роли из БД;
меню — только отображение.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType


class Permission(StrEnum):
    ORDERS_VIEW_ALL = "orders.view_all"
    ORDERS_VIEW_ASSIGNED = "orders.view_assigned"
    ORDERS_REVIEW = "orders.review"
    ORDERS_OVERRIDE_DELIVERY = "orders.override_delivery"
    ORDERS_UPDATE_STATUS = "orders.update_status"
    ORDERS_MARK_PAID = "orders.mark_paid"
    ORDERS_REFUND = "orders.refund"
    ORDERS_CANCEL = "orders.cancel"
    ORDERS_ASSIGN = "orders.assign"
    SUPPORT_HANDLE = "support.handle"
    CATALOG_MANAGE = "catalog.manage"
    DELIVERY_MANAGE = "delivery.manage"
    CALENDAR_MANAGE = "calendar.manage"
    READY_STOCK_MANAGE = "ready_stock.manage"
    KNOWLEDGE_MANAGE = "knowledge.manage"
    ADMINS_MANAGE = "admins.manage"
    AUDIT_VIEW = "audit.view"
    SETTINGS_MANAGE = "settings.manage"


class RoleCode(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    OPERATOR = "operator"


ALL_PERMISSIONS: frozenset[Permission] = frozenset(Permission)

# Owner — все права.
_OWNER: frozenset[Permission] = ALL_PERMISSIONS

# Admin — всё, кроме управления администраторами.
_ADMIN: frozenset[Permission] = ALL_PERMISSIONS - {Permission.ADMINS_MANAGE}

# Operator — только назначенные заказы/обращения и их статусы подготовки/выдачи.
# Просмотр аудита «только свои действия по назначенным сущностям» реализуется
# выборкой с фильтром, а не общим правом audit.view.
_OPERATOR: frozenset[Permission] = frozenset(
    {
        Permission.ORDERS_VIEW_ASSIGNED,
        Permission.ORDERS_UPDATE_STATUS,
        Permission.SUPPORT_HANDLE,
    }
)

ROLE_PERMISSIONS: Mapping[RoleCode, frozenset[Permission]] = MappingProxyType(
    {
        RoleCode.OWNER: _OWNER,
        RoleCode.ADMIN: _ADMIN,
        RoleCode.OPERATOR: _OPERATOR,
    }
)


def permissions_for(role: RoleCode | str) -> frozenset[Permission]:
    """Набор прав для роли; неизвестная роль не получает ничего."""
    try:
        return ROLE_PERMISSIONS[RoleCode(role)]
    except ValueError:
        return frozenset()


def has_permission(role: RoleCode | str, permission: Permission | str) -> bool:
    try:
        return Permission(permission) in permissions_for(role)
    except ValueError:
        return False


def can_manage_admins(role: RoleCode | str) -> bool:
    return has_permission(role, Permission.ADMINS_MANAGE)
