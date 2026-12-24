"""Администрирование каталога и доставки: товары, переводы, ориентир, самовывоз.

Права и активность администратора перепроверяются по БД на каждое действие.
Изменения выполняются в транзакции webhook с записью в ``admin_audit_log``.
Ориентир Nasr City — только справочная сумма для клиента: она не попадает в
итог заказа, а история хранится неактивными строками ``delivery_tariffs``.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.admins import AdminUser, BusinessSetting
from app.db.models.catalog import Product, ProductTranslation
from app.db.models.common import utc_now
from app.db.models.delivery import DeliveryTariff, DeliveryZone
from app.db.repositories.admin_users import AdminUserRepository
from app.domain.admins.permissions import Permission, has_permission
from app.domain.delivery.rules import PricingMode
from app.i18n.translator import FALLBACK_LOCALE, SUPPORTED_LOCALES

CONFIG_FORBIDDEN = "config_forbidden"
CONFIG_NOT_FOUND = "config_not_found"
CONFIG_INVALID_PRICE = "config_invalid_price"
CONFIG_INVALID_NUMBER = "config_invalid_number"
CONFIG_INVALID_RULE = "config_invalid_rule"
CONFIG_INVALID_TEXT = "config_invalid_text"
CONFIG_TRANSLATIONS_REQUIRED = "config_translations_required"

MAX_MONEY = Decimal("9999999999.99")
MAX_PACK_SIZE = 10_000
MAX_LEAD_TIME_DAYS = 365
MAX_TRANSLATION_LENGTHS: dict[str, int] = {
    "name": 255,
    "short_name": 128,
    "description": 2000,
    "unit_label": 128,
}
MAX_PICKUP_TEXT_LENGTH = 500
NASR_CITY_ZONE = "nasr_city"
PICKUP_SETTING_KEYS: tuple[str, ...] = ("pickup_address", "pickup_hours")
NUMBER_FIELDS: tuple[str, ...] = (
    "price",
    "pack_size",
    "min_qty",
    "qty_step",
    "lead_time_days",
)
FLAG_FIELDS: tuple[str, ...] = ("is_active", "same_day_ready_stock")
TRANSLATION_FIELDS: tuple[str, ...] = tuple(MAX_TRANSLATION_LENGTHS)

Clock = Callable[[], datetime]


class ConfigAdminError(ValueError):
    """Ошибка административного действия с каталогом/доставкой."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True, slots=True)
class AdminProduct:
    product: Product
    translations: dict[str, ProductTranslation]
    name: str

    @property
    def missing_locales(self) -> list[str]:
        return [code for code in SUPPORTED_LOCALES if code not in self.translations]


@dataclass(frozen=True, slots=True)
class ZoneOverview:
    zone: DeliveryZone
    estimate: Decimal | None


@dataclass(frozen=True, slots=True)
class DeliveryOverview:
    zones: list[ZoneOverview]
    pickup_address: str | None
    pickup_hours: str | None


def parse_price(raw: str) -> Decimal:
    """Неотрицательный Decimal с двумя знаками после точки (EGP)."""
    text = str(raw).strip()
    if not text:
        raise ConfigAdminError(CONFIG_INVALID_PRICE)
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ConfigAdminError(CONFIG_INVALID_PRICE) from exc
    if not value.is_finite() or value < 0 or value > MAX_MONEY:
        raise ConfigAdminError(CONFIG_INVALID_PRICE)
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise ConfigAdminError(CONFIG_INVALID_PRICE)
    try:
        return value.quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ConfigAdminError(CONFIG_INVALID_PRICE) from exc


def parse_int_field(raw: str, *, min_value: int, max_value: int) -> int:
    text = str(raw).strip()
    if not text or not text.isdigit():
        raise ConfigAdminError(CONFIG_INVALID_NUMBER)
    value = int(text)
    if value < min_value or value > max_value:
        raise ConfigAdminError(CONFIG_INVALID_NUMBER)
    return value


def validate_rule(*, pack_size: int, min_qty: int, qty_step: int) -> None:
    if pack_size <= 0 or qty_step <= 0 or min_qty <= 0:
        raise ConfigAdminError(CONFIG_INVALID_RULE)
    if qty_step % pack_size != 0 or qty_step < pack_size:
        raise ConfigAdminError(CONFIG_INVALID_RULE)
    if min_qty % qty_step != 0 or min_qty < pack_size:
        raise ConfigAdminError(CONFIG_INVALID_RULE)


