"""Keep private application tables behind the authenticated FastAPI service."""

from alembic import op
import sqlalchemy as sa

revision = "008_api_only_rls"
down_revision = "007_catalog_alignment"
branch_labels = None
depends_on = None

TABLES = (
    "users", "products", "equipment", "cart_items", "orders", "order_items",
    "booking_requests", "equipment_listings", "rental_records", "rental_payments",
    "rental_queue", "notifications",
)


def upgrade():
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return
    # The backend's migration/runtime role must be the database table owner
    # (or have BYPASSRLS); browser clients use our FastAPI endpoints, not PostgREST.
    roles = set(conn.execute(sa.text("SELECT rolname FROM pg_roles WHERE rolname IN ('anon','authenticated')")).scalars())
    for table in TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        for role in sorted(roles):
            op.execute(f'REVOKE ALL ON TABLE "{table}" FROM "{role}"')


def downgrade():
    # Do not restore direct client privileges automatically.
    pass
