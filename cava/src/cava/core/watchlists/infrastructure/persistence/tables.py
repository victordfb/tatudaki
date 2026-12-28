import sqlalchemy as sa

# Mirrors the watchlists migrations, which are the schema authority; a test keeps both identical.
watchlists_metadata = sa.MetaData()

watchlist_items = sa.Table(
    "watchlist_items",
    watchlists_metadata,
    sa.Column("product_id", sa.Text, primary_key=True),
    sa.Column("target_price", sa.Text, nullable=True),
    sa.Column("added_at", sa.Text, nullable=False),
)

list_references = sa.Table(
    "list_references",
    watchlists_metadata,
    sa.Column("shopping_list_id", sa.Text, primary_key=True),
    sa.Column("reference_total", sa.Text, nullable=False),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("set_at", sa.Text, nullable=False),
    sa.Column("source_plan_id", sa.Text, nullable=False),
    sa.CheckConstraint("kind IN ('first_plan', 'alerted')", name="ck_list_references_kind"),
)
