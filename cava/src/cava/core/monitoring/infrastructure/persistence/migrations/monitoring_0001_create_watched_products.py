"""Create watched products.

Revision ID: monitoring_0001
Revises:
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "monitoring_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("monitoring",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # product_id has no foreign key: it would tie this branch to the identification one and block its downgrade.
    op.create_table(
        "watched_products",
        sa.Column("product_id", sa.Text, primary_key=True),
        sa.Column("watched_since", sa.Text, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("watched_products")
