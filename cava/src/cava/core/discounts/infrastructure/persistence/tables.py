import sqlalchemy as sa

# Mirrors the discounts migrations, which are the schema authority; a test keeps both identical.
discounts_metadata = sa.MetaData()

coupons = sa.Table(
    "coupons",
    discounts_metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("source", sa.Text, nullable=False),
    sa.Column("seller", sa.Text, nullable=True),
    sa.Column("code", sa.Text, nullable=False),
    sa.Column("provenance", sa.Text, nullable=False),
    sa.Column("discount_kind", sa.Text, nullable=False),
    sa.Column("percent", sa.Text, nullable=True),
    sa.Column("cap", sa.Text, nullable=True),
    sa.Column("amount", sa.Text, nullable=True),
    sa.Column("minimum_amount", sa.Text, nullable=True),
    sa.Column("minimum_base", sa.Text, nullable=True),
    sa.Column("stackable", sa.Boolean, nullable=True),
    sa.Column("multi_use", sa.Boolean, nullable=False),
    sa.Column("expires_at", sa.Text, nullable=True),
    sa.Column("eligibility_known", sa.Boolean, nullable=False),
    sa.Column("cashback_provider", sa.Text, nullable=True),
    sa.Column("verification", sa.Text, nullable=False),
    sa.Column("verified_at", sa.Text, nullable=True),
    sa.Column("added_at", sa.Text, nullable=False),
    sa.Column("origin", sa.Text, nullable=True),
    sa.Column("first_seen_at", sa.Text, nullable=True),
    sa.Column("last_seen_at", sa.Text, nullable=True),
    sa.CheckConstraint("provenance IN ('manual', 'scraped', 'account')", name="ck_coupons_provenance"),
    sa.CheckConstraint("discount_kind IN ('percent', 'amount', 'free_shipping')", name="ck_coupons_discount_kind"),
    sa.CheckConstraint("verification IN ('unverified', 'verified', 'failed')", name="ck_coupons_verification"),
    sa.CheckConstraint(
        "minimum_base IS NULL OR minimum_base IN ('eligible_items', 'whole_order')", name="ck_coupons_minimum_base"
    ),
    sa.Index("ix_coupons_source_code", "source", "code"),
)

coupon_eligible_products = sa.Table(
    "coupon_eligible_products",
    discounts_metadata,
    sa.Column("coupon_id", sa.Text, sa.ForeignKey("coupons.id"), primary_key=True),
    sa.Column("product_id", sa.Text, primary_key=True),  # no foreign key: the identification branch is independent
)

coupon_events = sa.Table(
    "coupon_events",
    discounts_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("coupon_id", sa.Text, sa.ForeignKey("coupons.id"), nullable=False),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("at", sa.Text, nullable=False),
    sa.Column("recorded_by", sa.Text, nullable=False),
    sa.Column("note", sa.Text, nullable=True),
    sa.CheckConstraint("kind IN ('added', 'verified', 'failed')", name="ck_coupon_events_kind"),
    sa.Index("ix_coupon_events_coupon_id", "coupon_id"),
    sqlite_autoincrement=True,
)
