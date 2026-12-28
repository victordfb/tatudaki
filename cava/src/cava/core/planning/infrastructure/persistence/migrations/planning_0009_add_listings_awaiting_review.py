"""Add listings awaiting review.

Revision ID: planning_0009
Revises: planning_0008
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "planning_0009"
down_revision: str | Sequence[str] | None = "planning_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("buy_plans", sa.Column("listings_awaiting_review", sa.Integer, nullable=True))


def downgrade() -> None:
    # Not batch_alter_table: it drops and recreates buy_plans, and the cascade would delete every saved order.
    op.drop_column("buy_plans", "listings_awaiting_review")
