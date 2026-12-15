"""Independent treasury review, reusable document checks and audit permission."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0024_review_and_audit'
down_revision = '0023_inbox_bundles'
branch_labels = depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('treasury_review_required', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('inbox_documents', sa.Column('check_cache', sa.JSON().with_variant(JSONB(), 'postgresql'), nullable=True))
    op.add_column('audit_events', sa.Column('actor_name', sa.String(255), nullable=True))
    op.add_column('security_events', sa.Column('actor_name', sa.String(255), nullable=True))
    op.execute(sa.text("INSERT INTO app_roles (id, code, name) VALUES (6, 'auditor', 'Auditprotokoll lesen und exportieren')"))
    op.create_index('ix_audit_entity_history', 'audit_events', ['entity_type', 'entity_id', 'id'])
    op.create_index('ix_audit_created_at', 'audit_events', ['created_at', 'id'])
    # Running cases are reconciled by the worker with fresh provider roles.
    # Never infer the only treasurer from stale browser sessions in a migration.


def downgrade():
    raise RuntimeError('Freigaben und Auditrollen dürfen nicht durch ein Schema-Downgrade entfernt werden.')
