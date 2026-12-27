"""Add data freshness.

Revision ID: planning_0006
Revises: planning_0005
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "planning_0006"
down_revision: str | Sequence[str] | None = "planning_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("buy_plans", sa.Column("data_as_of", sa.Text, nullable=True))
    op.add_column("buy_plans", sa.Column("uses_stale_data", sa.Boolean, nullable=False, server_default=sa.text("0")))


def downgrade() -> None:
    # Not batch_alter_table: it drops and recreates buy_plans, and the cascade would delete every saved order.
    op.drop_column("buy_plans", "uses_stale_data")
    op.drop_column("buy_plans", "data_as_of")
