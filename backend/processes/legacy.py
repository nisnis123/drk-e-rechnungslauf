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
    if not actual:
        return None
    for candidate in document['branches']:
        if (candidate['key'] == 'OUTGOING_INVOICE') != bool(invoice.is_outgoing):
            continue
        expected = candidate['steps']
        if [s.step_id for s in actual] != [s['id'] for s in expected]:
            continue
        consistent = True
        for step, target in zip(actual, expected):
            rules = {RELATION_RULES[r]: True for r in target['relations']}
            if target['role_ids'] == [2]:
                rules['is_treasurer'] = True
            elif target['role_ids']:
                consistent = False
                break
            if {k:v for k,v in (step.auth_rules or {}).items() if v} != rules:
                consistent = False
                break
        if consistent:
            return candidate, actual
    return None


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
        record_invoice_change(db, invoice, actor_id, 'process.legacy_adopted',
                              routing={'process_version_id': version.id, 'previous_workflow': snapshot})
    db.flush()
    return len(rows)
