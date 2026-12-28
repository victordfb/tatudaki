import sqlalchemy as sa

# Mirrors the identification migrations, which are the schema authority; a test keeps both identical.
identification_metadata = sa.MetaData()

products = sa.Table(
    "products",
    identification_metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("brand", sa.Text, nullable=True),
    sa.Column("model", sa.Text, nullable=True),
    sa.Column("mpn", sa.Text, nullable=True),
    sa.Column("brand_key", sa.Text, nullable=True),  # both keys: only with an MPN, and NULLs never clash
    sa.Column("mpn_key", sa.Text, nullable=True),
    sa.UniqueConstraint("brand_key", "mpn_key", name="uq_products_mpn"),
)

product_gtins = sa.Table(
    "product_gtins",
    identification_metadata,
    sa.Column("gtin", sa.Text, primary_key=True),
    sa.Column("product_id", sa.Text, sa.ForeignKey("products.id"), nullable=False),
)

match_decisions = sa.Table(
    "match_decisions",
    identification_metadata,
    sa.Column("listing_id", sa.Text, primary_key=True),  # no foreign key: the collection branch is independent
    sa.Column("outcome", sa.Text, nullable=False),
    sa.Column("decided_at", sa.Text, nullable=False),
    sa.Column("basis", sa.Text, nullable=True),
    sa.Column("product_id", sa.Text, sa.ForeignKey("products.id"), nullable=True),
    sa.Column("gtin_product_id", sa.Text, sa.ForeignKey("products.id"), nullable=True),
    sa.Column("mpn_product_id", sa.Text, sa.ForeignKey("products.id"), nullable=True),
)

review_items = sa.Table(
    "review_items",
    identification_metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("listing_id", sa.Text, nullable=False),  # no foreign key, as in match_decisions
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("opened_at", sa.Text, nullable=False),
    sa.Column("gtin", sa.Text, nullable=True),
    sa.Column("mpn_key", sa.Text, nullable=True),
    sa.Column("closed_at", sa.Text, nullable=True),
    sa.Column("answer", sa.Text, nullable=True),
    sa.Column("answer_product_id", sa.Text, sa.ForeignKey("products.id"), nullable=True),
    sa.Index("uq_review_items_open_listing", "listing_id", unique=True, sqlite_where=sa.text("status = 'open'")),
    sa.Index("ix_review_items_listing_id", "listing_id"),  # the one above serves only open items
)

review_item_candidates = sa.Table(
    "review_item_candidates",
    identification_metadata,
    sa.Column("item_id", sa.Text, sa.ForeignKey("review_items.id"), primary_key=True),
    sa.Column("product_id", sa.Text, sa.ForeignKey("products.id"), primary_key=True),
    sa.Column("position", sa.Integer, nullable=False),
    sa.Column("reason", sa.Text, nullable=False),
    sa.Column("similarity", sa.Integer, nullable=True),
)
