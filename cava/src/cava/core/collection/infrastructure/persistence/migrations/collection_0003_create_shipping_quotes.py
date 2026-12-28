"""Create shipping quotes.

Revision ID: collection_0003
Revises: collection_0002
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "collection_0003"
down_revision: str | Sequence[str] | None = "collection_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "shipping_quotes",
        sa.Column("quote_id", sa.Text, primary_key=True),
        sa.Column("source_id", sa.Text, nullable=False),
        sa.Column("cep", sa.Text, nullable=False),
        sa.Column("basket", sa.Text, nullable=False),
        sa.Column("fee", sa.Text, nullable=False),
        sa.Column("delivery_business_days", sa.Integer, nullable=True),
        sa.Column("quoted_at", sa.Text, nullable=False),
    )
    op.create_index(
        "ix_shipping_quotes_source_id_cep_basket_quoted_at",
        "shipping_quotes",
        ["source_id", "cep", "basket", "quoted_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_shipping_quotes_source_id_cep_basket_quoted_at", table_name="shipping_quotes")
    op.drop_table("shipping_quotes")