def validate_translation_text(field: str, raw: str) -> str:
    if field not in MAX_TRANSLATION_LENGTHS:
        raise ConfigAdminError(CONFIG_INVALID_TEXT)
    text = (raw or "").strip()
    if not text or len(text) > MAX_TRANSLATION_LENGTHS[field]:
        raise ConfigAdminError(CONFIG_INVALID_TEXT)
    return text


def validate_pickup_text(raw: str) -> str:
    text = (raw or "").strip()
    if not text or len(text) > MAX_PICKUP_TEXT_LENGTH:
        raise ConfigAdminError(CONFIG_INVALID_TEXT)
    return text


def product_snapshot(product: Product) -> dict[str, Any]:
    return {
        "sku": product.sku,
        "price": str(product.price),
        "pack_size": product.pack_size,
        "min_qty": product.min_qty,
        "qty_step": product.qty_step,
        "lead_time_days": product.lead_time_days,
        "same_day_ready_stock": product.same_day_ready_stock,
        "is_active": product.is_active,
    }


class _ConfigActorMixin:
    session: AsyncSession

    async def _require_actor(
        self, actor_admin_id: uuid.UUID, permission: Permission
    ) -> AdminUser:
        record = await AdminUserRepository(self.session).get_with_role(actor_admin_id)
        if (
            record is None
            or not record[0].is_active
            or not has_permission(record[1].code, permission)
        ):
            raise ConfigAdminError(CONFIG_FORBIDDEN)
        return record[0]

    async def _audit(
        self,
        *,
        actor_id: uuid.UUID,
        action: str,
        entity_type: str,
        entity_id: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        request_id: str | None,
    ) -> None:
        await AdminUserRepository(self.session).add_audit(
            admin_user_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before=before,
            after=after,
            request_id=request_id,
            now=self._clock(),
        )


