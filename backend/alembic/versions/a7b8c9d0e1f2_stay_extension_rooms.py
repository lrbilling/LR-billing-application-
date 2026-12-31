"""Add previous_room_numbers, new_room_numbers, and room_changed to stay_extensions.

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-31
"""

import sqlalchemy as sa
from alembic import op

revision = "a7b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("stay_extensions", sa.Column("previous_room_numbers", sa.String(length=120), nullable=True))
    op.add_column("stay_extensions", sa.Column("new_room_numbers", sa.String(length=120), nullable=True))
    op.add_column(
        "stay_extensions",
        sa.Column("room_changed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("stay_extensions", "room_changed")
    op.drop_column("stay_extensions", "new_room_numbers")
    op.drop_column("stay_extensions", "previous_room_numbers")
