"""Versioned invoice letterhead draft and published snapshot."""
from alembic import op
import sqlalchemy as sa
from core.db_types import DocumentJSON
revision = '0014_invoice_letterhead'
down_revision = '0013_contact_revisions'
branch_labels = depends_on = None

def upgrade():
    op.create_table('invoice_letterhead',
        sa.Column('id',sa.Integer(),primary_key=True,autoincrement=False),
        sa.Column('revision',sa.Integer(),nullable=False),
        sa.Column('name',sa.String(100),nullable=False),
        sa.Column('layout',DocumentJSON,nullable=False),
        sa.Column('source_hash',sa.String(64)),sa.Column('preview_revision',sa.Integer()),
        sa.Column('first_image',sa.LargeBinary()),sa.Column('following_image',sa.LargeBinary()),
        sa.Column('active',DocumentJSON),sa.Column('active_first_image',sa.LargeBinary()),
        sa.Column('active_following_image',sa.LargeBinary()))

def downgrade():
    op.drop_table('invoice_letterhead')
