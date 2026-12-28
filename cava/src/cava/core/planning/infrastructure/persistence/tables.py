import sqlalchemy as sa

# Mirrors the planning migrations, which are the schema authority; a test keeps both identical.
planning_metadata = sa.MetaData()

shopping_lists = sa.Table(
    "shopping_lists",
    planning_metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("mode", sa.Text, nullable=False),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("deadline", sa.Text, nullable=True),
)

shopping_list_lines = sa.Table(
    "shopping_list_lines",
    planning_metadata,
    sa.Column(
        "shopping_list_id",
        sa.Text,
        sa.ForeignKey("shopping_lists.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    sa.Column("line_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("label", sa.Text, nullable=False),
    sa.Column("quantity", sa.Integer, nullable=False),
    sa.Column("accepted_product_ids", sa.JSON, nullable=False),
    sa.Column("used_allowed", sa.Boolean, nullable=False),
    sa.Column("refs", sa.JSON, nullable=False),
    sa.Column("extra_units_cap", sa.Integer, nullable=False, server_default=sa.text("1")),
    sa.Column("rejection", sa.Text, nullable=True),
)

shopping_list_useful_extras = sa.Table(
    "shopping_list_useful_extras",
    planning_metadata,
    sa.Column("shopping_list_id", sa.Text, sa.ForeignKey("shopping_lists.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("extra_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("label", sa.Text, nullable=False),
    sa.Column("accepted_product_ids", sa.JSON, nullable=False),
)

buy_plans = sa.Table(
    "buy_plans",
    planning_metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("shopping_list_id", sa.Text, sa.ForeignKey("shopping_lists.id"), nullable=False),
    sa.Column("created_at", sa.Text, nullable=False),
    sa.Column("data_as_of", sa.Text, nullable=True),
    sa.Column("uses_stale_data", sa.Boolean, nullable=False, server_default=sa.text("0")),
    sa.Column("deadline", sa.Text, nullable=True),
    sa.Column("proven_optimal", sa.Boolean, nullable=True),
    sa.Column("single_store_source", sa.Text, nullable=True),
    sa.Column("single_store_seller", sa.Text, nullable=True),
    sa.Column("single_store_total", sa.Text, nullable=True),
    sa.Column("cheapest_per_item_total", sa.Text, nullable=True),
    sa.Column("listings_awaiting_review", sa.Integer, nullable=True),
    sa.Column("refresh_failed_sources", sa.Text, nullable=True),
    sa.Column("version_reasons", sa.Text, nullable=True),
    sa.Index("ix_buy_plans_created_at", "created_at"),
)

unfulfillable_lines = sa.Table(
    "unfulfillable_lines",
    planning_metadata,
    sa.Column("buy_plan_id", sa.Text, sa.ForeignKey("buy_plans.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("line_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("label", sa.Text, nullable=False),
    sa.Column("quantity", sa.Integer, nullable=False),
    sa.Column("reason", sa.Text, nullable=False),
    sa.Column("available_units", sa.Integer, nullable=True),
    sa.Column("refs", sa.JSON, nullable=False),
)

source_orders = sa.Table(
    "source_orders",
    planning_metadata,
    sa.Column("buy_plan_id", sa.Text, sa.ForeignKey("buy_plans.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("order_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("source", sa.Text, nullable=False),
    sa.Column("seller", sa.Text, nullable=True),
    sa.Column("shipping", sa.Text, nullable=False),
    sa.Column("free_shipping_coupon", sa.Text, nullable=True),
    sa.Column("optimistic_shipping", sa.Text, nullable=True),
    sa.Column("optimistic_free_shipping_coupon", sa.Text, nullable=True),
    sa.Column("shipping_basis", sa.Text, nullable=True),
)

planned_items = sa.Table(
    "planned_items",
    planning_metadata,
    sa.Column("buy_plan_id", sa.Text, primary_key=True),
    sa.Column("order_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("item_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("line_number", sa.Integer, nullable=False),
    sa.Column("line_label", sa.Text, nullable=False),
    sa.Column("product_id", sa.Text, nullable=False),
    sa.Column("offer_id", sa.Text, nullable=False),
    sa.Column("payment_method", sa.Text, nullable=False),
    sa.Column("quantity", sa.Integer, nullable=False),
    sa.Column("unit_price", sa.Text, nullable=False),
    sa.Column("refs", sa.JSON, nullable=False),
    sa.Column("expected_arrival", sa.Text, nullable=True),
    sa.Column("arrival_is_estimated", sa.Boolean, nullable=False, server_default=sa.text("0")),
    sa.ForeignKeyConstraint(
        ["buy_plan_id", "order_number"],
        ["source_orders.buy_plan_id", "source_orders.order_number"],
        ondelete="CASCADE",
    ),
)

order_extras = sa.Table(
    "order_extras",
    planning_metadata,
    sa.Column("buy_plan_id", sa.Text, primary_key=True),
    sa.Column("order_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("extra_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("line_number", sa.Integer, nullable=True),
    sa.Column("label", sa.Text, nullable=False),
    sa.Column("product_id", sa.Text, nullable=False),
    sa.Column("offer_id", sa.Text, nullable=False),
    sa.Column("payment_method", sa.Text, nullable=False),
    sa.Column("quantity", sa.Integer, nullable=False),
    sa.Column("unit_price", sa.Text, nullable=False),
    sa.Column("expected_arrival", sa.Text, nullable=True),
    sa.Column("arrival_is_estimated", sa.Boolean, nullable=False, server_default=sa.text("0")),
    sa.ForeignKeyConstraint(
        ["buy_plan_id", "order_number"],
        ["source_orders.buy_plan_id", "source_orders.order_number"],
        ondelete="CASCADE",
    ),
)

order_coupons = sa.Table(
    "order_coupons",
    planning_metadata,
    sa.Column("buy_plan_id", sa.Text, primary_key=True),
    sa.Column("order_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("coupon_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("code", sa.Text, nullable=False),
    sa.Column("discount", sa.Text, nullable=False),
    sa.ForeignKeyConstraint(
        ["buy_plan_id", "order_number"],
        ["source_orders.buy_plan_id", "source_orders.order_number"],
        ondelete="CASCADE",
    ),
)

optimistic_order_coupons = sa.Table(
    "optimistic_order_coupons",
    planning_metadata,
    sa.Column("buy_plan_id", sa.Text, primary_key=True),
    sa.Column("order_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("coupon_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("code", sa.Text, nullable=False),
    sa.Column("discount", sa.Text, nullable=False),
    sa.ForeignKeyConstraint(
        ["buy_plan_id", "order_number"],
        ["source_orders.buy_plan_id", "source_orders.order_number"],
        ondelete="CASCADE",
    ),
)

order_cashback = sa.Table(
    "order_cashback",
    planning_metadata,
    sa.Column("buy_plan_id", sa.Text, primary_key=True),
    sa.Column("order_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("cashback_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("provider", sa.Text, nullable=False),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("amount", sa.Text, nullable=False),
    sa.ForeignKeyConstraint(
        ["buy_plan_id", "order_number"],
        ["source_orders.buy_plan_id", "source_orders.order_number"],
        ondelete="CASCADE",
    ),
)

optimistic_order_cashback = sa.Table(
    "optimistic_order_cashback",
    planning_metadata,
    sa.Column("buy_plan_id", sa.Text, primary_key=True),
    sa.Column("order_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("cashback_number", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("provider", sa.Text, nullable=False),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("amount", sa.Text, nullable=False),
    sa.ForeignKeyConstraint(
        ["buy_plan_id", "order_number"],
        ["source_orders.buy_plan_id", "source_orders.order_number"],
        ondelete="CASCADE",
    ),
)
