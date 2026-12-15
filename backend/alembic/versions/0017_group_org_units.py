"""Assign provisioned groups to organizational units without copying members."""
from alembic import op
import sqlalchemy as sa

revision = '0017_group_org_units'
down_revision = '0016_organization_lines'
branch_labels = depends_on = None


def upgrade():
    op.create_table('group_org_units',
        sa.Column('group_id', sa.String(36), sa.ForeignKey('scim_groups.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('org_unit_id', sa.Integer(), sa.ForeignKey('organizational_units.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('responsible', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM group_org_units')).scalar():
        raise RuntimeError('Vor dem Downgrade die Gruppenzuständigkeiten entfernen.')
    op.drop_table('group_org_units')
