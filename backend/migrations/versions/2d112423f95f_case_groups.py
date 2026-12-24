"""case groups

Revision ID: 2d112423f95f
Revises: 074fb556d689
"""
from alembic import op
import sqlalchemy as sa


revision = '2d112423f95f'
down_revision = '074fb556d689'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "case_groups",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36),
                  sa.ForeignKey("workspaces.id")),
        sa.Column("title", sa.String(200)),
        sa.Column("profile_id", sa.String(36)),
        sa.Column("document_ids_json", sa.Text()),
        sa.Column("checklist_json", sa.Text()),
        sa.Column("status", sa.String(30)),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime()))


def downgrade() -> None:
    op.drop_table("case_groups")
