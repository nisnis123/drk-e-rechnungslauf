"""Optional light/dark logos and organization appearance, preserving existing assets."""
from alembic import op
import sqlalchemy as sa

revision = "0011_branding_themes"
down_revision = "0010_branding"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("branding_configuration", sa.Column("organization_name", sa.String(100), nullable=False, server_default=""))
    op.add_column("branding_configuration", sa.Column("show_organization_name", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("branding_configuration", sa.Column("accent_color", sa.String(7), nullable=False, server_default="#e60005"))
    for theme in ("light", "dark"):
        op.add_column("branding_configuration", sa.Column("logo_" + theme + "_hash", sa.String(64), nullable=True))
        op.add_column("branding_configuration", sa.Column("logo_" + theme, sa.LargeBinary(), nullable=True))


def downgrade():
    for name in ("logo_dark", "logo_dark_hash", "logo_light", "logo_light_hash", "accent_color", "show_organization_name", "organization_name"):
        op.drop_column("branding_configuration", name)
