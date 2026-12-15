"""Instance appearance; image bytes are not loaded with public settings."""
from sqlalchemy import Boolean, Column, Integer, LargeBinary, String
from sqlalchemy.orm import deferred
from database import Base


class BrandingConfiguration(Base):
    __tablename__ = "branding_configuration"
    id = Column(Integer, primary_key=True, autoincrement=False)
    revision = Column(Integer, nullable=False, default=1)
    drk_branding = Column(Boolean, nullable=False, default=False)
    background_hash = Column(String(64), nullable=True)
    background = deferred(Column(LargeBinary, nullable=True))
    organization_line_1 = Column(String(100), nullable=False, default="")
    organization_line_2 = Column(String(100), nullable=False, default="")
    organization_line_3 = Column(String(100), nullable=False, default="")
    show_organization_name = Column(Boolean, nullable=False, default=True)
    accent_color = Column(String(7), nullable=False, default="#e60005")
    login_theme = Column(String(6), nullable=False, default="dark")
    login_tint = Column(Boolean, nullable=False, default=False)
    logo_light_hash = Column(String(64), nullable=True)
    logo_light = deferred(Column(LargeBinary, nullable=True))
    logo_dark_hash = Column(String(64), nullable=True)
    logo_dark = deferred(Column(LargeBinary, nullable=True))
