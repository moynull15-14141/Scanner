"""case workspace

Revision ID: 3153ba0cc996
Revises: 2d112423f95f
"""
from alembic import op
import sqlalchemy as sa


revision = '3153ba0cc996'
down_revision = '2d112423f95f'
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name, kind in [("assignee", sa.String(120)),
                       ("priority", sa.String(20)),
                       ("due_date", sa.String(20)),
                       ("subjects_json", sa.Text()),
                       ("notes_json", sa.Text()),
                       ("activity_json", sa.Text())]:
        op.add_column("case_groups", sa.Column(name, kind))
    op.create_table(
        "checklist_templates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36),
                  sa.ForeignKey("workspaces.id")),
        sa.Column("name", sa.String(200)),
        sa.Column("purpose", sa.String(120)),
        sa.Column("version", sa.Integer()),
        sa.Column("items_json", sa.Text()),
        sa.Column("created_at", sa.DateTime()))


def downgrade() -> None:
    op.drop_table("checklist_templates")
    for name in ("assignee", "priority", "due_date", "subjects_json",
                 "notes_json", "activity_json"):
        op.drop_column("case_groups", name)
