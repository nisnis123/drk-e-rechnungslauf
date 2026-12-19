"""Versioned process definitions and referentially linked application roles."""
from sqlalchemy import Column, ForeignKey, Integer, String, Text, event
from core.db_types import UTCDateTime, DocumentJSON
from database import Base

# Stable application identities, not labels or group display names.
ROLE_CATALOG = (
    (1, 'admin', 'Administration'), (2, 'treasurer', 'Kasse'),
    (3, 'secretary', 'Sekretariat'), (4, 'org_reader', 'Organisationsstruktur lesen'),
    (5, 'org_editor', 'Organisationsstruktur bearbeiten'),
    (6, 'auditor', 'Auditprotokoll lesen und exportieren'),
)


class AppRole(Base):
    __tablename__ = 'app_roles'
    id = Column(Integer, primary_key=True, autoincrement=False)
    code = Column(String(40), nullable=False, unique=True)
    name = Column(String(100), nullable=False)


@event.listens_for(AppRole.__table__, 'after_create')
def seed_roles(target, connection, **kw):
    connection.execute(target.insert(), [dict(id=i, code=c, name=n) for i, c, n in ROLE_CATALOG])


class ScimGroupRole(Base):
    __tablename__ = 'scim_group_roles'
    group_id = Column(String(36), ForeignKey('scim_groups.id', ondelete='CASCADE'), primary_key=True)
    role_id = Column(Integer, ForeignKey('app_roles.id', ondelete='RESTRICT'), primary_key=True)


class ProcessVersion(Base):
    __tablename__ = 'process_versions'
    id = Column(String(36), primary_key=True)
    number = Column(Integer, nullable=False, unique=True)
    revision = Column(Integer, nullable=False, default=1)
    document = Column(DocumentJSON, nullable=False)
    state = Column(String(12), nullable=False, default='draft')
    editor_id = Column(Integer, ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    created_at = Column(UTCDateTime, nullable=False)
    modified_at = Column(UTCDateTime, nullable=False)
    signature = Column(Text, nullable=True)
    attestation = Column(DocumentJSON, nullable=True)


class ProcessHead(Base):
    __tablename__ = 'process_head'
    id = Column(Integer, primary_key=True, autoincrement=False)
    revision = Column(Integer, nullable=False, default=1)
    active_id = Column(String(36), ForeignKey('process_versions.id', ondelete='RESTRICT'), nullable=True)
    draft_id = Column(String(36), ForeignKey('process_versions.id', ondelete='RESTRICT'), nullable=True)
    next_number = Column(Integer, nullable=False, default=1)


class ProcessRoleBinding(Base):
    __tablename__ = 'process_role_bindings'
    version_id = Column(String(36), ForeignKey('process_versions.id', ondelete='RESTRICT'), primary_key=True)
    branch = Column(String(40), primary_key=True)
    position = Column(Integer, primary_key=True)
    role_id = Column(Integer, ForeignKey('app_roles.id', ondelete='RESTRICT'), primary_key=True)


@event.listens_for(ProcessVersion, 'before_update')
def immutable_signed_version(mapper, connection, target):
    previous = connection.execute(ProcessVersion.__table__.select().where(ProcessVersion.id == target.id)).mappings().one()
    if previous['state'] == 'signed':
        raise ValueError('Signierte Prozessversionen sind unveränderlich.')


@event.listens_for(ProcessVersion, 'before_delete')
def retain_version(mapper, connection, target):
    old = connection.execute(ProcessVersion.__table__.select().where(
        ProcessVersion.id == target.id)).mappings().one()
    if old['state'] != 'draft' or old['signature'] or old['attestation']:
        raise ValueError('Signierte Prozessversionen dürfen nicht gelöscht werden.')
