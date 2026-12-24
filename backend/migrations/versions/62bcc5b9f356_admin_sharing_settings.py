"""admin sharing settings

Revision ID: 62bcc5b9f356
Revises: 3a1e71ec5895
"""
from alembic import op
import sqlalchemy as sa


revision = '62bcc5b9f356'
down_revision = '3a1e71ec5895'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("workspace_settings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36),
                  sa.ForeignKey("workspaces.id"), unique=True),
        sa.Column("settings_json", sa.Text()),
        sa.Column("updated_at", sa.DateTime()))
    op.create_table("share_grants",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id")),
        sa.Column("document_id", sa.String(36)),
        sa.Column("version_id", sa.String(36)),
        sa.Column("scope", sa.String(40)),
        sa.Column("token_hash", sa.String(64), unique=True),
        sa.Column("expires_at", sa.DateTime()),
        sa.Column("revoked", sa.Boolean()),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime()))
    op.create_table("collection_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id")),
        sa.Column("title", sa.String(200)),
        sa.Column("token_hash", sa.String(64), unique=True),
        sa.Column("expires_at", sa.DateTime()),
        sa.Column("status", sa.String(30)),
        sa.Column("received_document_id", sa.String(36)),
        sa.Column("created_at", sa.DateTime()))


def downgrade() -> None:
    op.drop_table("collection_requests")
    op.drop_table("share_grants")
    op.drop_table("workspace_settings")
