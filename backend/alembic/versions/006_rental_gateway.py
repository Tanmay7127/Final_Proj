"""Persist gateway order identity and amount on rentals."""
from alembic import op
import sqlalchemy as sa

revision = "006_rental_gateway"
down_revision = "005_notifications"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("rental_records", sa.Column("razorpay_order_id", sa.String(255)))
    op.add_column("rental_records", sa.Column("razorpay_amount", sa.Integer()))

def downgrade():
    op.drop_column("rental_records", "razorpay_amount")
    op.drop_column("rental_records", "razorpay_order_id")
