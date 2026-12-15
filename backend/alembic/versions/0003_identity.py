"""Opaque sessions and provider-bound identities."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import VARCHAR

revision = "0003_identity"
down_revision = "0002_integrity"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("app_configuration",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("active_provider", sa.JSON(), nullable=True),
        sa.Column("candidate_provider", sa.JSON(), nullable=True),
        sa.Column("organization", sa.JSON(), nullable=False))
    op.create_table("user_identities",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("provider_key", sa.String(64), nullable=False),
        sa.Column("subject", sa.String(255).with_variant(VARCHAR(255, collation="utf8mb4_bin"), "mysql"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("local_roles", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("provider_key", "subject", name="uq_identity_provider_subject"))
    op.create_index("ix_user_identities_user_id", "user_identities", ["user_id"])
    op.create_table("browser_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("identity_id", sa.String(36), sa.ForeignKey("user_identities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider_revision", sa.String(36), nullable=False),
        sa.Column("provider_roles", sa.JSON(), nullable=False),
        sa.Column("tokens_encrypted", sa.Text(), nullable=False),
        sa.Column("refresh_after", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False))
    op.create_index("ix_browser_sessions_identity_id", "browser_sessions", ["identity_id"])
    op.create_index("ix_browser_sessions_expires_at", "browser_sessions", ["expires_at"])
    op.create_table("login_attempts",
        sa.Column("state_hash", sa.String(64), primary_key=True),
        sa.Column("browser_hash", sa.String(64), nullable=False),
        sa.Column("provider_revision", sa.String(36), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("actor_session_hash", sa.String(64), nullable=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("verifier_encrypted", sa.Text(), nullable=False),
        sa.Column("nonce", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("client_hash", sa.String(64), nullable=False),
        sa.Column("proof", sa.JSON(), nullable=True),
        sa.Column("tokens_encrypted", sa.Text(), nullable=True))
    op.create_index("ix_login_attempts_expires_at", "login_attempts", ["expires_at"])
    op.create_index("ix_login_attempts_client_hash", "login_attempts", ["client_hash"])
    op.execute(sa.text("INSERT INTO app_configuration (id,revision,organization) VALUES (1,1,'{}')"))


def downgrade():
    raise RuntimeError("Identitätszuordnungen nicht verwerfen. Geprüftes Backup wiederherstellen.")
