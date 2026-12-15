"""Concurrent routing and rollback checks in the caller's disposable database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from fastapi import Response


def verify():
    import database
    from app.app import app
    from api.invoices import create_invoice_record
    from core.browser_sessions import create_session, new_identity
    from core.config import settings
    from models.identity import AppConfiguration
    from models.budget import Budget
    from models.invoice import Invoice
    from models.user import User
    from models.audit import AuditEvent, BudgetEntry
    from models.workflows import Workflows
    from schema.invoice import InvoiceCreate

    with database.SessionLocal() as db:
        config = db.get(AppConfiguration, 1)
        user = db.get(User, 1)
        identity = new_identity(db, config.active_provider, str(uuid4()), user, roles=['secretary', 'treasurer'])
        response = Response()
        create_session(db, identity, config.active_provider, {'roles': []},
                       {'refresh_token': 'synthetic-test-only', 'expires_in': 300}, response)
        budget = Budget(name='Routing target', org_unit_id=1, total_amount=1000, remaining_amount=1000,
                        outgoing_amount=0, start_date=datetime(2026, 1, 1), end_date=datetime(2026, 12, 31))
        db.add(budget); db.flush()
        invoice = create_invoice_record(db, InvoiceCreate(invoice_number='AI-RACE-' + uuid4().hex[:8],
            amount='119.00', description='Synthetic routing race', currency='EUR',
            supplier_name='Synthetic supplier', invoice_date=datetime(2026, 10, 22), budget_id=1, is_outgoing=False), 1, True,
            file_blob=b'unchanged-original')
        db.commit()
        invoice_id, budget_id = invoice.id, budget.id
        source_balance = db.get(Budget, 1).remaining_amount
        cookie = response.headers['set-cookie'].split(';')[0]
    headers = {'Origin': settings.APP_PUBLIC_URL, 'Cookie': cookie, 'If-Match': '1'}
    with TestClient(app, base_url=settings.APP_PUBLIC_URL, raise_server_exceptions=False) as client:
        def change(_):
            return client.put(f'/api/v1/invoices/{invoice_id}/assignment', headers=headers,
                              json={'budget_id': budget_id, 'reason': 'Synthetic correction'})
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(change, range(4)))
        assert sorted(r.status_code for r in results) == [200, 409, 409, 409], [(r.status_code, r.text) for r in results]
        with database.SessionLocal() as db:
            assert db.get(Budget, 1).remaining_amount == source_balance + Decimal('119.00')
            assert db.get(Budget, budget_id).remaining_amount == Decimal('881.00')
            invoice = db.get(Invoice, invoice_id)
            assert invoice.version == 2 and invoice.file_blob == b'unchanged-original'
            assert db.query(BudgetEntry).filter_by(invoice_id=invoice_id).count() == 3
            count = db.query(Workflows).filter_by(invoice_id=invoice_id).count()
            events = db.query(AuditEvent).filter_by(entity_type='invoice', entity_id=str(invoice_id)).count()
        with patch('api.invoice_routing.Workflow.init', side_effect=RuntimeError('Synthetic rollback')):
            result = client.put(f'/api/v1/invoices/{invoice_id}/assignment', headers={**headers, 'If-Match': '2'},
                                json={'budget_id': 1, 'reason': 'Rollback test'})
        assert result.status_code == 500, result.text
        with database.SessionLocal() as db:
            assert db.get(Budget, budget_id).remaining_amount == Decimal('881.00')
            assert db.get(Invoice, invoice_id).budget_id == budget_id
            assert db.get(Invoice, invoice_id).version == 2
            assert db.query(BudgetEntry).filter_by(invoice_id=invoice_id).count() == 3
            assert db.query(Workflows).filter_by(invoice_id=invoice_id).count() == count
            assert db.query(AuditEvent).filter_by(entity_type='invoice', entity_id=str(invoice_id)).count() == events
    print('PASS: Vier parallele Budgetkorrekturen buchen genau einmal; Fehler rollt Budget, Workflow und Audit gemeinsam zurück.')
