"""mobile capture batches, pages and the two-secret pairing (REC-07)

Revision ID: d7e8f9a0b1c2
Revises: c3d4e5f6a7b8

Adds the device-request and approval columns to mobile_pairings, the
capture credential that is minted only on approval, and the batch/page
tables that carry page order across transfer, retry and review.

Existing rows keep working: every added column is nullable or carries a
default, and the status vocabulary grew rather than changed. A pairing
created under the old model sits in whatever status it already had.
"""
from alembic import op
import sqlalchemy as sa


revision = 'd7e8f9a0b1c2'
down_revision = 'c3d4e5f6a7b8'
branch_labels = None
depends_on = None


PAIRING_COLUMNS = (
    ("device_label", sa.String(80), ""),
    ("device_fingerprint", sa.String(64), ""),
    ("capture_hash", sa.String(64), None),
    ("capture_issued_count", sa.Integer(), 0),
)
PAIRING_TIMESTAMPS = ("requested_at", "approved_at", "capture_expires_at",
                      "last_seen_at", "revoked_at")


def upgrade() -> None:
    for name, type_, default in PAIRING_COLUMNS:
        op.add_column("mobile_pairings",
                      sa.Column(name, type_, nullable=True,
                                server_default=(None if default is None
                                                else str(default))))
    for name in PAIRING_TIMESTAMPS:
        op.add_column("mobile_pairings",
                      sa.Column(name, sa.DateTime(), nullable=True))
    op.add_column("mobile_pairings",
                  sa.Column("approved_by", sa.String(36), nullable=True))

    op.create_table(
        "mobile_capture_batches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36),
                  sa.ForeignKey("workspaces.id")),
        sa.Column("pairing_id", sa.String(36),
                  sa.ForeignKey("mobile_pairings.id")),
        sa.Column("status", sa.String(20)),
        sa.Column("declared_pages", sa.Integer()),
        sa.Column("created_at", sa.DateTime()),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("reviewed_by", sa.String(36), nullable=True),
        sa.Column("review_note", sa.String(300)))

    op.create_table(
        "mobile_capture_pages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("batch_id", sa.String(36),
                  sa.ForeignKey("mobile_capture_batches.id")),
        sa.Column("page_no", sa.Integer()),
        sa.Column("document_id", sa.String(36),
                  sa.ForeignKey("documents.id")),
        sa.Column("sha256", sa.String(64)),
        sa.Column("received_at", sa.DateTime()),
        sa.Column("replaced_count", sa.Integer()),
        sa.UniqueConstraint("batch_id", "page_no",
                            name="uq_capture_page_position"))


def downgrade() -> None:
    op.drop_table("mobile_capture_pages")
    op.drop_table("mobile_capture_batches")
    for name in ("approved_by",) + PAIRING_TIMESTAMPS:
        op.drop_column("mobile_pairings", name)
    for name, _type, _default in PAIRING_COLUMNS:
        op.drop_column("mobile_pairings", name)
