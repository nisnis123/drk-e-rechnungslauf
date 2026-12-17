"""Real PostgreSQL races for durable numbers and duplicate invoice submissions."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import hashlib
import json
from uuid import uuid4
from unittest.mock import patch
from fastapi import Response
from fastapi.testclient import TestClient


def verify():
    import database
    from app.app import app
    from core.browser_sessions import create_session, new_identity
    from core.config import settings
    from core.invoice_document import IssuerProfile
    from models.identity import AppConfiguration
    from models.user import User
    from models.invoice import Invoice
    from models.budget import Budget
    from models.outgoing import OutgoingNumber, Recipient
    from tests.invoice_samples import invoice_data, mock_generated

    with database.SessionLocal() as db:
        config = db.get(AppConfiguration, 1)
        identity = new_identity(db, config.active_provider, str(uuid4()), db.get(User, 1), roles=['treasurer'])
        response = Response()
        create_session(db, identity, config.active_provider, {'roles': []}, {'refresh_token': 'test-only', 'expires_in': 300}, response)
        cookie = response.headers['set-cookie'].split(';')[0]
        source = invoice_data()
        config.organization = {**config.organization, 'issuer': IssuerProfile.model_validate({k: v for k, v in source.items() if k in IssuerProfile.model_fields}).model_dump(mode='json')}
        config.revision += 1
        db.commit()
        revision = config.revision
        before_amount = db.get(Budget, 1).outgoing_amount
    with TestClient(app, base_url=settings.APP_PUBLIC_URL, raise_server_exceptions=False,
                    headers={'Origin': settings.APP_PUBLIC_URL, 'Cookie': cookie}) as client:
        def reserve(key):
            return client.post('/api/v1/outgoing/number', json={'key': key, 'budget_id': 1, 'invoice_date': source['rechnungsdatum']})
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(reserve, [str(uuid4()) for _ in range(12)]))
        assert all(r.status_code == 200 for r in results), [(r.status_code, r.text) for r in results]
        assert len({r.json()['number'] for r in results}) == 12
        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=4) as pool:
            repeats = list(pool.map(reserve, [key] * 4))
        assert all(r.status_code == 200 for r in repeats), [(r.status_code, r.text) for r in repeats]
        assert len({r.json()['number'] for r in repeats}) == 1
        source['rechnungsnummer'] = repeats[0].json()['number']
        payload = {'document': source, 'budget_id': 1, 'format': 'xrechnung', 'issuer_revision': revision, 'save_recipient': True}
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            with ThreadPoolExecutor(max_workers=4) as pool:
                saves = list(pool.map(lambda _: client.post('/api/v1/outgoing-e-invoices/invoice', json=payload), range(4)))
        assert sorted(r.status_code for r in saves) == [201, 409, 409, 409], [(r.status_code, r.text) for r in saves]
        with database.SessionLocal() as db:
            assert db.query(Invoice).filter_by(invoice_number=source['rechnungsnummer']).count() == 1
            assert db.query(OutgoingNumber).filter(OutgoingNumber.invoice_id.is_not(None)).count() == 1
            assert db.query(Recipient).count() == 1
            assert db.get(Budget, 1).outgoing_amount == before_amount + Decimal('119.00')
        contact = client.get('/api/v1/outgoing/recipients').json()['items'][0]
        updated_data = {**contact['data'], 'kunde_name': 'Concurrent contact update'}
        update = {'budget_id': contact['budget_id'], 'revision': contact['revision'], 'data': updated_data}
        with ThreadPoolExecutor(max_workers=4) as pool:
            edits = list(pool.map(lambda _: client.put(f"/api/v1/outgoing/recipients/{contact['id']}", json=update), range(4)))
        assert sorted(r.status_code for r in edits) == [200, 409, 409, 409], [(r.status_code, r.text) for r in edits]
        with database.SessionLocal() as db:
            assert db.query(Invoice).filter_by(invoice_number=source['rechnungsnummer']).one().document_data['kunde_name'] == source['kunde_name']
        print('PASS: Gleichzeitige Adressänderung liefert einmal Erfolg und dreimal Konflikt; Rechnungssnapshot bleibt unverändert.')
        # The original-document intake uses the same lock discipline.
        from core.invoice_document import InvoiceDocument
        from core.invoice_xml import ubl
        from core.einvoice_extract import extract_xml
        incoming = invoice_data(rechnungsnummer='INCOMING-RACE-' + uuid4().hex[:8])
        content = ubl(InvoiceDocument(**incoming))
        result = extract_xml(content)
        result['pruefbericht'] = {'status': 'gueltig', 'scope': 'xml', 'xml_valid': True,
            'input_sha256': hashlib.sha256(content).hexdigest(), 'report_sha256': 'a' * 64,
            'validator_manifest_sha256': 'b' * 64, 'partial_profile': False}
        result['validierungs_status'] = 'gueltig'
        body = {'reviewed': True, 'invoice': {'invoice_number': incoming['rechnungsnummer'],
            'description': 'Concurrent original intake', 'amount': '119.00', 'currency': 'EUR',
            'supplier_name': incoming['lieferant_name'], 'invoice_date': incoming['rechnungsdatum'],
            'budget_id': 1, 'is_outgoing': False}}
        with patch('core.incoming_documents.process_document', return_value=result):
            with ThreadPoolExecutor(max_workers=4) as pool:
                captures = list(pool.map(lambda _: client.post('/api/v1/incoming-e-invoices/invoice',
                    files={'datei': ('source.xml', content, 'application/xml')}, data={'data': json.dumps(body)}), range(4)))
        assert sorted(r.status_code for r in captures) == [201, 409, 409, 409], [(r.status_code, r.text) for r in captures]
        # Different budgets do not share a budget-row lock: the database's
        # supplier identity must still permit only one financial reservation.
        from core.incoming_documents import FIELD_MAP
        from models.audit import BudgetEntry
        from models.invoice import InvoiceStatus
        with database.SessionLocal() as db:
            original_budget = db.get(Budget, 1)
            another = Budget(name='Synthetic duplicate race', org_unit_id=original_budget.org_unit_id,
                total_amount=10000, remaining_amount=10000, outgoing_amount=0,
                start_date=original_budget.start_date, end_date=original_budget.end_date)
            db.add(another)
            db.commit()
            budget_ids = [1, another.id]
            before = {bid: db.get(Budget, bid).remaining_amount for bid in budget_ids}
        race_body = {**body['invoice'], **{target: result['metadaten'][key] for key, target in FIELD_MAP.items()
                     if result['metadaten'].get(key) is not None}, 'invoice_number': 'SUPPLIER-RACE-' + uuid4().hex[:8]}
        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = list(pool.map(lambda bid: client.post('/api/v1/invoices/',
                json={**race_body, 'budget_id': bid}), budget_ids))
        assert sorted(r.status_code for r in attempts) == [201, 409], [(r.status_code, r.text) for r in attempts]
        saved = next(r.json() for r in attempts if r.status_code == 201)
        with database.SessionLocal() as db:
            for bid in budget_ids:
                assert db.get(Budget, bid).remaining_amount == before[bid] - (Decimal('119') if bid == saved['budget_id'] else 0)
            assert db.query(BudgetEntry).filter_by(invoice_id=saved['id']).count() == 1
        independent = client.post('/api/v1/invoices/', json={**race_body, 'budget_id': 1,
            'supplier_name': 'Independent supplier', 'vat_id': 'DE987654321', 'tax_number': None})
        assert independent.status_code == 201, independent.text
        withdrawn = client.delete(f"/api/v1/invoices/{saved['id']}", headers={'If-Match': '1'})
        assert withdrawn.status_code == 204, withdrawn.text
        # A withdrawn invoice releases its number, but still requires a reviewed retry.
        replacement = {**race_body, 'budget_id': saved['budget_id']}
        blocked = client.post('/api/v1/invoices/', json=replacement)
        assert blocked.status_code == 409, blocked.text
        probe = client.post('/api/v1/incoming-e-invoices/duplicate-check', json=replacement)
        assert probe.status_code == 200, probe.text
        report = probe.json()['report']
        assert report['blocked'] and 'retry' in report['choices'], report
        assert [m['id'] for m in report['matches']] == [saved['id']], report
        retry = client.post('/api/v1/invoices/', json={**replacement, 'duplicate_decision': {
            'kind': 'retry', 'reason': 'Abgebrochenen Vorgang geprüft und erneut erfasst',
            'fingerprint': report['fingerprint']}})
        assert retry.status_code == 201, retry.text
        with database.SessionLocal() as db:
            assert db.get(Invoice, saved['id']).status == InvoiceStatus.REJECTED
            assert db.get(Invoice, saved['id']).number_identity is None
            assert db.query(Invoice).filter_by(invoice_number=race_body['invoice_number']).count() == 3
            assert sum(e.incoming_delta for e in db.query(BudgetEntry).filter(
                BudgetEntry.invoice_id.in_([saved['id'], retry.json()['id']]))) == Decimal('119')
        print('PASS: Lieferantennummern parallel über zwei Budgets genau einmal gebucht; anderer Lieferant und Wiederaufnahme nach Abbruch erlaubt; Historie und Netto-Budgetbindung erhalten.')
    print('PASS: Paralleler Originalimport ohne Blockade; genau eine Eingangsrechnung angelegt.')
    print('PASS: 12 parallele Nummern eindeutig; identische Reservierung idempotent; vier Speicherversuche buchen und speichern Empfänger genau einmal.')
