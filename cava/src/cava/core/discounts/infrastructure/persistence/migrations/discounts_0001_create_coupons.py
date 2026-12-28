"""Create coupons, their eligible products and their history.

Revision ID: discounts_0001
Revises:
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "discounts_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("discounts",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Eligible product ids have no foreign key, so the branches stay independent. Nothing here is ever deleted.
    op.create_table(
        "coupons",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("seller", sa.Text, nullable=True),
        sa.Column("code", sa.Text, nullable=False),
        sa.Column("provenance", sa.Text, nullable=False),
        sa.Column("discount_kind", sa.Text, nullable=False),
        sa.Column("percent", sa.Text, nullable=True),
        sa.Column("cap", sa.Text, nullable=True),
        sa.Column("amount", sa.Text, nullable=True),
        sa.Column("minimum_amount", sa.Text, nullable=True),
        sa.Column("minimum_base", sa.Text, nullable=True),
        sa.Column("stackable", sa.Boolean, nullable=True),
        sa.Column("multi_use", sa.Boolean, nullable=False),
        sa.Column("expires_at", sa.Text, nullable=True),
        sa.Column("eligibility_known", sa.Boolean, nullable=False),
        sa.Column("cashback_provider", sa.Text, nullable=True),
        sa.Column("verification", sa.Text, nullable=False),
        sa.Column("verified_at", sa.Text, nullable=True),
        sa.Column("added_at", sa.Text, nullable=False),
        sa.CheckConstraint("provenance IN ('manual', 'scraped', 'account')", name="ck_coupons_provenance"),
        sa.CheckConstraint("discount_kind IN ('percent', 'amount', 'free_shipping')", name="ck_coupons_discount_kind"),
        sa.CheckConstraint("verification IN ('unverified', 'verified', 'failed')", name="ck_coupons_verification"),
        sa.CheckConstraint(
            "minimum_base IS NULL OR minimum_base IN ('eligible_items', 'whole_order')", name="ck_coupons_minimum_base"
        ),
    )
    op.create_index("ix_coupons_source_code", "coupons", ["source", "code"])
    op.create_table(
        "coupon_eligible_products",
        sa.Column("coupon_id", sa.Text, sa.ForeignKey("coupons.id"), primary_key=True),
        sa.Column("product_id", sa.Text, primary_key=True),
    )
    op.create_table(
        "coupon_events",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("coupon_id", sa.Text, sa.ForeignKey("coupons.id"), nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("at", sa.Text, nullable=False),
        sa.Column("recorded_by", sa.Text, nullable=False),
        sa.Column("note", sa.Text, nullable=True),
        sa.CheckConstraint("kind IN ('added', 'verified', 'failed')", name="ck_coupon_events_kind"),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_coupon_events_coupon_id", "coupon_events", ["coupon_id"])


def downgrade() -> None:
    op.drop_table("coupon_events")
    op.drop_table("coupon_eligible_products")
    op.drop_table("coupons")
