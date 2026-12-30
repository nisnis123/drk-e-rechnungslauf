"""Feature entitlement and delivery evidence for buyer-issued invoices."""
from typing import Literal

from core.browser_sessions import utcnow
from core.correspondence import formal_letter

SelfBillingMode = Literal['disabled', 'treasurer', 'all']
MAIL_PURPOSE = 'SELF_BILLING'


def default_delivery_mail(invoice):
    number = invoice.invoice_number
    return {'subject': f'Gutschrift nach § 14 UStG {number}', 'body': formal_letter(
        f'im Anhang übersenden wir Ihnen die Gutschrift {number} für die von Ihnen erbrachte Leistung.',
        sender=invoice.customer_name)}


def mode(config) -> SelfBillingMode:
    value = (config.organization or {}).get('self_billing_mode')
    return value if value in ('disabled', 'treasurer', 'all') else 'disabled'


def may_create(config, roles):
    setting = mode(config)
    return setting == 'all' or (setting == 'treasurer' and 'treasurer' in roles)


def requires_delivery(invoice):
    from core.customer_refunds import reference
    return bool(invoice.is_self_billed or reference(invoice))


def delivery(invoice):
    return (invoice.dispatch_data or {}).get('self_billing_delivery') or {}


def delivery_role(db, invoice, actor, roles, *, direct_only=False):
    from core.customer_refunds import reference
    from workflows.action_validaton_utils import ActionValidationUtils
    return 'treasurer' in roles or bool(reference(invoice) and ActionValidationUtils(
        db, actor, invoice, None, False).is_responsible_in_budget_org_unit(direct_only=direct_only))


def set_delivery(invoice, evidence):
    invoice.dispatch_data = {**(invoice.dispatch_data or {}), 'self_billing_delivery': evidence}


def accept_delivery(db, invoice, mail):
    from core.audit import record_invoice_change

    evidence = delivery(invoice)
    if requires_delivery(invoice) and evidence.get('mail_id') == mail.id and not evidence.get('at'):
        from core.customer_refunds import delivered, reference
        timestamp = mail.sent_at or utcnow()
        set_delivery(invoice, {**evidence, 'at': timestamp.isoformat()})
        delivered(db, invoice, evidence.get('actor_id'), timestamp, sent_mail=mail)
        record_invoice_change(db, invoice, None, 'invoice.customer_refund_delivered' if reference(invoice) else 'invoice.self_billing_delivered', sent_mail=mail)
