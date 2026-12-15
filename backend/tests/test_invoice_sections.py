"""Sections survive generation without becoming chargeable accounting lines."""
from decimal import Decimal
from unittest.mock import patch
import unittest
from pydantic import ValidationError
from lxml import etree
import test_api as fixture
from core.invoice_document import InvoiceDocument
from core.invoice_xml import ubl, cii, NS
from core.budget_distribution import document_lines
from tests.invoice_samples import sectioned_invoice_data, mock_generated


class InvoiceSectionDocumentTests(unittest.TestCase):
    def test_sections_are_explicit_notes_and_preserve_position_counts_and_totals(self):
        doc = InvoiceDocument(**sectioned_invoice_data())
        self.assertEqual((doc.net, doc.tax, doc.gross), (Decimal('900'), Decimal('171'), Decimal('1071')))
        for xml, path, note in [(ubl(doc), 'cac:InvoiceLine', 'cbc:Note'), (cii(doc), 'rsm:SupplyChainTradeTransaction/ram:IncludedSupplyChainTradeLineItem', 'ram:AssociatedDocumentLineDocument/ram:IncludedNote/ram:Content')]:
            rows = etree.fromstring(xml).findall(path, NS)
            self.assertEqual(len(rows), 3)
            self.assertEqual([row.findtext(note, namespaces=NS) for row in rows], ['Abschnitt: Hausvermietung', 'Abschnitt: Hausvermietung', 'Abschnitt: Personalkosten'])
            self.assertNotIn('Budget', xml.decode())
        self.assertEqual(sum(row['amount'] for row in document_lines(doc).values()), doc.gross)

    def test_inconsistent_and_noncontiguous_sections_are_rejected(self):
        for change in ['title', 'noncontiguous', 'missing_title']:
            data = sectioned_invoice_data()
            if change == 'title':
                data['posten'][1]['abschnitt'] = 'Anderer Titel'
            elif change == 'noncontiguous':
                data['posten'] = [data['posten'][0], data['posten'][2], data['posten'][1]]
            else:
                data['posten'][0]['abschnitt'] = None
            with self.assertRaises(ValidationError):
                InvoiceDocument(**data)


class InvoiceSectionPersistenceTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = fixture.APIRegressionTests.setUp
    headers = fixture.APIRegressionTests.headers
    reserve_number = fixture.APIRegressionTests.reserve_number
    prepare_generated_invoice = fixture.APIRegressionTests.prepare_generated_invoice

    def test_detail_exposes_ordered_sections_and_pdf_discounts_from_the_saved_document(self):
        payload = self.prepare_generated_invoice()
        lines = sectioned_invoice_data()['posten']
        lines[0]['rabatt_prozent'] = '10.00'
        lines[1]['rabatt_betrag'] = '25.00'
        lines.insert(2, {**lines[2], 'positionsnummer': '2a', 'abschnitt_id': None,
                         'abschnitt': None, 'menge': '1', 'einzelpreis_netto': '2.135'})
        payload['document']['posten'] = lines
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            response = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        invoice_id = response.json()['id']
        detail = self.client.get(f'/api/v1/invoices/{invoice_id}', headers=self.headers())
        self.assertEqual(detail.status_code, 200, detail.text)
        view = detail.json()['outgoing_positions']
        self.assertTrue(view['show_discount'])
        self.assertEqual([group['title'] for group in view['groups']], ['Hausvermietung', None, 'Personalkosten'])
        self.assertEqual([group['subtotal'] for group in view['groups']], ['635.00', '2.14', '180.00'])
        positions = [line for group in view['groups'] for line in group['positions']]
        self.assertEqual([line['number'] for line in positions], ['1', '2', '2a', '3'])
        self.assertEqual([(line['discount_kind'], Decimal(line['discount_value'])) for line in positions], [
            ('percent', Decimal(10)), ('amount', Decimal(25)), ('percent', Decimal(0)), ('percent', Decimal(0)),
        ])
        self.assertEqual(positions[2]['unit_price'], '2.135')
        self.assertEqual(len(detail.json()['items']), 4)

    def test_section_budgets_are_saved_atomically_and_overrides_need_access(self):
        payload = self.prepare_generated_invoice()
        payload['document']['posten'] = sectioned_invoice_data()['posten']
        doc = InvoiceDocument(**payload['document'])
        source = document_lines(doc)
        payload['budget_distribution'] = [dict(position=p.positionsnummer, description=p.beschreibung, amount=str(source[p.positionsnummer]['amount']),
            shares=[dict(budget_id=2 if p.abschnitt_id == 'staff' else 1, amount=str(source[p.positionsnummer]['amount']))]) for p in doc.posten]
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            denied = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload)
            self.assertEqual(denied.status_code, 403, denied.text)
            with fixture.database.SessionLocal() as db:
                db.add(fixture.OrganizationalUnit(id=3, name='Leitung', voted=True))
                db.flush()
                db.get(fixture.OrganizationalUnit, 1).parent_id = 3
                db.add(fixture.UserOrgUnit(user_id=3, org_unit_id=3, responsible=True))
                db.get(fixture.OrganizationalUnit, 2).parent_id = 1
                db.query(fixture.UserOrgUnit).filter_by(user_id=1).one().responsible = True
                db.commit()
            response = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload)
            self.assertEqual(response.status_code, 201, response.text)
        id = response.json()['id']
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.get(fixture.Budget, 1).outgoing_amount, Decimal('856.80'))
            self.assertEqual(db.get(fixture.Budget, 2).outgoing_amount, Decimal('214.20'))
            self.assertEqual(db.get(fixture.Invoice, id).process_branch, 'OUTGOING_HIGH')
        saved = self.client.get(f'/api/v1/outgoing-e-invoices/invoice/{id}', headers=self.headers()).json()
        self.assertEqual(saved['document']['posten'][2]['abschnitt'], 'Personalkosten')
        self.assertEqual(len(saved['budget_distribution']), 3)
        steps = self.client.get(f'/api/v1/workflows/invoice/{id}', headers=self.headers()).json()
        self.assertEqual(steps[0]['step_id'], 'BUDGET_ALLOCATION_APPROVAL')
