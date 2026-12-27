"""Add the deadline and the expected arrivals.

Revision ID: planning_0007
Revises: planning_0006
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "planning_0007"
down_revision: str | Sequence[str] | None = "planning_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("shopping_lists", sa.Column("deadline", sa.Text, nullable=True))
    op.add_column("buy_plans", sa.Column("deadline", sa.Text, nullable=True))
    op.add_column("planned_items", sa.Column("expected_arrival", sa.Text, nullable=True))
    op.add_column("order_extras", sa.Column("expected_arrival", sa.Text, nullable=True))


def downgrade() -> None:
    # Not batch_alter_table: it drops and recreates the tables, and the cascade would delete every saved order.
    op.drop_column("order_extras", "expected_arrival")
    op.drop_column("planned_items", "expected_arrival")
    op.drop_column("buy_plans", "deadline")
    op.drop_column("shopping_lists", "deadline")
