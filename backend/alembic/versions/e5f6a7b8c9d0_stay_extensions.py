"""Add stay_extensions table for extending guest stays during check-out.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-31
"""

import sqlalchemy as sa
from alembic import op

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stay_extensions",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("booking_id", sa.String(length=64), nullable=False),
        sa.Column("previous_check_out_date", sa.Date(), nullable=False),
        sa.Column("previous_check_out_time", sa.String(length=5), nullable=False),
        sa.Column("new_check_out_date", sa.Date(), nullable=False),
        sa.Column("new_check_out_time", sa.String(length=5), nullable=False),
        sa.Column("extra_nights", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("previous_total_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("new_total_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("extended_by_id", sa.String(length=64), nullable=True),
        sa.Column("extended_by_name", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("extra_nights >= 0", name="ck_stay_extensions_nights_non_negative"),
        sa.CheckConstraint(
            "previous_total_paise >= 0 AND new_total_paise >= 0",
            name="ck_stay_extensions_totals_non_negative",
        ),
        sa.ForeignKeyConstraint(["booking_id"], ["bookings.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["extended_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_stay_extensions_booking_id", "stay_extensions", ["booking_id"], unique=False)
    op.create_index("ix_stay_extensions_extended_by_id", "stay_extensions", ["extended_by_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_stay_extensions_extended_by_id", table_name="stay_extensions")
    op.drop_index("ix_stay_extensions_booking_id", table_name="stay_extensions")
    op.drop_table("stay_extensions")
