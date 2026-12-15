"""Real row-lock races for grouped invoice intake and original selection."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
import hashlib
import asyncio
from threading import Barrier
import time
from unittest.mock import patch
from uuid import uuid4

from fastapi import Response
from fastapi.testclient import TestClient


def verify():
    import database
    from app.app import app
    from core.browser_sessions import create_session, new_identity, utcnow
    from core.config import settings
    from core.incoming_documents import IncomingDocument
    from core.mailbox_cases import auto_group
    from models.audit import AuditEvent, BudgetEntry
    from models.budget import Budget
    from models.identity import AppConfiguration
    from models.invoice import Invoice
    from models.mailbox import InboxDocument, InboxMessage
    from models.organizational_unit import OrganizationalUnit
    from models.user import User
    from models.user_org_unit import UserOrgUnit
    from processes.store import activate, create_draft

    metadata = dict(rechnungsnummer='BUNDLE-RACE-' + uuid4().hex[:12], rechnungsdatum='2026-10-23',
        lieferant_name='Synthetic Supplier', kunde_name='Synthetic Recipient', steuernummer='123/456/789',
        waehrung='EUR', gesamtbetrag_brutto='10.00', zahlbetrag='10.00')

    def checked(data, filename):
        return IncomingDocument(data, filename, '.pdf' if filename.endswith('.pdf') else '.xml',
            b'<embedded/>' if filename.endswith('.pdf') else data, metadata,
            {'status': 'gueltig', 'partial_profile': False, 'input_sha256': hashlib.sha256(data).hexdigest()}, 'synthetic')

    with database.SessionLocal() as db:
        user = User(keycloak_id=str(uuid4()), username='bundle-race-' + uuid4().hex,
                    email='bundle-race@example.org', is_active=True)
        org = OrganizationalUnit(name='Synthetic bundle race')
        db.add_all([user, org]); db.flush()
        config = db.get(AppConfiguration, 1)
        # Exercise the scoped document query and its PostgreSQL row locks too.
        db.add(UserOrgUnit(user_id=user.id, org_unit_id=org.id, responsible=True))
        identity = new_identity(db, config.active_provider, user.keycloak_id, user, roles=['admin'])
        version = create_draft(db, user.id)
        activate(db, version, identity, int(time.time()))
        response = Response()
        create_session(db, identity, config.active_provider, {'roles': []},
                       {'refresh_token': 'test-only', 'expires_in': 300}, response)
        cookie = response.headers['set-cookie'].split(';')[0]
        budget = Budget(name='Synthetic bundle budget', org_unit_id=org.id, total_amount=100,
            remaining_amount=100, outgoing_amount=0, start_date=datetime(2026, 1, 1), end_date=datetime(2026, 12, 31))
        db.add(budget); db.flush()
        message_id = str(uuid4())
        db.add(InboxMessage(id=message_id, source_key='bundle-race', remote_key=message_id,
            remote_id=message_id, subject='Synthetic bundle', imported_at=utcnow(), status='review'))
        db.flush()
        rows = []
        for filename in ('invoice.pdf', 'invoice.xml'):
            data = (b'%PDF-' if filename.endswith('.pdf') else b'<invoice/>') + filename.encode()
            result = checked(data, filename)
            row = InboxDocument(id=str(uuid4()), message_id=message_id, filename=filename,
                media_type='application/pdf' if filename.endswith('.pdf') else 'application/xml', content=data,
                sha256=hashlib.sha256(data).hexdigest(), budget_id=budget.id, status='assigned', version=1,
                extracted={'metadata': metadata, 'validation_report': result.report}, created_at=utcnow(), modified_at=utcnow())
            db.add(row); rows.append(row)
        db.flush(); auto_group(rows); db.commit()
        budget_id = budget.id
        sources = [(r.id, r.version) for r in rows]

    with TestClient(app, base_url=settings.APP_PUBLIC_URL, raise_server_exceptions=False,
                    headers={'Origin': settings.APP_PUBLIC_URL, 'Cookie': cookie}) as client:
        barrier = Barrier(2)
        async def delayed_check(data, filename):
            await asyncio.to_thread(barrier.wait, 15)
            return checked(data, filename)
        def convert(source):
            id, version = source
            return client.post('/api/v1/inbox/documents/' + id + '/invoice', json={
                'version': version, 'reviewed': True, 'invoice': {
                    'invoice_number': metadata['rechnungsnummer'], 'supplier_name': metadata['lieferant_name'],
                    'description': 'Synthetic bundle race', 'invoice_date': '2026-10-23',
                    'amount': '10', 'currency': 'EUR', 'budget_id': budget_id, 'is_outgoing': False}})
        with patch('api.inbox.check_incoming', side_effect=delayed_check), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(convert, sources))
        assert sorted(r.status_code for r in results) == [201, 409], [(r.status_code, r.text) for r in results]
        invoice_id = next(r.json()['invoice_id'] for r in results if r.status_code == 201)
        with database.SessionLocal() as db:
            assert {r.invoice_id for r in db.query(InboxDocument).filter_by(message_id=message_id)} == {invoice_id}
            assert db.get(Budget, budget_id).remaining_amount == Decimal('90')
            assert db.query(BudgetEntry).filter_by(invoice_id=invoice_id).count() == 1
            selected = db.get(Invoice, invoice_id).document_data['mailbox_source_id']
        target = next(id for id, _ in sources if id != selected)
        barrier = Barrier(2)
        def switch(_):
            return client.put(f'/api/v1/inbox/invoices/{invoice_id}/source', headers={'If-Match': '1'}, json={
                'document_id': target, 'reason': 'Synthetic concurrent selection', 'reviewed': True})
        with patch('api.inbox_bundles.check_incoming', side_effect=delayed_check), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(switch, range(2)))
        assert sorted(r.status_code for r in results) == [200, 409], [(r.status_code, r.text) for r in results]
        with database.SessionLocal() as db:
            assert db.get(Invoice, invoice_id).document_data['mailbox_source_id'] == target
            assert db.get(Budget, budget_id).remaining_amount == Decimal('90')
            assert db.query(AuditEvent).filter_by(entity_id=str(invoice_id), action='invoice.source_changed').count() == 1
    print('PASS: Gleichzeitige Erfassung von XML und ZUGFeRD erzeugt einen Vorgang und eine Budgetbuchung; gleichzeitiger Quellenwechsel erfolgt einmal mit Versionskonflikt für den zweiten Versuch.')
