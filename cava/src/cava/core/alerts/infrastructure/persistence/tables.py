import sqlalchemy as sa

# Mirrors the alerts migrations, which are the schema authority; a test keeps both identical.
alerts_metadata = sa.MetaData()

alerts = sa.Table(
    "alerts",
    alerts_metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("type", sa.Text, nullable=False),
    sa.Column("subject", sa.Text, nullable=False),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("payload", sa.Text, nullable=False),
    sa.Column("raised_at", sa.Text, nullable=False),
    sa.Column("seen_at", sa.Text, nullable=True),
    sa.Column("cleared_at", sa.Text, nullable=True),
    sa.Index("ix_alerts_raised_at", "raised_at"),
    sa.Index("ux_alerts_one_open", "type", "subject", unique=True, sqlite_where=sa.text("cleared_at IS NULL")),
)

alert_deliveries = sa.Table(
    "alert_deliveries",
    alerts_metadata,
    sa.Column("alert_id", sa.Text, sa.ForeignKey("alerts.id"), primary_key=True),
    sa.Column("channel_id", sa.Text, primary_key=True),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("failure_type", sa.Text, nullable=True),
    sa.Column("attempted_at", sa.Text, nullable=False),
    sa.CheckConstraint("status IN ('sent', 'failed')", name="ck_alert_deliveries_status"),
)
