"""Create listings, collection runs and price snapshots.

Revision ID: collection_0001
Revises:
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "collection_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("collection",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sellers",
        sa.Column("source_id", sa.Text, primary_key=True),
        sa.Column("external_id", sa.Text, primary_key=True),
        sa.Column("public_name", sa.Text, nullable=False),
        sa.Column("reputation", sa.Text, nullable=True),
    )
    op.create_table(
        "listings",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("source_id", sa.Text, nullable=False),
        sa.Column("seller_external_id", sa.Text, nullable=False),
        sa.Column("external_id", sa.Text, nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("condition", sa.Text, nullable=False),
        sa.Column("per_customer_limit", sa.Integer, nullable=True),
        sa.Column("gtin", sa.Text, nullable=True),
        sa.Column("brand", sa.Text, nullable=True),
        sa.Column("model", sa.Text, nullable=True),
        sa.Column("mpn", sa.Text, nullable=True),
        sa.Column("product_id", sa.Text, nullable=True),
        sa.Column("closed_at", sa.Text, nullable=True),
        sa.ForeignKeyConstraint(["source_id", "seller_external_id"], ["sellers.source_id", "sellers.external_id"]),
        sa.UniqueConstraint("source_id", "seller_external_id", "external_id", name="uq_listings_key"),
    )
    op.create_table(
        "collection_runs",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("source_id", sa.Text, nullable=False),
        sa.Column("started_at", sa.Text, nullable=False),
        sa.Column("finished_at", sa.Text, nullable=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("failed_reads", sa.Integer, nullable=False),
        sa.Column("failure_kind", sa.Text, nullable=True),
        sa.Column("failure_detail", sa.Text, nullable=True),
    )
    # No cascade: price history cannot vanish with its listing or run.
    op.create_table(
        "price_snapshots",
        sa.Column("listing_id", sa.Text, sa.ForeignKey("listings.id"), primary_key=True),
        sa.Column("run_id", sa.Text, sa.ForeignKey("collection_runs.id"), primary_key=True),
        sa.Column("card_price", sa.Text, nullable=True),
        sa.Column("pix_price", sa.Text, nullable=True),
        sa.Column("stock", sa.Integer, nullable=True),
        sa.Column("seen_at", sa.Text, nullable=False),
        sa.Column("suspect", sa.Boolean, nullable=False),
    )
    op.create_index("ix_price_snapshots_listing_id_seen_at", "price_snapshots", ["listing_id", "seen_at"])
    # SQLite drops triggers with their table: a later migration that rebuilds price_snapshots
    # (batch_alter_table does) must create both again.
    op.execute(
        "CREATE TRIGGER price_snapshots_reject_update BEFORE UPDATE ON price_snapshots "
        "BEGIN SELECT RAISE(ABORT, 'price_snapshots is append-only'); END"
    )
    op.execute(
        "CREATE TRIGGER price_snapshots_reject_delete BEFORE DELETE ON price_snapshots "
        "BEGIN SELECT RAISE(ABORT, 'price_snapshots is append-only'); END"
    )


def downgrade() -> None:
    op.drop_index("ix_price_snapshots_listing_id_seen_at", table_name="price_snapshots")
    op.drop_table("price_snapshots")  # dropping a table fires no delete trigger
    op.drop_table("collection_runs")
    op.drop_table("listings")
    op.drop_table("sellers")