class CatalogAdminService(_ConfigActorMixin):
    def __init__(self, session: AsyncSession, *, clock: Clock = utc_now) -> None:
        self.session = session
        self._clock = clock

    async def _load_product(
        self, product_id: uuid.UUID, *, for_update: bool = False
    ) -> tuple[Product, dict[str, ProductTranslation]]:
        query = select(Product).where(Product.id == product_id)
        if for_update:
            query = query.with_for_update()
        product = (await self.session.execute(query)).scalar_one_or_none()
        if product is None:
            raise ConfigAdminError(CONFIG_NOT_FOUND)
        rows = (
            await self.session.execute(
                select(ProductTranslation).where(
                    ProductTranslation.product_id == product.id
                )
            )
        ).scalars().all()
        return product, {row.locale: row for row in rows}

    @staticmethod
    def _view_name(
        product: Product, translations: dict[str, ProductTranslation], locale: str
    ) -> str:
        translation = (
            translations.get(locale)
            or translations.get(FALLBACK_LOCALE)
            or next(iter(translations.values()), None)
        )
        return translation.name if translation is not None else product.sku

    @staticmethod
    def _admin_product(
        product: Product,
        translations: dict[str, ProductTranslation],
        locale: str,
    ) -> AdminProduct:
        return AdminProduct(
            product=product,
            translations=translations,
            name=CatalogAdminService._view_name(product, translations, locale),
        )

    async def list_products(
        self, *, actor_admin_id: uuid.UUID, locale: str
    ) -> list[AdminProduct]:
        await self._require_actor(actor_admin_id, Permission.CATALOG_MANAGE)
        products = list(
            (
                await self.session.execute(
                    select(Product).order_by(Product.sort_order, Product.sku)
                )
            )
            .scalars()
            .all()
        )
        return await self._with_translations(products, locale)

    async def _with_translations(
        self, products: list[Product], locale: str
    ) -> list[AdminProduct]:
        if not products:
            return []
        rows = (
            await self.session.execute(
                select(ProductTranslation).where(
                    ProductTranslation.product_id.in_([p.id for p in products])
                )
            )
        ).scalars().all()
        by_product: dict[uuid.UUID, dict[str, ProductTranslation]] = {}
        for row in rows:
            by_product.setdefault(row.product_id, {})[row.locale] = row
        return [
            self._admin_product(product, by_product.get(product.id, {}), locale)
            for product in products
        ]

    async def get_product(
        self, *, actor_admin_id: uuid.UUID, product_id: uuid.UUID, locale: str
    ) -> AdminProduct:
        await self._require_actor(actor_admin_id, Permission.CATALOG_MANAGE)
        product, translations = await self._load_product(product_id)
        return self._admin_product(product, translations, locale)

    async def update_number_field(
        self,
        *,
        actor_admin_id: uuid.UUID,
        product_id: uuid.UUID,
        field: str,
        raw: str,
        locale: str,
        request_id: str | None = None,
    ) -> AdminProduct:
        actor = await self._require_actor(actor_admin_id, Permission.CATALOG_MANAGE)
        if field not in NUMBER_FIELDS:
            raise ConfigAdminError(CONFIG_NOT_FOUND)
        product, translations = await self._load_product(product_id, for_update=True)
        if field == "price":
            value: Any = parse_price(raw)
        elif field == "pack_size":
            value = parse_int_field(raw, min_value=1, max_value=MAX_PACK_SIZE)
        elif field == "min_qty":
            value = parse_int_field(raw, min_value=1, max_value=MAX_PACK_SIZE)
        elif field == "qty_step":
            value = parse_int_field(raw, min_value=1, max_value=MAX_PACK_SIZE)
        else:
            value = parse_int_field(raw, min_value=0, max_value=MAX_LEAD_TIME_DAYS)

        candidate = {
            "pack_size": product.pack_size,
            "min_qty": product.min_qty,
            "qty_step": product.qty_step,
        }
        if field in candidate:
            candidate[field] = value
        validate_rule(**candidate)

        current = getattr(product, field)
        if current == value:
            return self._admin_product(product, translations, locale)

        before = product_snapshot(product)
        setattr(product, field, value)
        product.updated_at = self._clock()
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="catalog.product.update",
            entity_type="product",
            entity_id=str(product.id),
            before=before,
            after=product_snapshot(product),
            request_id=request_id,
        )
        return self._admin_product(product, translations, locale)

    async def set_flag(
        self,
        *,
        actor_admin_id: uuid.UUID,
        product_id: uuid.UUID,
        field: str,
        value: bool,
        locale: str,
        request_id: str | None = None,
    ) -> AdminProduct:
        actor = await self._require_actor(actor_admin_id, Permission.CATALOG_MANAGE)
        if field not in FLAG_FIELDS:
            raise ConfigAdminError(CONFIG_NOT_FOUND)
        product, translations = await self._load_product(product_id, for_update=True)
        if field == "is_active" and value:
            count = await self.session.scalar(
                select(func.count())
                .select_from(ProductTranslation)
                .where(
                    ProductTranslation.product_id == product.id,
                    ProductTranslation.locale.in_(SUPPORTED_LOCALES),
                )
            )
            if int(count or 0) != len(SUPPORTED_LOCALES):
                raise ConfigAdminError(CONFIG_TRANSLATIONS_REQUIRED)
        current = bool(getattr(product, field))
        if current == value:
            return self._admin_product(product, translations, locale)
        before = product_snapshot(product)
        setattr(product, field, value)
        product.updated_at = self._clock()
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="catalog.product.update",
            entity_type="product",
            entity_id=str(product.id),
            before=before,
            after=product_snapshot(product),
            request_id=request_id,
        )
        return self._admin_product(product, translations, locale)

    async def set_translation(
        self,
        *,
        actor_admin_id: uuid.UUID,
        product_id: uuid.UUID,
        locale_code: str,
        field: str,
        raw: str,
        locale: str,
        request_id: str | None = None,
    ) -> AdminProduct:
        actor = await self._require_actor(actor_admin_id, Permission.CATALOG_MANAGE)
        if locale_code not in SUPPORTED_LOCALES or field not in TRANSLATION_FIELDS:
            raise ConfigAdminError(CONFIG_NOT_FOUND)
        clean = validate_translation_text(field, raw)
        product, translations = await self._load_product(product_id, for_update=True)
        translation = translations.get(locale_code)
        if translation is None:
            raise ConfigAdminError(CONFIG_NOT_FOUND)
        old_value = getattr(translation, field)
        if old_value == clean:
            return self._admin_product(product, translations, locale)
        setattr(translation, field, clean)
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="catalog.translation.update",
            entity_type="product",
            entity_id=str(product.id),
            before={"locale": locale_code, "field": field, "value": old_value},
            after={"locale": locale_code, "field": field, "value": clean},
            request_id=request_id,
        )
        return self._admin_product(product, translations, locale)


