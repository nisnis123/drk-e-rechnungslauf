"""Explicit registry for public API modules, shared by every startup path."""
from api import (
    branding, budget_bookings, budgets, dashboard, e_invoices_incoming,
    e_invoices_outgoing, identity, inbox, invoice_routing, invoices, issuer,
    letterhead, local_ai, notification_settings, mail_outbox, mailbox_admin, ocr, org_units,
    outgoing_workspace, process_admin, provisioning_admin, retention, scim,
    users, workflows, workspace, inbox_bundles, audit, outgoing_cancellation, incoming_cancellations,
)
from api import bank_import, budget_monitoring, budget_plans, invoice_corrections, self_billing

API_ROUTERS = tuple(module.router for module in (
    bank_import, budget_plans, budget_monitoring, invoice_corrections, self_billing,
    users, invoices, budgets, budget_bookings, org_units, dashboard, workflows,
    e_invoices_incoming, e_invoices_outgoing, issuer, outgoing_workspace,
    branding, letterhead, ocr, workspace, identity, process_admin, retention,
    scim, provisioning_admin, mailbox_admin, inbox, mail_outbox, local_ai,
    invoice_routing, notification_settings, inbox_bundles, audit, outgoing_cancellation, incoming_cancellations,
))
