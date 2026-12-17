"""Copy missing legacy catalog entries into the canonical rental listings.

Do not overwrite updated listings or reinterpret existing bookings.
"""
from alembic import op
import sqlalchemy as sa

revision = "007_catalog_alignment"
down_revision = "006_rental_gateway"
branch_labels = None
depends_on = None

def upgrade():
    op.execute(sa.text("""
        INSERT INTO equipment_listings
            (owner_id, equipment_name, category, description, specifications,
             price_per_day, total_quantity, location, listing_status, image_url,
             rental_id, created_at, updated_at)
        SELECT e.owner_id, e.name, e.type, e.description, e.specifications,
            e.rate, CASE WHEN e.stock_quantity > 0 THEN e.stock_quantity ELSE 1 END,
            e.location, CASE WHEN e.availability_status = 'AVAILABLE' AND e.stock_quantity > 0
                        THEN 'active' ELSE 'deactivated' END,
            REPLACE(e.image_url, '/src/assets/', '/assets/'),
            e.rental_id, COALESCE(e.created_at, CURRENT_TIMESTAMP),
            COALESCE(e.updated_at, CURRENT_TIMESTAMP)
        FROM equipment e
        WHERE NOT EXISTS (
            SELECT 1 FROM equipment_listings l
            WHERE l.owner_id = e.owner_id
            AND (l.rental_id = e.rental_id OR l.equipment_name = e.name)
        )
    """))

def downgrade():
    # Data-preserving: the copied listings may now have rentals.
    pass
