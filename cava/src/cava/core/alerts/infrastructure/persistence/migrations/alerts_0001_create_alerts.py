"""Create the alerts and their deliveries.

Revision ID: alerts_0001
Revises:
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "alerts_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("alerts",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "alerts",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("type", sa.Text, nullable=False),
        sa.Column("subject", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("payload", sa.Text, nullable=False),
        sa.Column("raised_at", sa.Text, nullable=False),
        sa.Column("seen_at", sa.Text, nullable=True),
        sa.Column("cleared_at", sa.Text, nullable=True),
    )
    op.create_index("ix_alerts_raised_at", "alerts", ["raised_at"])
    # At most one open alert per (type, subject): de-duplication is a database fact (BR-MON-12).
    op.create_index(
        "ux_alerts_one_open", "alerts", ["type", "subject"], unique=True, sqlite_where=sa.text("cleared_at IS NULL")
    )
    op.create_table(
        "alert_deliveries",
        sa.Column("alert_id", sa.Text, sa.ForeignKey("alerts.id"), primary_key=True),
        sa.Column("channel_id", sa.Text, primary_key=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("failure_type", sa.Text, nullable=True),
        sa.Column("attempted_at", sa.Text, nullable=False),
        sa.CheckConstraint("status IN ('sent', 'failed')", name="ck_alert_deliveries_status"),
    )


def downgrade() -> None:
    op.drop_table("alert_deliveries")
    op.drop_index("ux_alerts_one_open", table_name="alerts")
    op.drop_index("ix_alerts_raised_at", table_name="alerts")
    op.drop_table("alerts")
