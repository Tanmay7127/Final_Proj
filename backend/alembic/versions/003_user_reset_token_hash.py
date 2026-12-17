"""Add reset_token_hash to users

Revision ID: 003_user_reset_token_hash
Revises: 002_equipment_rental_module
Create Date: 2026-12-17 17:20:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = '003_user_reset_token_hash'
down_revision = '002_equipment_rental_module'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('reset_token_hash', sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'reset_token_hash')
