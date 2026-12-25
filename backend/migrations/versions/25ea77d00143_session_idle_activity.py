"""session idle activity

Revision ID: 25ea77d00143
Revises: f166d053c11f
"""
from alembic import op
import sqlalchemy as sa


revision = '25ea77d00143'
down_revision = 'f166d053c11f'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("last_activity_at", sa.DateTime()))


def downgrade() -> None:
    op.drop_column("sessions", "last_activity_at")
