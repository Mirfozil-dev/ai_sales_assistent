"""allow delivery draft without coordinates

Revision ID: ee52f66fa5b9
Revises: 20fc1bac0a9a
Create Date: 2026-12-23 15:09:06.484626
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "ee52f66fa5b9"
down_revision: str | None = "20fc1bac0a9a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_EXPRESSION = (
    "fulfillment_type IS DISTINCT FROM 'delivery' OR ("
    "delivery_zone_id IS NOT NULL AND delivery_zone_name IS NOT NULL "
    "AND delivery_pricing_status IS NOT NULL "
    "AND (status IN ('draft','expired') "
    "OR (delivery_lat IS NOT NULL AND delivery_lng IS NOT NULL)))"
)
_OLD_EXPRESSION = (
    "fulfillment_type IS DISTINCT FROM 'delivery' OR ("
    "delivery_zone_id IS NOT NULL AND delivery_zone_name IS NOT NULL "
    "AND delivery_lat IS NOT NULL AND delivery_lng IS NOT NULL "
    "AND delivery_pricing_status IS NOT NULL)"
)


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_orders_delivery_fields_required"), "orders", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_orders_delivery_fields_required"),
        "orders",
        _NEW_EXPRESSION,
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_orders_delivery_fields_required"), "orders", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_orders_delivery_fields_required"),
        "orders",
        _OLD_EXPRESSION,
    )
