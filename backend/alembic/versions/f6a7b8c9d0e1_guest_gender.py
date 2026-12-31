"""Add gender column to guests table and backfill from latest booking.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-31
"""

import sqlalchemy as sa
from alembic import op

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "guests",
        sa.Column(
            "gender",
            sa.String(length=20),
            nullable=False,
            server_default="not_specified",
        ),
    )
    op.create_check_constraint(
        "ck_guests_gender_valid",
        "guests",
        "gender IN ('male', 'female', 'other', 'not_specified')",
    )
    # Backfill existing guests from their most recent booking that specified a gender.
    op.execute(
        """
        UPDATE guests AS g
        SET gender = sub.gender
        FROM (
            SELECT DISTINCT ON (guest_id) guest_id, gender
            FROM bookings
            WHERE gender IN ('male', 'female', 'other')
            ORDER BY guest_id, created_at DESC
        ) AS sub
        WHERE g.id = sub.guest_id
        """
    )


def downgrade() -> None:
    op.drop_constraint("ck_guests_gender_valid", "guests", type_="check")
    op.drop_column("guests", "gender")
