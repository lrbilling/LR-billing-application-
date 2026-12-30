"""add data_retention_state table

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "data_retention_state",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("archived_up_to_date", sa.Date(), nullable=True),
        sa.Column("last_purge_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_purge_year", sa.Integer(), nullable=True),
        sa.Column("last_purge_size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("last_purge_note", sa.Text(), nullable=True),
        sa.Column("last_purge_summary_json", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("data_retention_state")
