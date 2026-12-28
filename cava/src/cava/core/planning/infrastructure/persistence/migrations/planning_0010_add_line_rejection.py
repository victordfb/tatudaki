"""Add line rejection.

Revision ID: planning_0010
Revises: planning_0009
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "planning_0010"
down_revision: str | Sequence[str] | None = "planning_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("shopping_list_lines", sa.Column("rejection", sa.Text, nullable=True))


def downgrade() -> None:
    # Not batch_alter_table, which drops and recreates the table.
    op.drop_column("shopping_list_lines", "rejection")
