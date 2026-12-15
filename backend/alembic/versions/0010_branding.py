"""Admin-managed branding and sanitized login image."""
from alembic import op
import sqlalchemy as sa

revision = "0010_branding"
down_revision = "0009_outgoing_workspace"
branch_labels = None
depends_on = None


def upgrade():
    table = op.create_table("branding_configuration",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("drk_branding", sa.Boolean(), nullable=False),
        sa.Column("background_hash", sa.String(64), nullable=True),
        sa.Column("background", sa.LargeBinary(), nullable=True))
    op.bulk_insert(table, [{"id": 1, "revision": 1, "drk_branding": True}])


def downgrade():
    op.drop_table("branding_configuration")
