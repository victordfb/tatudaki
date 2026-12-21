"""Create order cashback.

Revision ID: planning_0004
Revises: planning_0003
Create Date: 2026-12-20

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "planning_0004"
down_revision: str | Sequence[str] | None = "planning_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table_name in ("order_cashback", "optimistic_order_cashback"):
        op.create_table(
            table_name,
            sa.Column("buy_plan_id", sa.Text, primary_key=True),
            sa.Column("order_number", sa.Integer, primary_key=True, autoincrement=False),
            sa.Column("cashback_number", sa.Integer, primary_key=True, autoincrement=False),
            sa.Column("provider", sa.Text, nullable=False),
            sa.Column("kind", sa.Text, nullable=False),
            sa.Column("amount", sa.Text, nullable=False),
            sa.ForeignKeyConstraint(
                ["buy_plan_id", "order_number"],
                ["source_orders.buy_plan_id", "source_orders.order_number"],
                ondelete="CASCADE",
            ),
        )


def downgrade() -> None:
    op.drop_table("optimistic_order_cashback")
    op.drop_table("order_cashback")
