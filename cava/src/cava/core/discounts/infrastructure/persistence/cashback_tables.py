import sqlalchemy as sa

# Mirrors the cashback migration, which is the schema authority; a test keeps both identical.
cashback_metadata = sa.MetaData()

cashback_rules = sa.Table(
    "cashback_rules",
    cashback_metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("source", sa.Text, nullable=False),
    sa.Column("provider", sa.Text, nullable=False),
    sa.Column("provider_key", sa.Text, nullable=False),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("percent", sa.Text, nullable=False),
    sa.Column("cap", sa.Text, nullable=True),
    sa.Column("minimum", sa.Text, nullable=True),
    sa.Column("valid_until", sa.Text, nullable=True),
    sa.Column("void_with_outside_coupons", sa.Integer, nullable=False),
    sa.Column("origin", sa.Text, nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("ended_at", sa.Text, nullable=True),
    sa.UniqueConstraint("source", "provider_key", "version", name="uq_cashback_rules_version"),
    sa.Index(
        "uq_cashback_rules_current", "source", "provider_key", unique=True, sqlite_where=sa.text("ended_at IS NULL")
    ),
)

cashback_providers = sa.Table(
    "cashback_providers",
    cashback_metadata,
    sa.Column("provider_key", sa.Text, primary_key=True),
    sa.Column("provider", sa.Text, nullable=False),
    sa.Column("enabled", sa.Integer, nullable=False),
    sa.Column("changed_at", sa.Text, nullable=False),
)

cashback_provider_changes = sa.Table(
    "cashback_provider_changes",
    cashback_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("provider_key", sa.Text, nullable=False),
    sa.Column("enabled", sa.Integer, nullable=False),
    sa.Column("changed_at", sa.Text, nullable=False),
)
