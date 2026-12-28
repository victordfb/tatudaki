"""Create the monitoring run history.

Revision ID: monitoring_0002
Revises: monitoring_0001
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "monitoring_0002"
down_revision: str | Sequence[str] | None = "monitoring_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_HISTORY_KEPT = "'monitoring history is never deleted'"
_RUN_FINISHED = "'a finished monitoring run never changes'"
_TRIGGERS = (
    "monitoring_runs_reject_delete",
    "monitoring_runs_reject_update_when_finished",
    "monitoring_run_sources_reject_delete",
    "monitoring_run_sources_reject_insert_when_finished",
    "monitoring_run_sources_reject_update_when_finished",
    "monitoring_run_lists_reject_delete",
    "monitoring_run_lists_reject_insert_when_finished",
    "monitoring_run_lists_reject_update_when_finished",
)


def upgrade() -> None:
    # No foreign keys to other branches: the planning and collection branches stay independent.
    op.create_table(
        "monitoring_runs",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("trigger", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("skip_reason", sa.Text, nullable=True),
        sa.Column("due_at", sa.Text, nullable=False),
        sa.Column("started_at", sa.Text, nullable=True),
        sa.Column("finished_at", sa.Text, nullable=True),
        sa.Column("failure_kind", sa.Text, nullable=True),
        sa.Column("failure_detail", sa.Text, nullable=True),
        sa.CheckConstraint("trigger IN ('scheduled', 'catch_up', 'manual')", name="ck_monitoring_runs_trigger"),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'partially_failed', 'failed', 'skipped')",
            name="ck_monitoring_runs_status",
        ),
    )
    op.create_index("ix_monitoring_runs_due_at", "monitoring_runs", ["due_at"])
    op.create_table(
        "monitoring_run_sources",
        sa.Column("run_id", sa.Text, sa.ForeignKey("monitoring_runs.id"), primary_key=True),
        sa.Column("source", sa.Text, primary_key=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("snapshots", sa.Integer, nullable=False),
        sa.Column("suspect_snapshots", sa.Integer, nullable=False),
        sa.Column("closed_listings", sa.Integer, nullable=False),
        sa.Column("failed_reads", sa.Integer, nullable=False),
        sa.Column("failure_kind", sa.Text, nullable=True),
        sa.Column("failure_detail", sa.Text, nullable=True),
        sa.Column("health", sa.Text, nullable=True),
        sa.CheckConstraint("status IN ('completed', 'failed')", name="ck_monitoring_run_sources_status"),
    )
    op.create_table(
        "monitoring_run_lists",
        sa.Column("run_id", sa.Text, sa.ForeignKey("monitoring_runs.id"), primary_key=True),
        sa.Column("shopping_list_id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("outcome", sa.Text, nullable=False),
        sa.Column("buy_plan_id", sa.Text, nullable=True),
        sa.Column("real_total", sa.Text, nullable=True),
        sa.Column("is_complete", sa.Boolean, nullable=True),
        sa.Column("failure_kind", sa.Text, nullable=True),
        sa.Column("failure_detail", sa.Text, nullable=True),
        sa.CheckConstraint("outcome IN ('replanned', 'failed', 'not_run')", name="ck_monitoring_run_lists_outcome"),
    )
    # History is append-only (BR-MON-5): rows are never deleted, and a run that is not running, with its children,
    # never changes. Children are written first and the run's status last, in one transaction.
    op.execute(
        "CREATE TRIGGER monitoring_runs_reject_delete BEFORE DELETE ON monitoring_runs "
        f"BEGIN SELECT RAISE(ABORT, {_HISTORY_KEPT}); END"
    )
    op.execute(
        "CREATE TRIGGER monitoring_runs_reject_update_when_finished BEFORE UPDATE ON monitoring_runs "
        f"WHEN OLD.status <> 'running' BEGIN SELECT RAISE(ABORT, {_RUN_FINISHED}); END"
    )
    for child in ("monitoring_run_sources", "monitoring_run_lists"):
        op.execute(
            f"CREATE TRIGGER {child}_reject_delete BEFORE DELETE ON {child} "
            f"BEGIN SELECT RAISE(ABORT, {_HISTORY_KEPT}); END"
        )
        op.execute(
            f"CREATE TRIGGER {child}_reject_insert_when_finished BEFORE INSERT ON {child} "
            "WHEN (SELECT status FROM monitoring_runs WHERE id = NEW.run_id) <> 'running' "
            f"BEGIN SELECT RAISE(ABORT, {_RUN_FINISHED}); END"
        )
        op.execute(
            f"CREATE TRIGGER {child}_reject_update_when_finished BEFORE UPDATE ON {child} "
            "WHEN (SELECT status FROM monitoring_runs WHERE id = OLD.run_id) <> 'running' "
            f"BEGIN SELECT RAISE(ABORT, {_RUN_FINISHED}); END"
        )


def downgrade() -> None:
    for trigger in _TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    op.drop_table("monitoring_run_lists")  # dropping a table fires no delete trigger
    op.drop_table("monitoring_run_sources")
    op.drop_index("ix_monitoring_runs_due_at", table_name="monitoring_runs")
    op.drop_table("monitoring_runs")
