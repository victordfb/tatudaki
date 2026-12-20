"""Add free-shipping and optimistic coupons.

Revision ID: planning_0003
Revises: planning_0002
Create Date: 2026-12-20

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "planning_0003"
down_revision: str | Sequence[str] | None = "planning_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("source_orders", sa.Column("free_shipping_coupon", sa.Text, nullable=True))
    op.add_column("source_orders", sa.Column("optimistic_shipping", sa.Text, nullable=True))
    op.add_column("source_orders", sa.Column("optimistic_free_shipping_coupon", sa.Text, nullable=True))
    op.create_table(
        "optimistic_order_coupons",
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


def downgrade() -> None:
    op.drop_table("optimistic_order_coupons")
    with op.batch_alter_table("source_orders") as batch_op:
        batch_op.drop_column("optimistic_free_shipping_coupon")
        batch_op.drop_column("optimistic_shipping")
        batch_op.drop_column("free_shipping_coupon")
