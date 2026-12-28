"""Create cashback rules, provider switches and the switch change log.

Revision ID: cashback_0001
Revises:
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "cashback_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("cashback",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cashback_rules",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("provider", sa.Text, nullable=False),
        sa.Column("provider_key", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("percent", sa.Text, nullable=False),
        sa.Column("cap", sa.Text, nullable=True),
        sa.Column("minimum", sa.Text, nullable=True),
        sa.Column("valid_until", sa.Text, nullable=True),
        sa.Column("void_with_outside_coupons", sa.Integer, nullable=False),
        sa.Column("origin", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("ended_at", sa.Text, nullable=True),
        sa.UniqueConstraint("source", "provider_key", "version", name="uq_cashback_rules_version"),
    )
    op.create_index(
        "uq_cashback_rules_current",
        "cashback_rules",
        ["source", "provider_key"],
        unique=True,
        sqlite_where=sa.text("ended_at IS NULL"),
    )
    op.create_table(
        "cashback_providers",
        sa.Column("provider_key", sa.Text, primary_key=True),
        sa.Column("provider", sa.Text, nullable=False),
        sa.Column("enabled", sa.Integer, nullable=False),
        sa.Column("changed_at", sa.Text, nullable=False),
    )
    op.create_table(
        "cashback_provider_changes",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("provider_key", sa.Text, nullable=False),
        sa.Column("enabled", sa.Integer, nullable=False),
        sa.Column("changed_at", sa.Text, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("cashback_provider_changes")
    op.drop_table("cashback_providers")
    op.drop_table("cashback_rules")
