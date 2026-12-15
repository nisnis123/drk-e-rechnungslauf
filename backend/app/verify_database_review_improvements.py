"""PostgreSQL contracts for migration races and the indexed audit stream."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4


def verify():
    import database
    from api.audit import filtered, present, events
    from core.audit import record_invoice_change
    from core.browser_sessions import get_configuration, utcnow
    from models.audit import AuditEvent
    from models.invoice import Invoice, InvoiceStatus
    from models.user import User
    from models.workflows import Workflows
    from processes.store import invoice_version
    from workflows.approval_policy import independent_review_permission
    from workflows.treasury_review import reconcile
    from workflows.workflows import Workflow

    with database.SessionLocal() as db:
        actor = User(keycloak_id=str(uuid4()), username='review-' + uuid4().hex,
            first_name='Synthetische', last_name='Kassenprüfung', email='review@example.org', is_active=True)
        db.add(actor); db.flush()
        invoice = Invoice(invoice_number='REVIEW-' + uuid4().hex, description='Synthetic stuck process',
            amount=10, currency='EUR', budget_id=1, creator_id=actor.id, is_outgoing=False,
            status=InvoiceStatus.CONFIRMED_BY_BUDGET_OWNER)
        db.add(invoice); db.flush(); Workflow(invoice, db).init()
        budget = db.query(Workflows).filter_by(invoice_id=invoice.id, step_id='BUDGET_APPROVAL').one()
        budget.completed, budget.completed_by, budget.completed_at = True, actor.id, utcnow()
        record_invoice_change(db, invoice, actor.id, 'workflow.BUDGET_APPROVAL')
        version, _ = invoice_version(db, invoice)
        signature, invoice_id, actor_id, subject = version.signature, invoice.id, actor.id, actor.keycloak_id
        evidence = budget.completed_at
        db.commit()

    def migrate(_):
        with database.SessionLocal() as db:
            get_configuration(db, locked=True)
            result = reconcile(db)
            db.commit()
            return result

    with patch('workflows.treasury_review.treasury_members', return_value={('user', actor_id)}):
        with ThreadPoolExecutor(max_workers=4) as pool:
            assert sum(pool.map(migrate, range(4))) == 1
    with database.SessionLocal() as db:
        invoice = db.get(Invoice, invoice_id)
        version, _ = invoice_version(db, invoice)
        assert version.signature == signature
        steps = db.query(Workflows).filter_by(invoice_id=invoice_id).order_by(Workflows.step_position).all()
        assert [s.step_id for s in steps] == ['BUDGET_APPROVAL', 'LEAD_APPROVAL', 'MARK_AS_PAID']
        assert steps[0].completed_by == actor_id and steps[0].completed_at == evidence
        assert not independent_review_permission(db, invoice, steps[1], actor_id)[0]
        assert not independent_review_permission(db, invoice, steps[2], actor_id)[0]
        steps[1].completed, steps[1].completed_by, steps[1].completed_at = True, 1, utcnow()
        db.flush()
        assert independent_review_permission(db, invoice, steps[2], actor_id)[0]
        assert db.query(AuditEvent).filter_by(entity_type='invoice', entity_id=str(invoice_id),
            action='process.treasury_review_required').count() == 1
        db.commit()
        query, stream = filtered(db, 'review-', 'invoice', '', '', None, None, invoice_id)
        rows = [present(r) for r in query.order_by(stream.c.id).all()]
        assert len(rows) == 2 and rows[0]['actor_name'] == 'Synthetische Kassenprüfung'
        assert any(c['field'] == 'treasury_review_required' and c['after'] is True for c in rows[1]['changes'])
        result = events(q='', category='invoice', actor='', action='', since=None, until=None,
            invoice_id=invoice_id, skip=0, limit=25, export='csv', db=db, token={'sub': subject})
        assert result.body.startswith(b'\xef\xbb\xbf') and 'Kassenprüfung' in result.body.decode()
    print('PASS: Vier parallele Bestandsmigrationen ergänzen genau eine unabhängige Leitungsfreigabe; Signatur und Freigaben bleiben erhalten. Auditfilter, Namenssnapshot, JSONB-Differenzen und CSV-Export funktionieren auf PostgreSQL.')
