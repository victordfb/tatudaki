"""Add plan quality.

Revision ID: planning_0008
Revises: planning_0007
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "planning_0008"
down_revision: str | Sequence[str] | None = "planning_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("buy_plans", sa.Column("proven_optimal", sa.Boolean, nullable=True))
    op.add_column("buy_plans", sa.Column("single_store_source", sa.Text, nullable=True))
    op.add_column("buy_plans", sa.Column("single_store_seller", sa.Text, nullable=True))
    op.add_column("buy_plans", sa.Column("single_store_total", sa.Text, nullable=True))
    op.add_column("buy_plans", sa.Column("cheapest_per_item_total", sa.Text, nullable=True))
    op.create_table(
        "unfulfillable_lines",
        sa.Column("buy_plan_id", sa.Text, sa.ForeignKey("buy_plans.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("line_number", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("label", sa.Text, nullable=False),
        sa.Column("quantity", sa.Integer, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("available_units", sa.Integer, nullable=True),
        sa.Column("refs", sa.JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("unfulfillable_lines")
    # Not batch_alter_table: it drops and recreates buy_plans, and the cascade would delete every saved order.
    op.drop_column("buy_plans", "cheapest_per_item_total")
    op.drop_column("buy_plans", "single_store_total")
    op.drop_column("buy_plans", "single_store_seller")
    op.drop_column("buy_plans", "single_store_source")
    op.drop_column("buy_plans", "proven_optimal")
