"""Independent login theme; keep the original photograph unchanged by default."""
from alembic import op
import sqlalchemy as sa

revision = "0012_login_appearance"
down_revision = "0011_branding_themes"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("branding_configuration", sa.Column("login_theme", sa.String(6), nullable=False, server_default="dark"))
    op.add_column("branding_configuration", sa.Column("login_tint", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("branding_configuration", "login_tint")
    op.drop_column("branding_configuration", "login_theme")
