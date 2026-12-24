"""mobile pairing

Revision ID: f166d053c11f
Revises: 62bcc5b9f356
"""
from alembic import op
import sqlalchemy as sa


revision = 'f166d053c11f'
down_revision = '62bcc5b9f356'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("mobile_pairings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id")),
        sa.Column("token_hash", sa.String(64), unique=True),
        sa.Column("status", sa.String(30)),
        sa.Column("expires_at", sa.DateTime()),
        sa.Column("received_document_ids_json", sa.Text()),
        sa.Column("created_at", sa.DateTime()))


def downgrade() -> None:
    op.drop_table("mobile_pairings")
