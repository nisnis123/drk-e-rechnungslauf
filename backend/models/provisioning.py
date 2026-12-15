"""SCIM resources retain historical identity references after deprovisioning."""
from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, UniqueConstraint
from core.db_types import UTCDateTime as DateTime, DocumentJSON as JSON
from database import Base
from sqlalchemy.orm import relationship


class ScimCredential(Base):
    __tablename__ = "scim_credentials"
    id = Column(String(36), primary_key=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    provider_key = Column(String(64), nullable=False, index=True)
    provider_revision = Column(String(36), nullable=False)
    label = Column(String(80), nullable=False)
    created_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    revoked_at = Column(DateTime, nullable=True)
    last_used_at = Column(DateTime, nullable=True)


class ScimUser(Base):
    __tablename__ = "scim_users"
    id = Column(String(36), primary_key=True)
    identity_id = Column(String(36), ForeignKey("user_identities.id", ondelete="RESTRICT"), nullable=False, index=True)
    provider_key = Column(String(64), nullable=False)
    external_id = Column(String(36), nullable=False)
    external_key = Column(String(64), nullable=True)
    user_name = Column(String(255), nullable=False)
    name_key = Column(String(64), nullable=True)
    display_name = Column(String(255), nullable=True)
    name = Column(JSON, nullable=False, default=dict)
    emails = Column(JSON, nullable=False, default=list)
    version = Column(Integer, nullable=False, default=1)
    deleted = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False)
    modified_at = Column(DateTime, nullable=False)
    __table_args__ = (
        UniqueConstraint("provider_key", "name_key", name="uq_scim_username"),
        UniqueConstraint("provider_key", "external_key", name="uq_scim_user_external"),
    )


class ScimGroup(Base):
    __tablename__ = "scim_groups"
    id = Column(String(36), primary_key=True)
    provider_key = Column(String(64), nullable=False)
    external_id = Column(String(36), nullable=True)
    external_key = Column(String(64), nullable=True)
    display_name = Column(String(255), nullable=False)
    name_key = Column(String(64), nullable=True)
    legacy_mapped_roles = Column('mapped_roles', JSON, nullable=False, default=list)
    role_bindings = relationship('ScimGroupRole', cascade='all, delete-orphan', lazy='selectin')

    @property
    def mapped_roles(self):
        from models.process import ROLE_CATALOG
        names = {i: code for i, code, _ in ROLE_CATALOG}
        return sorted(names[b.role_id] for b in self.role_bindings)

    @mapped_roles.setter
    def mapped_roles(self, values):
        from models.process import ROLE_CATALOG, ScimGroupRole
        identifiers = {code: i for i, code, _ in ROLE_CATALOG}
        existing = {binding.role_id: binding for binding in self.role_bindings}
        self.role_bindings = [existing.get(identifiers[code]) or ScimGroupRole(role_id=identifiers[code])
                              for code in sorted(set(values))]
    version = Column(Integer, nullable=False, default=1)
    deleted = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False)
    modified_at = Column(DateTime, nullable=False)
    __table_args__ = (
        UniqueConstraint("provider_key", "name_key", name="uq_scim_group_name"),
        UniqueConstraint("provider_key", "external_key", name="uq_scim_group_external"),
    )


class ScimMembership(Base):
    __tablename__ = "scim_memberships"
    group_id = Column(String(36), ForeignKey("scim_groups.id", ondelete="RESTRICT"), primary_key=True)
    user_id = Column(String(36), ForeignKey("scim_users.id", ondelete="RESTRICT"), primary_key=True)


class SecurityEvent(Base):
    __tablename__ = "security_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    occurred_at = Column(DateTime, nullable=False, index=True)
    actor_type = Column(String(16), nullable=False)
    actor_id = Column(String(64), nullable=True)
    actor_name = Column(String(255), nullable=True)
    action = Column(String(80), nullable=False)
    target_id = Column(String(64), nullable=True)
    provider_key = Column(String(64), nullable=True)
    details = Column(JSON, nullable=False, default=dict)
