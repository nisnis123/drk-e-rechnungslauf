"""Import every mapped table for migrations and application startup."""
from models import (  # noqa: F401
    audit, budget, invoice, mail_outbox, organizational_unit, user, incoming_cancellation,
    user_org_unit, group_org_unit, workflows, identity, provisioning, mailbox, process, outgoing, outgoing_cancellation, branding, letterhead, budget_booking, retention, notifications,
)
from models import bank_import, budget_monitoring, invoice_correction  # noqa: F401
from core import budget_monitoring as budget_monitoring_events  # noqa: F401
