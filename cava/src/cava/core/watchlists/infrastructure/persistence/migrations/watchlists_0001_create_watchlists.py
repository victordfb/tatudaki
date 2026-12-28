"""Create the watchlist items and the saved lists' alert references.

Revision ID: watchlists_0001
Revises:
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "watchlists_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("watchlists",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "watchlist_items",
        sa.Column("product_id", sa.Text, primary_key=True),
        sa.Column("target_price", sa.Text, nullable=True),
        sa.Column("added_at", sa.Text, nullable=False),
    )
    op.create_table(
        "list_references",
        sa.Column("shopping_list_id", sa.Text, primary_key=True),
        sa.Column("reference_total", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("set_at", sa.Text, nullable=False),
        sa.Column("source_plan_id", sa.Text, nullable=False),
        sa.CheckConstraint("kind IN ('first_plan', 'alerted')", name="ck_list_references_kind"),
    )


def downgrade() -> None:
    op.drop_table("list_references")
    op.drop_table("watchlist_items")
