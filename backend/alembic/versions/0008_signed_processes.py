"""Database process versions, role foreign keys and invoice version pinning."""
from alembic import op
import sqlalchemy as sa
from core.db_types import DocumentJSON, UTCDateTime

revision = '0008_signed_processes'
down_revision = '0007_postgresql'
branch_labels = None
depends_on = None


def upgrade():
    roles = op.create_table('app_roles',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column('code', sa.String(40), nullable=False, unique=True),
        sa.Column('name', sa.String(100), nullable=False))
    op.bulk_insert(roles, [dict(id=i, code=c, name=n) for i,c,n in [
        (1,'admin','Administration'), (2,'treasurer','Kasse'), (3,'secretary','Sekretariat'),
        (4,'org_reader','Organisationsstruktur lesen'), (5,'org_editor','Organisationsstruktur bearbeiten')]])
    bindings = op.create_table('scim_group_roles',
        sa.Column('group_id', sa.String(36), sa.ForeignKey('scim_groups.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('role_id', sa.Integer(), sa.ForeignKey('app_roles.id', ondelete='RESTRICT'), primary_key=True))
    connection = op.get_bind()
    groups = sa.table('scim_groups', sa.column('id', sa.String), sa.column('mapped_roles', DocumentJSON))
    codes = {r.code:r.id for r in connection.execute(sa.select(roles))}
    for group in connection.execute(sa.select(groups)):
        for code in set(group.mapped_roles or []):
            if code not in codes:
                raise RuntimeError('Unbekannte vorhandene SCIM-Rolle; Migration muss geprüft werden.')
            connection.execute(bindings.insert().values(group_id=group.id, role_id=codes[code]))
    # The obsolete JSON field is retained for rollback evidence, never read by
    # authorization after this revision. All new mappings use foreign keys.
    op.create_table('process_versions',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('number', sa.Integer(), nullable=False, unique=True),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('document', DocumentJSON, nullable=False),
        sa.Column('state', sa.String(12), nullable=False),
        sa.Column('editor_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('created_at', UTCDateTime(), nullable=False),
        sa.Column('modified_at', UTCDateTime(), nullable=False),
        sa.Column('signature', sa.Text(), nullable=True),
        sa.Column('attestation', DocumentJSON, nullable=True))
    head = op.create_table('process_head',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('active_id', sa.String(36), sa.ForeignKey('process_versions.id', ondelete='RESTRICT'), nullable=True),
        sa.Column('draft_id', sa.String(36), sa.ForeignKey('process_versions.id', ondelete='RESTRICT'), nullable=True),
        sa.Column('next_number', sa.Integer(), nullable=False))
    op.bulk_insert(head, [dict(id=1, revision=1, next_number=1)])
    op.create_table('process_role_bindings',
        sa.Column('version_id', sa.String(36), sa.ForeignKey('process_versions.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('branch', sa.String(40), primary_key=True),
        sa.Column('position', sa.Integer(), primary_key=True),
        sa.Column('role_id', sa.Integer(), sa.ForeignKey('app_roles.id', ondelete='RESTRICT'), primary_key=True))
    with op.batch_alter_table('invoices') as batch:
        batch.add_column(sa.Column('process_version_id', sa.String(36), nullable=True))
        batch.add_column(sa.Column('process_branch', sa.String(40), nullable=True))
        batch.create_foreign_key('fk_invoice_process_version', 'process_versions', ['process_version_id'], ['id'], ondelete='RESTRICT')


def downgrade():
    raise RuntimeError('Signaturen und Freigaben erhalten; geprüfte Sicherung wiederherstellen.')
