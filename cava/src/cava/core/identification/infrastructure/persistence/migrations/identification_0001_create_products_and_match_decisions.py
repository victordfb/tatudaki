"""Create products, their GTINs and match decisions.

Revision ID: identification_0001
Revises:
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "identification_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("identification",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("brand", sa.Text, nullable=True),
        sa.Column("model", sa.Text, nullable=True),
        sa.Column("mpn", sa.Text, nullable=True),
        sa.Column("brand_key", sa.Text, nullable=True),
        sa.Column("mpn_key", sa.Text, nullable=True),
        sa.UniqueConstraint("brand_key", "mpn_key", name="uq_products_mpn"),
    )
    op.create_table(
        "product_gtins",
        sa.Column("gtin", sa.Text, primary_key=True),
        sa.Column("product_id", sa.Text, sa.ForeignKey("products.id"), nullable=False),
    )
    # listing_id has no foreign key: it would tie this branch to the collection one and block its downgrade.
    op.create_table(
        "match_decisions",
        sa.Column("listing_id", sa.Text, primary_key=True),
        sa.Column("outcome", sa.Text, nullable=False),
        sa.Column("decided_at", sa.Text, nullable=False),
        sa.Column("basis", sa.Text, nullable=True),
        sa.Column("product_id", sa.Text, sa.ForeignKey("products.id"), nullable=True),
        sa.Column("gtin_product_id", sa.Text, sa.ForeignKey("products.id"), nullable=True),
        sa.Column("mpn_product_id", sa.Text, sa.ForeignKey("products.id"), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("match_decisions")
    op.drop_table("product_gtins")
    op.drop_table("products")
