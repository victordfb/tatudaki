import sqlalchemy as sa

# Mirrors the purchasing migrations, which are the schema authority; a test keeps both identical.
purchasing_metadata = sa.MetaData()

purchase_lists = sa.Table(
    "purchase_lists",
    purchasing_metadata,
    sa.Column("shopping_list_id", sa.Text, primary_key=True),  # no foreign key: the planning branch is independent
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("origin", sa.Text, nullable=False),
    sa.Column("marked_at", sa.Text, nullable=False),
    sa.Column("marked_by", sa.Text, nullable=False),
    sa.Column("frozen_at", sa.Text, nullable=True),
    sa.Column("dismissed_at", sa.Text, nullable=True),
    sa.Column("dismissed_by", sa.Text, nullable=True),
    sa.Column("dismissal_reason", sa.Text, nullable=True),
    sa.CheckConstraint("status IN ('to_buy', 'dismissed')", name="ck_purchase_lists_status"),
    sa.CheckConstraint("origin IN ('desktop')", name="ck_purchase_lists_origin"),
)

purchases = sa.Table(
    "purchases",
    purchasing_metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("shopping_list_id", sa.Text, sa.ForeignKey("purchase_lists.shopping_list_id"), nullable=False),
    sa.Column("plan_id", sa.Text, nullable=False),  # no foreign key: the planning branch is independent
    sa.Column("order_number", sa.Integer, nullable=False),
    sa.Column("source", sa.Text, nullable=False),
    sa.Column("seller", sa.Text, nullable=True),
    sa.Column("planned_total", sa.Text, nullable=False),
    sa.Column("planned_shipping", sa.Text, nullable=False),
    sa.Column("amount_paid", sa.Text, nullable=False),
    sa.Column("deviation_amount", sa.Text, nullable=False),
    sa.Column("deviation_percent", sa.Text, nullable=True),
    sa.Column("placed_at", sa.Text, nullable=False),
    sa.Column("recorded_at", sa.Text, nullable=False),
    sa.Column("recorded_by", sa.Text, nullable=False),
    sa.Column("coupon_codes", sa.Text, nullable=False),
    sa.Column("tracking", sa.Text, nullable=True),
    sa.Column("shipping_paid", sa.Text, nullable=True),
    sa.Column("shipping_deviation_amount", sa.Text, nullable=True),
    sa.Column("shipping_deviation_percent", sa.Text, nullable=True),
    sa.Column("arrived_on", sa.Text, nullable=True),
    sa.Column("arrival_business_days", sa.Integer, nullable=True),
    sa.Column("arrival_recorded_by", sa.Text, nullable=True),
    sa.Column("arrival_recorded_at", sa.Text, nullable=True),
    sa.UniqueConstraint("plan_id", "order_number", name="uq_purchases_plan_order"),
    sa.CheckConstraint("order_number >= 1", name="ck_purchases_order_number"),
    sa.Index("ix_purchases_shopping_list_id", "shopping_list_id"),
    sa.Index("ix_purchases_placed_at", "placed_at"),
    sa.Index("ix_purchases_source_placed_at", "source", "placed_at"),
)

purchase_items = sa.Table(
    "purchase_items",
    purchasing_metadata,
    sa.Column("purchase_id", sa.Text, sa.ForeignKey("purchases.id"), primary_key=True),
    sa.Column("item_number", sa.Integer, primary_key=True),
    sa.Column("offer_id", sa.Text, nullable=False),
    sa.Column("line_number", sa.Integer, nullable=True),
    sa.Column("quantity", sa.Integer, nullable=False),
    sa.CheckConstraint("quantity >= 1", name="ck_purchase_items_quantity"),
)
