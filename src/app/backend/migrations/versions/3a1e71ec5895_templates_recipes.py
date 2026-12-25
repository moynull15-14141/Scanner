"""templates recipes

Revision ID: 3a1e71ec5895
Revises: 3153ba0cc996
"""
from alembic import op
import sqlalchemy as sa


revision = '3a1e71ec5895'
down_revision = '3153ba0cc996'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("doc_templates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id")),
        sa.Column("name", sa.String(200)), sa.Column("version", sa.Integer()),
        sa.Column("body_en", sa.Text()), sa.Column("body_bn", sa.Text()),
        sa.Column("placeholders_json", sa.Text()),
        sa.Column("created_at", sa.DateTime()))
    op.create_table("recipes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id")),
        sa.Column("name", sa.String(200)), sa.Column("version", sa.Integer()),
        sa.Column("steps_json", sa.Text()),
        sa.Column("created_at", sa.DateTime()))


def downgrade() -> None:
    op.drop_table("recipes")
    op.drop_table("doc_templates")
