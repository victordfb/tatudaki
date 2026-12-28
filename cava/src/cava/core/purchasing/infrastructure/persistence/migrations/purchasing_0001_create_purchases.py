"""Create the purchase lists, the recorded purchases and their items.

Revision ID: purchasing_0001
Revises:
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "purchasing_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("purchasing",)
depends_on: str | Sequence[str] | None = None

_PURCHASES_KEPT = "'a recorded purchase is never deleted'"
_PURCHASE_FIXED = "'a recorded purchase never changes, only its arrival is added'"
_ITEMS_FIXED = "'the items of a recorded purchase never change'"
_TRIGGERS = (
    "purchases_reject_delete",
    "purchases_reject_update_of_recorded_values",
    "purchase_items_reject_delete",
    "purchase_items_reject_update",
)
_IMMUTABLE_COLUMNS = (
    "id",
    "shopping_list_id",
    "plan_id",
    "order_number",
    "source",
    "seller",
    "planned_total",
    "planned_shipping",
    "amount_paid",
    "deviation_amount",
    "deviation_percent",
    "placed_at",
    "recorded_at",
    "recorded_by",
    "coupon_codes",
    "tracking",
    "shipping_paid",
    "shipping_deviation_amount",
    "shipping_deviation_percent",
)


def upgrade() -> None:
    # No foreign key leaves the context: the plan and the shopping list are planning's, which stays independent.
    op.create_table(
        "purchase_lists",
        sa.Column("shopping_list_id", sa.Text, primary_key=True),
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
    op.create_table(
        "purchases",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("shopping_list_id", sa.Text, sa.ForeignKey("purchase_lists.shopping_list_id"), nullable=False),
        sa.Column("plan_id", sa.Text, nullable=False),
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
    )
    op.create_index("ix_purchases_shopping_list_id", "purchases", ["shopping_list_id"])
    op.create_index("ix_purchases_placed_at", "purchases", ["placed_at"])
    op.create_index("ix_purchases_source_placed_at", "purchases", ["source", "placed_at"])
    op.create_table(
        "purchase_items",
        sa.Column("purchase_id", sa.Text, sa.ForeignKey("purchases.id"), primary_key=True),
        sa.Column("item_number", sa.Integer, primary_key=True),
        sa.Column("offer_id", sa.Text, nullable=False),
        sa.Column("line_number", sa.Integer, nullable=True),
        sa.Column("quantity", sa.Integer, nullable=False),
        sa.CheckConstraint("quantity >= 1", name="ck_purchase_items_quantity"),
    )
    # Purchases are append-only (BR-BP-34): never deleted, and only the arrival, added once, changes after recording.
    op.execute(
        "CREATE TRIGGER purchases_reject_delete BEFORE DELETE ON purchases "
        f"BEGIN SELECT RAISE(ABORT, {_PURCHASES_KEPT}); END"
    )
    changed = " OR ".join(f"OLD.{column} IS NOT NEW.{column}" for column in _IMMUTABLE_COLUMNS)
    op.execute(
        "CREATE TRIGGER purchases_reject_update_of_recorded_values BEFORE UPDATE ON purchases "
        f"WHEN {changed} OR OLD.arrived_on IS NOT NULL BEGIN SELECT RAISE(ABORT, {_PURCHASE_FIXED}); END"
    )
    op.execute(
        "CREATE TRIGGER purchase_items_reject_delete BEFORE DELETE ON purchase_items "
        f"BEGIN SELECT RAISE(ABORT, {_PURCHASES_KEPT}); END"
    )
    op.execute(
        "CREATE TRIGGER purchase_items_reject_update BEFORE UPDATE ON purchase_items "
        f"BEGIN SELECT RAISE(ABORT, {_ITEMS_FIXED}); END"
    )


def downgrade() -> None:
    for trigger in _TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    op.drop_table("purchase_items")  # dropping a table fires no delete trigger
    op.drop_index("ix_purchases_source_placed_at", table_name="purchases")
    op.drop_index("ix_purchases_placed_at", table_name="purchases")
    op.drop_index("ix_purchases_shopping_list_id", table_name="purchases")
    op.drop_table("purchases")
    op.drop_table("purchase_lists")
