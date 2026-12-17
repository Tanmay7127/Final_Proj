"""Add PostgreSQL btree_gist exclusion constraint for active overlapping bookings

Revision ID: 004_booking_exclusion_constraint
Revises: 003_user_reset_token_hash
Create Date: 2026-12-17 17:35:00.000000

"""
from alembic import op

revision = '004_booking_exclusion_constraint'
down_revision = '003_user_reset_token_hash'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
        op.execute(
            """
            ALTER TABLE booking_requests
            ADD CONSTRAINT excl_booking_active_overlap
            EXCLUDE USING gist (
                equipment_id WITH =,
                tsrange(start_date, end_date) WITH &&
            )
            WHERE (status IN ('CONFIRMATION_PENDING', 'CONFIRMED'))
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        op.execute(
            "ALTER TABLE booking_requests DROP CONSTRAINT IF EXISTS excl_booking_active_overlap"
        )
