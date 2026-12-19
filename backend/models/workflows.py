from sqlalchemy import Column, Integer, text, String, ForeignKey, Boolean, Text
from sqlalchemy.orm import relationship
from core.db_types import UTCDateTime as DateTime, DocumentJSON as JSON
from database import Base
class Workflows(Base):
    __tablename__ = "workflows"
    invoice_id = Column(ForeignKey("invoices.id"), primary_key=True)
    step_id = Column(String(50), primary_key=True)
    step_position = Column(Integer, primary_key=True)
    description = Column(Text, nullable=False)
    responsible = Column(String(50), nullable=False)
    action = Column(String(50), nullable=False)

    auth_rules = Column(JSON, nullable=False, default=dict, server_default=text("('{}')"))
    review_evidence = Column(JSON, nullable=True)

    @property
    def invoice_version(self):
        return self.invoice.version

    @property
    def process_version_number(self):
        return self.invoice.process_version.number if self.invoice.process_version else None

    completed = Column(Boolean, default=False)
    completed_at = Column(DateTime(timezone=True))
    completed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # Beziehung zurück zur Rechnung
    invoice = relationship("Invoice", back_populates="workflows")
    def __repr__(self):
        """String-Repräsentation des Workflows für Debugging."""
        return f"Workflow(invoice_id={self.invoice_id}, step='{self.workflow_step}', completed={self.completed})"
