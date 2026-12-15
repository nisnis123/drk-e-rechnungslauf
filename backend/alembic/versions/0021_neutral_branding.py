"""Disable unconfigured default branding; preserve every customized appearance."""
from alembic import op
import sqlalchemy as sa

revision = "0021_neutral_branding"
down_revision = "0020_notifications"
branch_labels = None
depends_on = None


def upgrade():
    # Revision 1 is the untouched migration default. Any administrator change
    # increments it, including an explicit choice to keep DRK branding enabled.
    op.execute(sa.text("""
        UPDATE branding_configuration SET drk_branding = false
        WHERE revision = 1 AND background_hash IS NULL
          AND logo_light_hash IS NULL AND logo_dark_hash IS NULL
          AND organization_line_1 = '' AND organization_line_2 = ''
          AND organization_line_3 = ''
    """))


def downgrade():
    # A downgrade must not grant brand rights or overwrite operator preferences.
    pass
