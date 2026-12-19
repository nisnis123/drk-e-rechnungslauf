from sqlalchemy import Column, Integer, Boolean, ForeignKey, Date
from sqlalchemy.orm import relationship
from database import Base

class UserOrgUnit(Base):
    __tablename__ = "user_org_units"
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    org_unit_id = Column(Integer, ForeignKey("organizational_units.id", ondelete="CASCADE"), nullable=False)
    responsible = Column(Boolean, default=False)

    valid_from = Column(Date, nullable=True)
    valid_until = Column(Date, nullable=True)

    # Beziehungen
    user = relationship("User", back_populates="user_org_units", passive_deletes=True)
    org_unit = relationship("OrganizationalUnit", back_populates="user_org_units")  
