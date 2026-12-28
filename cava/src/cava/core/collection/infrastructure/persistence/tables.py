import sqlalchemy as sa

# Mirrors the collection migrations, which are the schema authority; a test keeps both identical.
collection_metadata = sa.MetaData()

sellers = sa.Table(
    "sellers",
    collection_metadata,
    sa.Column("source_id", sa.Text, primary_key=True),
    sa.Column("external_id", sa.Text, primary_key=True),
    sa.Column("public_name", sa.Text, nullable=False),
    sa.Column("reputation", sa.Text, nullable=True),
)

listings = sa.Table(
    "listings",
    collection_metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("source_id", sa.Text, nullable=False),
    sa.Column("seller_external_id", sa.Text, nullable=False),
    sa.Column("external_id", sa.Text, nullable=False),
    sa.Column("url", sa.Text, nullable=False),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("condition", sa.Text, nullable=False),
    sa.Column("per_customer_limit", sa.Integer, nullable=True),
    sa.Column("gtin", sa.Text, nullable=True),
    sa.Column("brand", sa.Text, nullable=True),
    sa.Column("model", sa.Text, nullable=True),
    sa.Column("mpn", sa.Text, nullable=True),
    sa.Column("product_id", sa.Text, nullable=True),
    sa.Column("closed_at", sa.Text, nullable=True),
    sa.ForeignKeyConstraint(["source_id", "seller_external_id"], ["sellers.source_id", "sellers.external_id"]),
    sa.UniqueConstraint("source_id", "seller_external_id", "external_id", name="uq_listings_key"),
)

collection_runs = sa.Table(
    "collection_runs",
    collection_metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("source_id", sa.Text, nullable=False),
    sa.Column("started_at", sa.Text, nullable=False),
    sa.Column("finished_at", sa.Text, nullable=True),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("failed_reads", sa.Integer, nullable=False),
    sa.Column("failure_kind", sa.Text, nullable=True),
    sa.Column("failure_detail", sa.Text, nullable=True),
)

# Append-only: the migration's triggers reject every update and delete.
price_snapshots = sa.Table(
    "price_snapshots",
    collection_metadata,
    sa.Column("listing_id", sa.Text, sa.ForeignKey("listings.id"), primary_key=True),
    sa.Column("run_id", sa.Text, sa.ForeignKey("collection_runs.id"), primary_key=True),
    sa.Column("card_price", sa.Text, nullable=True),
    sa.Column("pix_price", sa.Text, nullable=True),
    sa.Column("stock", sa.Integer, nullable=True),
    sa.Column("seen_at", sa.Text, nullable=False),
    sa.Column("suspect", sa.Boolean, nullable=False),
    sa.Index("ix_price_snapshots_listing_id_seen_at", "listing_id", "seen_at"),
)

# Rows are only added: the history is kept for later accuracy checks.
shipping_quotes = sa.Table(
    "shipping_quotes",
    collection_metadata,
    sa.Column("quote_id", sa.Text, primary_key=True),
    sa.Column("source_id", sa.Text, nullable=False),
    sa.Column("cep", sa.Text, nullable=False),
    sa.Column("basket", sa.Text, nullable=False),
    sa.Column("fee", sa.Text, nullable=False),
    sa.Column("delivery_business_days", sa.Integer, nullable=True),
    sa.Column("quoted_at", sa.Text, nullable=False),
    sa.Index("ix_shipping_quotes_source_id_cep_basket_quoted_at", "source_id", "cep", "basket", "quoted_at"),
)

source_health = sa.Table(
    "source_health",
    collection_metadata,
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
