"""Add extras.

Revision ID: planning_0005
Revises: planning_0004
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "planning_0005"
down_revision: str | Sequence[str] | None = "planning_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "shopping_list_lines", sa.Column("extra_units_cap", sa.Integer, nullable=False, server_default=sa.text("1"))
    )
    op.create_table(
        "shopping_list_useful_extras",
        sa.Column(
            "shopping_list_id", sa.Text, sa.ForeignKey("shopping_lists.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("extra_number", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("label", sa.Text, nullable=False),
        sa.Column("accepted_product_ids", sa.JSON, nullable=False),
    )
    op.create_table(
        "order_extras",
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
        sa.ForeignKeyConstraint(
            ["buy_plan_id", "order_number"],
            ["source_orders.buy_plan_id", "source_orders.order_number"],
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("order_extras")
    op.drop_table("shopping_list_useful_extras")
    with op.batch_alter_table("shopping_list_lines") as batch_op:
        batch_op.drop_column("extra_units_cap")
