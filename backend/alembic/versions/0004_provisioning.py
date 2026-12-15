"""Provider-bound SCIM and administrative security events."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import VARCHAR

revision = "0004_provisioning"
down_revision = "0003_identity"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("scim_credentials",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("provider_key", sa.String(64), nullable=False),
        sa.Column("provider_revision", sa.String(36), nullable=False),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(), nullable=True))
    op.create_index("ix_scim_credentials_provider_key", "scim_credentials", ["provider_key"])
    op.create_table("scim_users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("identity_id", sa.String(36), sa.ForeignKey("user_identities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider_key", sa.String(64), nullable=False),
        sa.Column("external_id", sa.String(36), nullable=False),
        sa.Column("external_key", sa.String(64), nullable=True),
        sa.Column("user_name", sa.String(255), nullable=False),
        sa.Column("name_key", sa.String(64), nullable=True),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("name", sa.JSON(), nullable=False),
        sa.Column("emails", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("deleted", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("provider_key", "name_key", name="uq_scim_username"),
        sa.UniqueConstraint("provider_key", "external_key", name="uq_scim_user_external"))
    op.create_index("ix_scim_users_identity_id", "scim_users", ["identity_id"])
    op.create_table("scim_groups",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("provider_key", sa.String(64), nullable=False),
        sa.Column("external_id", sa.String(36), nullable=True),
        sa.Column("external_key", sa.String(64), nullable=True),
        sa.Column("display_name", sa.String(255), nullable=False),
        sa.Column("name_key", sa.String(64), nullable=True),
        sa.Column("mapped_roles", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("deleted", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("provider_key", "name_key", name="uq_scim_group_name"),
        sa.UniqueConstraint("provider_key", "external_key", name="uq_scim_group_external"))
    op.create_table("scim_memberships",
        sa.Column("group_id", sa.String(36), sa.ForeignKey("scim_groups.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("scim_users.id", ondelete="RESTRICT"), primary_key=True))
    op.create_table("security_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column("actor_id", sa.String(64), nullable=True),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("target_id", sa.String(64), nullable=True),
        sa.Column("provider_key", sa.String(64), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False))
    op.create_index("ix_security_events_occurred_at", "security_events", ["occurred_at"])
    op.alter_column("users", "email", existing_type=sa.String(100), type_=sa.String(254), existing_nullable=True)
    op.drop_index("ix_users_email", table_name="users")
    op.create_index("ix_users_email", "users", ["email"], unique=False)
    # OIDC subjects are exact strings, including trailing spaces. MySQL 8's
    # NO PAD binary collation avoids aliases created by older PAD SPACE rules.
    op.alter_column("user_identities", "subject", existing_type=sa.String(255),
                    type_=sa.String(255).with_variant(VARCHAR(255, collation="utf8mb4_0900_bin"), "mysql"),
                    existing_nullable=False)


def downgrade():
    raise RuntimeError("Provisionierungs- und Sicherheitsnachweise erhalten; geprüftes Backup wiederherstellen.")
