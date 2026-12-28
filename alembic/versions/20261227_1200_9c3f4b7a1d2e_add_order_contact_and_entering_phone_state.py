"""add order contact fields and entering_phone flow state

Revision ID: 9c3f4b7a1d2e
Revises: 4f8b2c1d9e7a
Create Date: 2026-12-27 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "9c3f4b7a1d2e"
down_revision: str | None = "4f8b2c1d9e7a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_FLOW_STATES = (
    "'language','idle','browsing','cart','choosing_date','choosing_fulfillment',"
    "'entering_location','reviewing_draft','awaiting_admin_approval',"
    "'awaiting_customer_acceptance','support'"
)
_NEW_FLOW_STATES = (
    "'language','idle','browsing','cart','choosing_date','choosing_fulfillment',"
    "'entering_location','entering_phone','reviewing_draft','awaiting_admin_approval',"
    "'awaiting_customer_acceptance','support'"
)


def upgrade() -> None:
    op.add_column(
        "orders",
        sa.Column("contact_phone", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("contact_telegram_user_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("contact_telegram_username", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("contact_telegram_first_name", sa.String(length=255), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_orders_contact_phone_length"),
        "orders",
        "contact_phone IS NULL OR length(contact_phone) BETWEEN 7 AND 16",
    )
    op.drop_constraint(
        op.f("ck_conversations_flow_state"), "conversations", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_conversations_flow_state"),
        "conversations",
        f"flow_state IN ({_NEW_FLOW_STATES})",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_conversations_flow_state"), "conversations", type_="check"
    )
    # Перед возвратом старого CHECK переводим диалоги на шаге телефона в
    # нейтральное состояние, чтобы миграция не падала на существующих строках.
    op.execute(
        "UPDATE conversations SET flow_state = 'cart' "
        "WHERE flow_state = 'entering_phone'"
    )
    op.create_check_constraint(
        op.f("ck_conversations_flow_state"),
        "conversations",
        f"flow_state IN ({_OLD_FLOW_STATES})",
    )
    op.drop_constraint(
        op.f("ck_orders_contact_phone_length"), "orders", type_="check"
    )
    op.drop_column("orders", "contact_telegram_first_name")
    op.drop_column("orders", "contact_telegram_username")
    op.drop_column("orders", "contact_telegram_user_id")
    op.drop_column("orders", "contact_phone")
