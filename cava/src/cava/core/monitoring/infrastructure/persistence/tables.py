import sqlalchemy as sa

# Mirrors the monitoring migrations, which are the schema authority; a test keeps both identical.
monitoring_metadata = sa.MetaData()

watched_products = sa.Table(
    "watched_products",
    monitoring_metadata,
    sa.Column("product_id", sa.Text, primary_key=True),  # no foreign key: the identification branch is independent
    sa.Column("watched_since", sa.Text, nullable=False),
)
