"""add outbound message deleted at

Revision ID: 4f8b2c1d9e7a
Revises: 2ae19cc922e5
Create Date: 2026-12-24 19:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "4f8b2c1d9e7a"
down_revision: str | None = "2ae19cc922e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "outbound_messages",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("outbound_messages", "deleted_at")
