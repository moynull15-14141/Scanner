"""REC-04 carryover: bind integration tokens to their issuing session.

An integration token was independent of the session that created it, so
logging out or locking the workspace left the token working. Binding it to the
session makes both take effect with no extra bookkeeping, and lock becomes
reversible exactly as it should be: unlocking restores the token rather than
forcing the client to pair again.

``password_changed_at`` lets a password reset invalidate credentials minted
before it, including any the reset itself did not see.

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
"""
from alembic import op
import sqlalchemy as sa

revision = "c3d4e5f6a7b8"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable: tokens issued before this migration have no session to bind
    # to. They are NOT silently trusted -- tokens.authenticate() treats a
    # missing binding as unbound-legacy and refuses it, so nothing keeps
    # working by accident across the upgrade.
    op.add_column("integration_tokens",
                  sa.Column("session_id", sa.String(36), nullable=True))
    op.add_column("users",
                  sa.Column("password_changed_at", sa.DateTime, nullable=True))
    # The TOTP counter actually consumed. Replay was previously judged from
    # last_verified_at, a wall-clock time, which does not identify the step a
    # code belongs to once skew is allowed -- see F-SEC-009.
    op.add_column("user_mfa",
                  sa.Column("last_counter", sa.Integer, nullable=True))


def downgrade() -> None:
    op.drop_column("user_mfa", "last_counter")
    op.drop_column("users", "password_changed_at")
    op.drop_column("integration_tokens", "session_id")
