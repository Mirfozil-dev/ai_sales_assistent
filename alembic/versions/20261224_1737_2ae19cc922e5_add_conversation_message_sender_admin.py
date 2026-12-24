"""add conversation message sender admin

Revision ID: 2ae19cc922e5
Revises: ee52f66fa5b9
Create Date: 2026-12-24 17:37:30.141050
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "2ae19cc922e5"
down_revision: str | None = "ee52f66fa5b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversation_messages",
        sa.Column("sender_admin_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_conversation_messages_sender_admin_id_admin_users"),
        "conversation_messages",
        "admin_users",
        ["sender_admin_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_conversation_messages_sender_admin_id_admin_users"),
        "conversation_messages",
        type_="foreignkey",
    )
    op.drop_column("conversation_messages", "sender_admin_id")