class DeliveryAdminService(_ConfigActorMixin):
    def __init__(self, session: AsyncSession, *, clock: Clock = utc_now) -> None:
        self.session = session
        self._clock = clock

    async def _zone(self, code: str, *, for_update: bool = False) -> DeliveryZone:
        query = select(DeliveryZone).where(DeliveryZone.code == code)
        if for_update:
            query = query.with_for_update()
        zone = (await self.session.execute(query)).scalar_one_or_none()
        if zone is None:
            raise ConfigAdminError(CONFIG_NOT_FOUND)
        return zone

    async def _active_tariff(
        self, zone_id: uuid.UUID, *, for_update: bool = False
    ) -> DeliveryTariff | None:
        query = select(DeliveryTariff).where(
            DeliveryTariff.zone_id == zone_id,
            DeliveryTariff.is_active.is_(True),
        )
        if for_update:
            query = query.with_for_update()
        return (await self.session.execute(query)).scalars().first()

    async def _settings_values(self) -> dict[str, Any]:
        rows = (
            await self.session.execute(
                select(BusinessSetting.key, BusinessSetting.value).where(
                    BusinessSetting.key.in_(PICKUP_SETTING_KEYS)
                )
            )
        ).all()
        return {key: value for key, value in rows}

    async def overview(self, *, actor_admin_id: uuid.UUID) -> DeliveryOverview:
        await self._require_actor(actor_admin_id, Permission.DELIVERY_MANAGE)
        zones = list(
            (
                await self.session.execute(
                    select(DeliveryZone).order_by(DeliveryZone.sort_order, DeliveryZone.code)
                )
            )
            .scalars()
            .all()
        )
        zone_views: list[ZoneOverview] = []
        for zone in zones:
            estimate: Decimal | None = None
            if zone.pricing_mode is PricingMode.ESTIMATE:
                tariff = await self._active_tariff(zone.id)
                if tariff is not None and tariff.valid_from <= self._clock():
                    estimate = tariff.fee
            zone_views.append(ZoneOverview(zone=zone, estimate=estimate))
        values = await self._settings_values()
        address = values.get("pickup_address")
        hours = values.get("pickup_hours")
        clean_address = (
            address.strip() if isinstance(address, str) and address.strip() else None
        )
        clean_hours = hours.strip() if isinstance(hours, str) and hours.strip() else None
        return DeliveryOverview(
            zones=zone_views,
            pickup_address=clean_address,
            pickup_hours=clean_hours,
        )

    async def set_estimate(
        self,
        *,
        actor_admin_id: uuid.UUID,
        raw: str,
        request_id: str | None = None,
    ) -> Decimal:
        actor = await self._require_actor(actor_admin_id, Permission.DELIVERY_MANAGE)
        fee = parse_price(raw)
        zone = await self._zone(NASR_CITY_ZONE, for_update=True)
        if zone.pricing_mode is not PricingMode.ESTIMATE:
            raise ConfigAdminError(CONFIG_NOT_FOUND)
        now = self._clock()
        current = await self._active_tariff(zone.id, for_update=True)
        if current is not None and current.fee == fee:
            return current.fee
        if current is not None:
            current.is_active = False
            current.valid_to = max(now, current.valid_from)
            current.updated_by_admin_id = actor.id
            await self.session.flush()
        tariff = DeliveryTariff(
            zone_id=zone.id,
            fee=fee,
            currency="EGP",
            is_active=True,
            valid_from=now,
            valid_to=None,
            notes="Ориентир для клиента; не входит в итог заказа.",
            created_by_admin_id=actor.id,
            updated_by_admin_id=actor.id,
            created_at=now,
        )
        self.session.add(tariff)
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="delivery.estimate.update",
            entity_type="delivery_tariff",
            entity_id=str(tariff.id),
            before={
                "fee": str(current.fee) if current is not None else None,
                "zone_id": str(zone.id),
            },
            after={"fee": str(tariff.fee), "zone_id": str(zone.id)},
            request_id=request_id,
        )
        return tariff.fee

    async def set_pickup_setting(
        self,
        *,
        actor_admin_id: uuid.UUID,
        key: str,
        raw: str,
        request_id: str | None = None,
    ) -> str:
        actor = await self._require_actor(actor_admin_id, Permission.DELIVERY_MANAGE)
        if key not in PICKUP_SETTING_KEYS:
            raise ConfigAdminError(CONFIG_NOT_FOUND)
        clean = validate_pickup_text(raw)
        row = await self.session.get(BusinessSetting, key)
        old_value = row.value if row is not None else None
        if row is not None and row.value == clean:
            return clean
        now = self._clock()
        if row is None:
            self.session.add(
                BusinessSetting(
                    key=key,
                    value=clean,
                    updated_by_admin_id=actor.id,
                    updated_at=now,
                )
            )
        else:
            row.value = clean
            row.updated_by_admin_id = actor.id
            row.updated_at = now
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="delivery.setting.update",
            entity_type="business_setting",
            entity_id=key,
            before={key: old_value},
            after={key: clean},
            request_id=request_id,
        )
        return clean
