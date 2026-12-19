"""Explicit adoption of matching legacy snapshots, preserving review evidence."""
from fastapi import HTTPException
from core.audit import record_invoice_change
from models.invoice import Invoice, InvoiceStatus
from models.workflows import Workflows
from processes.standard import standard_document
from processes.store import step_rules, responsible_label

RELATION_RULES = {'creator': 'is_invoice_creator', 'budget_owner': 'is_responsible_in_budget_org_unit',
                  'elected_owner': 'is_responsible_in_voted_org_unit'}


def open_legacy(db):
    return db.query(Invoice).filter(Invoice.process_version_id.is_(None), Invoice.is_archived.is_(False),
        Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED,
                              InvoiceStatus.OUT_PROCESS_CLOSED]))


def match(db, invoice, document):
    actual = db.query(Workflows).filter_by(invoice_id=invoice.id).order_by(Workflows.step_position).all()
    from types import SimpleNamespace
    from processes.store import selected_branch
    from processes.rules import capture_context
    from workflows.top_level_approval import applies
    from workflows.treasury_review import expected_steps
    if (not actual or not invoice.budget or not invoice.budget.org_unit or invoice.amount is None
            or not invoice.currency or invoice.budget_allocations):
        return None
    document_version = document.get('policy_version', 1)
    old_key = invoice.process_branch
    # Current roles cannot establish who acted as treasurer at creation.
    # An unrecorded elected exception would be indistinguishable from a
    # direct EUR send. Do not grant either privilege based on today's roles.
    elected = bool(invoice.budget.org_unit.voted)
    if document_version >= 2 and invoice.is_outgoing:
        if old_key == 'OUTGOING_ELECTED' and not elected:
            return None
        if not old_key and elected and document_version >= 3 and invoice.currency == 'EUR':
            return None
        elected = old_key == 'OUTGOING_ELECTED'
    candidate = selected_branch(document, invoice, elected, treasurer=old_key == 'OUTGOING_TREASURY')
    if old_key and old_key != candidate['key']:
        return None
    version = SimpleNamespace(document=document)
    top = applies(invoice, version)
    if bool(invoice.top_level_approval) != top or invoice.treasury_review_required:
        return None
    sample = SimpleNamespace(is_outgoing=invoice.is_outgoing, amount=invoice.amount, currency=invoice.currency,
        top_level_approval=top, treasury_review_required=False, budget_id=invoice.budget_id,
        process_context=capture_context(db, invoice), budget_allocations=[], process_version=version)
    expected = expected_steps(sample, candidate, document)
    if [s.step_id for s in actual] != [s['id'] for s in expected]:
        return None
    pending = False
    for step, target in zip(actual, expected):
        if target.get('review') or step.review_evidence:
            return None
        if step.completed and (pending or not step.completed_at or not step.completed_by):
            return None
        if not step.completed:
            if step.completed_by or step.completed_at:
                return None
            pending = True
        if document_version >= 2 and step.completed:
            # Missing independence and notification evidence cannot be
            # reconstructed retroactively from a completed legacy flag.
            return None
        rules = {RELATION_RULES[r]: True for r in target['relations']}
        if target['role_ids'] == [2]:
            rules['is_treasurer'] = True
        elif target['role_ids']:
            return None
        if {k:v for k,v in (step.auth_rules or {}).items() if v} != rules:
            return None
    return {**candidate, 'steps': expected}, actual


def summary(db, document=None):
    document = document or standard_document()
    rows = open_legacy(db).order_by(Invoice.created_at, Invoice.id).limit(101).all()
    visible = rows[:100]
    compatible = [row.id for row in visible if match(db, row, document)]
    return {'total': open_legacy(db).count(), 'compatible_ids': compatible,
            'incompatible_ids': [r.id for r in visible if r.id not in compatible], 'more': len(rows) > 100}


def adopt(db, version, ids, actor_id):
    # Global configuration mutex is already held. Take invoices in stable order.
    rows = open_legacy(db).filter(Invoice.id.in_(ids)).order_by(Invoice.id).with_for_update().all()
    if len(rows) != len(ids):
        raise HTTPException(409, 'Ein Bestandsprozess wurde inzwischen geändert. Bitte neu laden.')
    for invoice in rows:
        result = match(db, invoice, version.document)
        if not result:
            raise HTTPException(409, 'Ein Bestandsprozess entspricht nicht der signierten Version. Keine Übernahme durchgeführt.')
        branch, steps = result
        snapshot = [{'id': s.step_id, 'position': s.step_position, 'description': s.description,
                     'action': s.action, 'auth_rules': s.auth_rules, 'completed': s.completed,
                     'completed_by': s.completed_by,
                     'completed_at': s.completed_at.isoformat() if s.completed_at else None} for s in steps]
        # Primary-key positions may have gaps in old templates. New rows retain
        # all actors/timestamps; there are no recalculated financial postings.
        for step in steps:
            db.delete(step)
        db.flush()
        for pos, (old, target) in enumerate(zip(steps, branch['steps']), 1):
            label = responsible_label(db, target)
            db.add(Workflows(invoice_id=invoice.id, step_id=target['id'], step_position=pos,
                description=target['description'], action=target['action'],
                responsible=label if len(label) <= 50 else 'Mehrere Rollen und Zuständigkeiten',
                auth_rules=step_rules(target), completed=old.completed,
                completed_by=old.completed_by, completed_at=old.completed_at))
        invoice.process_version_id, invoice.process_branch = version.id, branch['key']
        invoice.process_version = version
        if version.document.get('policy_version') == 4:
            from processes.rules import capture_context
            invoice.process_context = capture_context(db, invoice)
        db.flush()
        from processes.store import invoice_version
        invoice_version(db, invoice)
        record_invoice_change(db, invoice, actor_id, 'process.legacy_adopted',
                              routing={'process_version_id': version.id, 'previous_workflow': snapshot})
    db.flush()
    return len(rows)
