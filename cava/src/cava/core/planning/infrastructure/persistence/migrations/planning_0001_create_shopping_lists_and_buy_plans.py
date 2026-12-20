"""Create shopping lists and buy plans.

Revision ID: planning_0001
Revises:
Create Date: 2026-12-20

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "planning_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("planning",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "shopping_lists",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("mode", sa.Text, nullable=False),
        sa.Column("created_at", sa.Text, nullable=False),
    )
    op.create_table(
        "shopping_list_lines",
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
    )
    op.create_table(
        "buy_plans",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("shopping_list_id", sa.Text, sa.ForeignKey("shopping_lists.id"), nullable=False),
        sa.Column("created_at", sa.Text, nullable=False),
    )
    op.create_index("ix_buy_plans_created_at", "buy_plans", ["created_at"])
    op.create_table(
        "source_orders",
        sa.Column("buy_plan_id", sa.Text, sa.ForeignKey("buy_plans.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("order_number", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("seller", sa.Text, nullable=True),
        sa.Column("shipping", sa.Text, nullable=False),
    )
    op.create_table(
        "planned_items",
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
        sa.ForeignKeyConstraint(
            ["buy_plan_id", "order_number"],
            ["source_orders.buy_plan_id", "source_orders.order_number"],
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("planned_items")
    op.drop_table("source_orders")
    op.drop_index("ix_buy_plans_created_at", table_name="buy_plans")
    op.drop_table("buy_plans")
    op.drop_table("shopping_list_lines")
    op.drop_table("shopping_lists")
