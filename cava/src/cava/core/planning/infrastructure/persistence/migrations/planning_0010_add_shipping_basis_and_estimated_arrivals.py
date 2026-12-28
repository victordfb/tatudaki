"""Add shipping basis and estimated arrivals.

Revision ID: planning_0010
Revises: planning_0009
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "planning_0010"
down_revision: str | Sequence[str] | None = "planning_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("source_orders", sa.Column("shipping_basis", sa.Text, nullable=True))
    op.add_column(
        "planned_items", sa.Column("arrival_is_estimated", sa.Boolean, nullable=False, server_default=sa.text("0"))
    )
    op.add_column(
        "order_extras", sa.Column("arrival_is_estimated", sa.Boolean, nullable=False, server_default=sa.text("0"))
    )


def downgrade() -> None:
    # Not batch_alter_table: it drops and recreates the tables, and the cascade would delete every saved order.
    op.drop_column("order_extras", "arrival_is_estimated")
    op.drop_column("planned_items", "arrival_is_estimated")
    op.drop_column("source_orders", "shipping_basis")
