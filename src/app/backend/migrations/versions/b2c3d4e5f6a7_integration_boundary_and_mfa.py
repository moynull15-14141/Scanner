"""persistent integration tokens, pending fills and local MFA

Resolves F-SEC-004 (tokens and previews were process memory only, so a
restart silently invalidated them and revocation could not be audited) and
supports F-SEC-003 (no MFA implementation existed).

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
"""
import sqlalchemy as sa
from alembic import op

revision = "b2c3d4e5f6a7"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "integration_tokens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id")),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("client", sa.String(40), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("scopes", sa.String(400), server_default=""),
        sa.Column("label", sa.String(120), server_default=""),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime()),
    )
    op.create_index("ix_integration_tokens_hash", "integration_tokens",
                    ["token_hash"], unique=True)

    op.create_table(
        "pending_fills",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("nonce_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id")),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("client", sa.String(40), server_default=""),
        sa.Column("target_kind", sa.String(40), server_default=""),
        sa.Column("profile_id", sa.String(36), server_default=""),
        sa.Column("binding_hash", sa.String(64), server_default=""),
        sa.Column("payload_encrypted", sa.Text(), server_default="{}"),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime()),
    )
    op.create_index("ix_pending_fills_nonce", "pending_fills",
                    ["nonce_hash"], unique=True)

    op.create_table(
        "user_mfa",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"),
                  nullable=False, unique=True),
        sa.Column("method", sa.String(20), server_default="totp"),
        sa.Column("secret_encrypted", sa.Text(), server_default="{}"),
        sa.Column("status", sa.String(20), server_default="pending"),
        sa.Column("recovery_hashes_json", sa.Text(), server_default="[]"),
        sa.Column("failed_attempts", sa.Integer(), server_default="0"),
        sa.Column("last_verified_at", sa.DateTime(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime()),
    )

    # Existing sessions predate MFA and must stay usable.
    op.add_column("sessions", sa.Column(
        "mfa_satisfied", sa.Boolean(), server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("sessions", "mfa_satisfied")
    op.drop_table("user_mfa")
    op.drop_index("ix_pending_fills_nonce", table_name="pending_fills")
    op.drop_table("pending_fills")
    op.drop_index("ix_integration_tokens_hash", table_name="integration_tokens")
    op.drop_table("integration_tokens")
