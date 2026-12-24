"""Репозиторий каталога: активные товары, переводы и правила продажи."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.catalog import Product, ProductTranslation
from app.domain.catalog.rules import ProductRule
from app.i18n.translator import FALLBACK_LOCALE, SUPPORTED_LOCALES


@dataclass(frozen=True, slots=True)
class ProductView:
    """Товар с переводом для запрошенной локали и правилами из БД."""

    id: uuid.UUID
    sku: str
    price: Decimal
    pack_size: int
    min_qty: int
    qty_step: int
    lead_time_days: int
    same_day_ready_stock: bool
    is_active: bool
    sort_order: int
    name: str
    short_name: str
    description: str
    unit_label: str
    has_all_translations: bool

    @property
    def rule(self) -> ProductRule:
        return ProductRule(
            sku=self.sku,
            price=self.price,
            pack_size=self.pack_size,
            min_qty=self.min_qty,
            qty_step=self.qty_step,
            lead_time_days=self.lead_time_days,
            same_day_ready_stock=self.same_day_ready_stock,
            is_active=self.is_active,
        )


class ProductRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _load_views(
        self,
        products: list[Product],
        locale: str,
    ) -> list[ProductView]:
        if not products:
            return []
        product_ids = [product.id for product in products]
        rows = (
            await self.session.execute(
                select(ProductTranslation).where(
                    ProductTranslation.product_id.in_(product_ids)
                )
            )
        ).scalars().all()
        by_product: dict[uuid.UUID, dict[str, ProductTranslation]] = {}
        for row in rows:
            by_product.setdefault(row.product_id, {})[row.locale] = row

        views: list[ProductView] = []
        for product in products:
            translations = by_product.get(product.id, {})
            translation = (
                translations.get(locale)
                or translations.get(FALLBACK_LOCALE)
                or next(iter(translations.values()), None)
            )
            if translation is None:
                continue
            views.append(
                ProductView(
                    id=product.id,
                    sku=product.sku,
                    price=product.price,
                    pack_size=product.pack_size,
                    min_qty=product.min_qty,
                    qty_step=product.qty_step,
                    lead_time_days=product.lead_time_days,
                    same_day_ready_stock=product.same_day_ready_stock,
                    is_active=product.is_active,
                    sort_order=product.sort_order,
                    name=translation.name,
                    short_name=translation.short_name,
                    description=translation.description,
                    unit_label=translation.unit_label,
                    has_all_translations=all(
                        code in translations for code in SUPPORTED_LOCALES
                    ),
                )
            )
        return views

    async def list_active(self, locale: str) -> list[ProductView]:
        products = list(
            (
                await self.session.execute(
                    select(Product)
                    .where(Product.is_active.is_(True))
                    .order_by(Product.sort_order, Product.sku)
                )
            )
            .scalars()
            .all()
        )
        views = await self._load_views(products, locale)
        return [view for view in views if view.has_all_translations]

    async def list_by_ids(
        self,
        product_ids: Iterable[uuid.UUID],
        locale: str,
    ) -> dict[uuid.UUID, ProductView]:
        ids = list(dict.fromkeys(product_ids))
        if not ids:
            return {}
        products = list(
            (await self.session.execute(select(Product).where(Product.id.in_(ids))))
            .scalars()
            .all()
        )
        views = await self._load_views(products, locale)
        return {view.id: view for view in views}

    async def get_by_id(
        self, product_id: uuid.UUID, locale: str
    ) -> ProductView | None:
        product = await self.session.get(Product, product_id)
        if product is None:
            return None
        views = await self._load_views([product], locale)
        return views[0] if views else None

    async def get_by_sku(self, sku: str, locale: str) -> ProductView | None:
        product = (
            await self.session.execute(select(Product).where(Product.sku == sku))
        ).scalar_one_or_none()
        if product is None:
            return None
        views = await self._load_views([product], locale)
        return views[0] if views else None
