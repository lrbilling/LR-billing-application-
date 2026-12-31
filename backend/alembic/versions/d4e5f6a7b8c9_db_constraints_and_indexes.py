"""Add production CHECK constraints and missing FK / composite performance indexes.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-31
"""

from alembic import op

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Missing Foreign Key indexes (fast joins, cascades, and deletes at 6-year scale)
    op.create_index("ix_app_notification_clears_user_id", "app_notification_clears", ["user_id"], if_not_exists=True)
    op.create_index("ix_app_notification_reads_user_id", "app_notification_reads", ["user_id"], if_not_exists=True)
    op.create_index("ix_auditor_action_tokens_report_id", "auditor_action_tokens", ["report_id"], if_not_exists=True)
    op.create_index("ix_auditor_cell_edits_report_id", "auditor_cell_edits", ["report_id"], if_not_exists=True)
    op.create_index("ix_auditor_email_outbox_report_id", "auditor_email_outbox", ["report_id"], if_not_exists=True)
    op.create_index("ix_fixed_assets_purchase_expense_id", "fixed_assets", ["purchase_expense_id"], if_not_exists=True)
    op.create_index("ix_fixed_assets_room_id", "fixed_assets", ["room_id"], if_not_exists=True)
    op.create_index("ix_room_maintenances_created_by_id", "room_maintenances", ["created_by_id"], if_not_exists=True)
    op.create_index("ix_room_maintenances_fixed_by_id", "room_maintenances", ["fixed_by_id"], if_not_exists=True)

    # 2. Composite hot-path indexes for Front Desk, Availability, Reports, and Analytics
    op.create_index(
        "ix_bookings_status_dates",
        "bookings",
        ["status", "check_in_date", "check_out_date"],
        if_not_exists=True,
    )
    op.create_index(
        "ix_bookings_type_status_checkin",
        "bookings",
        ["booking_type", "status", "check_in_date"],
        if_not_exists=True,
    )
    op.create_index("ix_expenses_status_date", "expenses", ["status", "expense_date"], if_not_exists=True)
    op.create_index("ix_bills_payment_status_date", "bills", ["payment_status", "invoice_date"], if_not_exists=True)
    op.create_index(
        "ix_room_maintenances_status_dates",
        "room_maintenances",
        ["status", "start_date", "expected_ready_date"],
        if_not_exists=True,
    )

    # 3. Database-level CHECK constraints (protect data integrity even outside app layer)
    op.create_check_constraint("ck_rooms_price_positive", "rooms", "price_per_night_paise > 0")
    op.create_check_constraint("ck_bookings_dates_valid", "bookings", "check_out_date > check_in_date")
    op.create_check_constraint(
        "ck_bookings_status_valid",
        "bookings",
        "status IN ('reserved', 'checked_in', 'checked_out', 'cancelled', 'no_show')",
    )
    op.create_check_constraint(
        "ck_bookings_mode_valid",
        "bookings",
        "booking_mode IN ('walk_in', 'reservation')",
    )
    op.create_check_constraint("ck_bookings_num_rooms_positive", "bookings", "num_rooms >= 1")
    op.create_check_constraint("ck_bookings_num_persons_positive", "bookings", "num_persons >= 1")

    op.create_check_constraint(
        "ck_bills_amounts_non_negative",
        "bills",
        "room_subtotal_paise >= 0 AND extra_charges_paise >= 0 AND discount_paise >= 0 "
        "AND taxable_paise >= 0 AND tax_paise >= 0 AND total_paise >= 0 "
        "AND amount_received_paise >= 0 AND balance_paise >= 0",
    )
    op.create_check_constraint("ck_bills_math_total", "bills", "taxable_paise + tax_paise = total_paise")
    op.create_check_constraint("ck_bills_math_gst_split", "bills", "cgst_paise + sgst_paise = tax_paise")
    op.create_check_constraint(
        "ck_bills_payment_status_valid",
        "bills",
        "payment_status IN ('paid', 'unpaid')",
    )

    op.create_check_constraint(
        "ck_non_billing_gst_zero",
        "non_billing_records",
        "tax_rate_bps = 0 AND cgst_paise = 0 AND sgst_paise = 0 AND tax_paise = 0",
    )

    op.create_check_constraint("ck_expenses_amount_positive", "expenses", "amount_paise > 0")
    op.create_check_constraint("ck_expenses_status_valid", "expenses", "status IN ('active', 'voided')")
    op.create_check_constraint(
        "ck_expenses_verification_valid",
        "expenses",
        "verification_status IN ('pending', 'verified', 'returned')",
    )

    op.create_check_constraint("ck_booking_payments_amount_positive", "booking_payments", "amount_paise > 0")
    op.create_check_constraint(
        "ck_booking_payments_entry_type_valid",
        "booking_payments",
        "entry_type IN ('advance', 'refund')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_booking_payments_entry_type_valid", "booking_payments", type_="check")
    op.drop_constraint("ck_booking_payments_amount_positive", "booking_payments", type_="check")
    op.drop_constraint("ck_expenses_verification_valid", "expenses", type_="check")
    op.drop_constraint("ck_expenses_status_valid", "expenses", type_="check")
    op.drop_constraint("ck_expenses_amount_positive", "expenses", type_="check")
    op.drop_constraint("ck_non_billing_gst_zero", "non_billing_records", type_="check")
    op.drop_constraint("ck_bills_payment_status_valid", "bills", type_="check")
    op.drop_constraint("ck_bills_math_gst_split", "bills", type_="check")
    op.drop_constraint("ck_bills_math_total", "bills", type_="check")
    op.drop_constraint("ck_bills_amounts_non_negative", "bills", type_="check")
    op.drop_constraint("ck_bookings_num_persons_positive", "bookings", type_="check")
    op.drop_constraint("ck_bookings_num_rooms_positive", "bookings", type_="check")
    op.drop_constraint("ck_bookings_mode_valid", "bookings", type_="check")
    op.drop_constraint("ck_bookings_status_valid", "bookings", type_="check")
    op.drop_constraint("ck_bookings_dates_valid", "bookings", type_="check")
    op.drop_constraint("ck_rooms_price_positive", "rooms", type_="check")

    op.drop_index("ix_room_maintenances_status_dates", table_name="room_maintenances", if_exists=True)
    op.drop_index("ix_bills_payment_status_date", table_name="bills", if_exists=True)
    op.drop_index("ix_expenses_status_date", table_name="expenses", if_exists=True)
    op.drop_index("ix_bookings_type_status_checkin", table_name="bookings", if_exists=True)
    op.drop_index("ix_bookings_status_dates", table_name="bookings", if_exists=True)
    op.drop_index("ix_room_maintenances_fixed_by_id", table_name="room_maintenances", if_exists=True)
    op.drop_index("ix_room_maintenances_created_by_id", table_name="room_maintenances", if_exists=True)
    op.drop_index("ix_fixed_assets_room_id", table_name="fixed_assets", if_exists=True)
    op.drop_index("ix_fixed_assets_purchase_expense_id", table_name="fixed_assets", if_exists=True)
    op.drop_index("ix_auditor_email_outbox_report_id", table_name="auditor_email_outbox", if_exists=True)
    op.drop_index("ix_auditor_cell_edits_report_id", table_name="auditor_cell_edits", if_exists=True)
    op.drop_index("ix_auditor_action_tokens_report_id", table_name="auditor_action_tokens", if_exists=True)
    op.drop_index("ix_app_notification_reads_user_id", table_name="app_notification_reads", if_exists=True)
    op.drop_index("ix_app_notification_clears_user_id", table_name="app_notification_clears", if_exists=True)
