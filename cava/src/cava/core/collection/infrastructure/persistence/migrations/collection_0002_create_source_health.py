"""Create source health.

Revision ID: collection_0002
Revises: collection_0001
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "collection_0002"
down_revision: str | Sequence[str] | None = "collection_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "source_health",
        sa.Column("source_id", sa.Text, primary_key=True),
        sa.Column("health", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("offers_are_stale", sa.Boolean, nullable=False),
        sa.Column("since", sa.Text, nullable=False),
        sa.Column("checked_at", sa.Text, nullable=False),
        sa.Column("last_run_id", sa.Text, sa.ForeignKey("collection_runs.id"), nullable=False),
        sa.Column("last_run_results", sa.Integer, nullable=False),
        sa.Column("last_healthy_at", sa.Text, nullable=True),
        sa.Column("last_healthy_results", sa.Integer, nullable=True),
    )


def downgrade() -> None:
    op.drop_table("source_health")
