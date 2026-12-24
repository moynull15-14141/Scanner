"""form templates

Revision ID: 074fb556d689
Revises: 1ac9f43319e5
"""
from alembic import op
import sqlalchemy as sa


revision = '074fb556d689'
down_revision = '1ac9f43319e5'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "form_templates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36),
                  sa.ForeignKey("workspaces.id")),
        sa.Column("name", sa.String(200)),
        sa.Column("target_kind", sa.String(30)),
        sa.Column("version", sa.Integer()),
        sa.Column("mappings_json", sa.Text()),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime()))


def downgrade() -> None:
    op.drop_table("form_templates")
