"""Add the refresh note and the version reasons of a buy plan.

Revision ID: planning_0012
Revises: planning_0011
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "planning_0012"
down_revision: str | Sequence[str] | None = "planning_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("buy_plans", sa.Column("refresh_failed_sources", sa.Text, nullable=True))
    op.add_column("buy_plans", sa.Column("version_reasons", sa.Text, nullable=True))


def downgrade() -> None:
    # Not batch_alter_table: it drops and recreates the tables, and the cascade would delete every saved order.
    op.drop_column("buy_plans", "version_reasons")
    op.drop_column("buy_plans", "refresh_failed_sources")
