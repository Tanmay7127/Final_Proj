"""Add hourly rental billing without modifying existing daily rental data."""
from alembic import op
import sqlalchemy as sa

revision = "009_hourly_billing"
down_revision = "008_api_only_rls"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("equipment_listings", "rental_records", "rental_queue"):
        op.add_column(table, sa.Column("rate_unit", sa.String(4), nullable=False, server_default="DAY"))
    for table, prefix in (("rental_records", "rental"), ("rental_queue", "requested")):
        op.add_column(table, sa.Column(prefix + "_start_time", sa.Time(), nullable=True))
        op.add_column(table, sa.Column(prefix + "_end_time", sa.Time(), nullable=True))


def downgrade():
    # Dropping hourly details would misrepresent already-created bookings.
    raise RuntimeError("Hourly billing migration cannot be reverted without explicit data reconciliation.")
