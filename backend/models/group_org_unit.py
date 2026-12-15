"""Local responsibility mapping; SCIM remains the source of group membership."""
from sqlalchemy import Boolean, Column, ForeignKey, Integer, String
from database import Base


class GroupOrgUnit(Base):
    __tablename__ = 'group_org_units'
    group_id = Column(String(36), ForeignKey('scim_groups.id', ondelete='RESTRICT'), primary_key=True)
    org_unit_id = Column(Integer, ForeignKey('organizational_units.id', ondelete='CASCADE'), primary_key=True)
    responsible = Column(Boolean, nullable=False, default=False)
