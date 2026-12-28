import sqlalchemy as sa

# Mirrors the monitoring migrations, which are the schema authority; a test keeps both identical.
monitoring_metadata = sa.MetaData()

watched_products = sa.Table(
    "watched_products",
    monitoring_metadata,
    sa.Column("product_id", sa.Text, primary_key=True),  # no foreign key: the identification branch is independent
    sa.Column("watched_since", sa.Text, nullable=False),
)

monitoring_runs = sa.Table(
    "monitoring_runs",
    monitoring_metadata,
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
        "status IN ('running', 'completed', 'partially_failed', 'failed', 'skipped')", name="ck_monitoring_runs_status"
    ),
    sa.Index("ix_monitoring_runs_due_at", "due_at"),
)

monitoring_run_sources = sa.Table(
    "monitoring_run_sources",
    monitoring_metadata,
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

monitoring_run_lists = sa.Table(
    "monitoring_run_lists",
    monitoring_metadata,
    sa.Column("run_id", sa.Text, sa.ForeignKey("monitoring_runs.id"), primary_key=True),
    sa.Column("shopping_list_id", sa.Text, primary_key=True),  # no foreign key: the planning branch is independent
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("outcome", sa.Text, nullable=False),
    sa.Column("buy_plan_id", sa.Text, nullable=True),
    sa.Column("real_total", sa.Text, nullable=True),
    sa.Column("is_complete", sa.Boolean, nullable=True),
    sa.Column("failure_kind", sa.Text, nullable=True),
    sa.Column("failure_detail", sa.Text, nullable=True),
    sa.CheckConstraint("outcome IN ('replanned', 'failed', 'not_run')", name="ck_monitoring_run_lists_outcome"),
)
