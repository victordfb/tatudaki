"""Create review items and their candidates.

Revision ID: identification_0002
Revises: identification_0001
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "identification_0002"
down_revision: str | Sequence[str] | None = "identification_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # listing_id has no foreign key, for the same reason as in match_decisions.
    op.create_table(
        "review_items",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("listing_id", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("opened_at", sa.Text, nullable=False),
        sa.Column("gtin", sa.Text, nullable=True),
        sa.Column("mpn_key", sa.Text, nullable=True),
        sa.Column("closed_at", sa.Text, nullable=True),
        sa.Column("answer", sa.Text, nullable=True),
        sa.Column("answer_product_id", sa.Text, sa.ForeignKey("products.id"), nullable=True),
    )
    op.create_index(
        "uq_review_items_open_listing",
        "review_items",
        ["listing_id"],
        unique=True,
        sqlite_where=sa.text("status = 'open'"),
    )
    op.create_index("ix_review_items_listing_id", "review_items", ["listing_id"])
    op.create_table(
        "review_item_candidates",
        sa.Column("item_id", sa.Text, sa.ForeignKey("review_items.id"), primary_key=True),
        sa.Column("product_id", sa.Text, sa.ForeignKey("products.id"), primary_key=True),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("similarity", sa.Integer, nullable=True),
    )


def downgrade() -> None:
    op.drop_table("review_item_candidates")
    op.drop_table("review_items")
    # The older version cannot read these; its next run decides those listings again.
    op.execute("DELETE FROM match_decisions WHERE outcome IN ('doubtful', 'ignored') OR basis IN ('TEXT', 'ANSWER')")
