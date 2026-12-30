"""User-facing commands describe the action that will actually happen."""
ACTION_LABELS = {
    "SEND2CHECK": "Erstprüfung bestätigen",
    "SEND2CHECK51": "Erstprüfung bestätigen",
    "ASSIGNED": "Erstprüfung bestätigen",
    "INVOICE_OK": "Rechnung freigeben",
    "INVOICE_OK_NOTIFY": "Freigeben und Gremium informieren",
    "CHECKED_BY_BUDGET_OWNER2GL": "Freigeben und an Leitung weitergeben",
    "PENDING_GL_APPROVAL": "Freigabe der Leitung bestätigen",
    "APPROVED_BY_GL_INFO_SENT": "Zur Zahlung weitergeben",
    "CHECKED": "Zur Zahlung weitergeben",
    "MARK_AS_PAID": "Zahlung bestätigen",
    "PENDIG": "Erstprüfung bestätigen",
    "SENT2CUSTOMER": "Freigeben und Versand vormerken",
    "REMINDER_1_SENT": "1. Erinnerung zum Versand vormerken",
    "REMINDER_2_SENT": "2. Erinnerung zum Versand vormerken",
    "DUNNING": "Mahnverfahren dokumentieren",
    "PROCESS_CLOSED": "Vorgang abschließen",
}


def action_label(step, invoice=None):
    from core.customer_refunds import delivery_action
    from core.payment_detection import collection_step
    if action := delivery_action(invoice, step):
        return action
    if getattr(invoice, 'bank_review', None):
        if step.step_id == 'BUDGET_APPROVAL':
            return 'Rechnung sachlich freigeben'
        if step.step_id == 'MARK_AS_PAID':
            return 'Kontoauszug prüfen'
    if invoice is not None and collection_step(invoice, step):
        return 'Lastschrifteinzug bestätigen'
    if 'role_ids' in (getattr(step, 'auth_rules', None) or {}):
        return step.action
    return ACTION_LABELS.get(step.step_id, step.action)
