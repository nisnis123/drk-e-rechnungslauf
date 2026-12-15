"""Local configuration, external identities and opaque browser sessions."""
from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import VARCHAR

from core.db_types import UTCDateTime as DateTime, DocumentJSON as JSON
from database import Base


class AppConfiguration(Base):
    __tablename__ = "app_configuration"
    id = Column(Integer, primary_key=True)
    revision = Column(Integer, nullable=False, default=1)
    active_provider = Column(JSON, nullable=True)
    candidate_provider = Column(JSON, nullable=True)
    organization = Column(JSON, nullable=False, default=dict)


class UserIdentity(Base):
    __tablename__ = "user_identities"
    id = Column(String(36), primary_key=True)
    provider_key = Column(String(64), nullable=False)
    subject = Column(String(255).with_variant(VARCHAR(255, collation="utf8mb4_0900_bin"), "mysql").with_variant(String(255, collation="C"), "postgresql"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    local_roles = Column(JSON, nullable=False, default=list)
    active = Column(Boolean, nullable=False, default=True)
    __table_args__ = (UniqueConstraint("provider_key", "subject", name="uq_identity_provider_subject"),)


class BrowserSession(Base):
    __tablename__ = "browser_sessions"
    token_hash = Column(String(64), primary_key=True)
    identity_id = Column(String(36), ForeignKey("user_identities.id", ondelete="RESTRICT"), nullable=False, index=True)
    provider_revision = Column(String(36), nullable=False)
    provider_roles = Column(JSON, nullable=False, default=list)
    tokens_encrypted = Column(Text, nullable=False)
    refresh_after = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    last_seen_at = Column(DateTime, nullable=False)


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    state_hash = Column(String(64), primary_key=True)
    browser_hash = Column(String(64), nullable=False)
    provider_revision = Column(String(36), nullable=False)
    purpose = Column(String(16), nullable=False)
    actor_session_hash = Column(String(64), nullable=True)
    actor_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    verifier_encrypted = Column(Text, nullable=False)
    nonce = Column(String(64), nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    consumed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False)
    client_hash = Column(String(64), nullable=False, index=True)
    proof = Column(JSON, nullable=True)
    tokens_encrypted = Column(Text, nullable=True)
