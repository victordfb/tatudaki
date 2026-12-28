"""Add where a coupon came from and when it was first and last seen.

Revision ID: discounts_0002
Revises: discounts_0001
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "discounts_0002"
down_revision: str | Sequence[str] | None = "discounts_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = ("origin", "first_seen_at", "last_seen_at")


def upgrade() -> None:
    for name in _COLUMNS:
        op.add_column("coupons", sa.Column(name, sa.Text, nullable=True))


def downgrade() -> None:
    # Not batch_alter_table, which drops and recreates the table the history points to.
    for name in reversed(_COLUMNS):
        op.drop_column("coupons", name)
