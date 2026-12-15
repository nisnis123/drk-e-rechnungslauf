"""Version mutable address-book entries independently of immutable invoice snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "0013_contact_revisions"
down_revision = "0012_login_appearance"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("outgoing_recipients", sa.Column("revision", sa.Integer(), nullable=False, server_default="1"))


def downgrade():
    op.drop_column("outgoing_recipients", "revision")
