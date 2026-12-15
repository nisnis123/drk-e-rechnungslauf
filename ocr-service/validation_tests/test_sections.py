"""Validate and render sectioned invoices with the real offline rule suites."""
import base64
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from core.invoice_document import InvoiceDocument
from core.invoice_xml import ubl, cii
from core.invoice_pdf import invoice_pdf
from core.document_jobs import run_job
from tests.invoice_samples import sectioned_invoice_data


class SectionValidationTests(unittest.TestCase):
    def test_oversized_position_does_not_lose_its_heading_or_text(self):
        from core.letterhead_schema import default_layout
        data = sectioned_invoice_data()
        data['posten'] = [{**data['posten'][0], 'beschreibung': '\n'.join(f'Zeile{i:03}' for i in range(65))}]
        for letterhead in [None, {'layout': default_layout().model_dump()}]:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'oversized.pdf'
                path.write_bytes(invoice_pdf(InvoiceDocument(**data), letterhead))
                text = subprocess.check_output(['pdftotext', str(path), '-']).decode()
                self.assertEqual(text.count('Hausvermietung'), 1)
                self.assertEqual(text.count('Zwischensumme netto'), 1)
                for i in range(65):
                    self.assertEqual(text.count(f'Zeile{i:03}'), 1)
    def test_readable_units_tax_and_invoice_wide_optional_discount(self):
        data = sectioned_invoice_data()
        for line in data['posten']:
            line.update(einheit='HUR', menge='1', steuerkategorie='E', umsatzsteuersatz='0', steuerbefreiungsgrund='Steuerbefreite Leistung')
        for discount in [False, True]:
            data['posten'][1]['rabatt_prozent'] = '10' if discount else '0'
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'readable.pdf'
                path.write_bytes(invoice_pdf(InvoiceDocument(**data)))
                text = subprocess.check_output(['pdftotext', '-layout', str(path), '-']).decode().replace('\u00a0', ' ')
                self.assertEqual('Rabatt' in text, discount)
                self.assertEqual(len(re.findall(r'\b1\s*h\b', text)), 3)
                self.assertNotIn('HUR', text)
                self.assertNotIn('(E)', text)
                if discount:
                    self.assertIn('10 %', text)
                    self.assertEqual(len(re.findall(r'(?<!\d)0\s*%', text)), 6)

    def test_section_headings_and_subtotals_stay_with_their_positions(self):
        from lxml import etree
        from core.letterhead_schema import default_layout
        data = sectioned_invoice_data()
        base = data['posten'][0]
        data['posten'] = [{**base, 'positionsnummer': str(i + 1), 'beschreibung': f'Leistung{i + 1}',
            'abschnitt_id': f's{i // 4}', 'abschnitt': f'Abschnitt{i // 4 + 1}'} for i in range(28)]
        for letterhead in [None, {'layout': default_layout().model_dump()}]:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'pages.pdf'
                path.write_bytes(invoice_pdf(InvoiceDocument(**data), letterhead))
                tree = etree.fromstring(subprocess.check_output(['pdftotext', '-bbox', str(path), '-']))
                pages = tree.findall('.//{*}page')
                for section in range(7):
                    heading = next((p, w) for p in pages for w in p.findall('.//{*}word') if w.text == f'Abschnitt{section + 1}')
                    first = next((p, w) for p in pages for w in p.findall('.//{*}word') if w.text == f'Leistung{section * 4 + 1}')
                    self.assertIs(heading[0], first[0])
                    self.assertLess(float(first[1].get('yMin')) - float(heading[1].get('yMax')), 30)
                for page in pages:
                    words = [w.text for w in page.findall('.//{*}word')]
                    if 'Zwischensumme' in words:
                        self.assertTrue(any(word in words for word in [f'Leistung{i}' for i in range(4, 29, 4)]))

    def test_section_notes_and_hybrid_pdf_pass_independent_validation(self):
        data = sectioned_invoice_data()
        doc = InvoiceDocument(**data)
        for xml in [ubl(doc), cii(doc), cii(doc, xrechnung=True)]:
            report = run_job(xml, mode='validate', timeout=75)
            self.assertEqual(report['status'], 'gueltig', report)
        generated = run_job(json.dumps({'format': 'zugferd', 'document': data}).encode(), mode='generate', timeout=120)
        self.assertTrue(generated['generated'], generated.get('pruefbericht'))
        self.assertTrue(generated['pruefbericht']['pdfa_valid'])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sections.pdf'
            path.write_bytes(base64.b64decode(generated['pdf_base64']))
            text = subprocess.check_output(['pdftotext', str(path), '-']).decode()
            self.assertLess(text.index('Hausvermietung'), text.index('Miete Gruppenhaus'))
            self.assertLess(text.index('Personalkosten'), text.index('Betreuung vor Ort'))
            self.assertEqual(text.count('Zwischensumme netto'), 2)
            self.assertIn('720,00', text)
            self.assertIn('180,00', text)
            self.assertNotIn('Budget', text)

    def test_sections_survive_multi_page_invoice_and_custom_letterhead(self):
        from core.letterhead_schema import default_layout
        data = sectioned_invoice_data()
        data['posten'] = [{**line, 'positionsnummer': str(i + 1), 'abschnitt_id': 'a' if i < 30 else 'b',
            'abschnitt': 'Hausvermietung' if i < 30 else 'Personalkosten'} for i, line in enumerate(data['posten'] * 20)]
        for letterhead in [None, {'layout': default_layout().model_dump()}]:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'long.pdf'
                path.write_bytes(invoice_pdf(InvoiceDocument(**data), letterhead))
                text = subprocess.check_output(['pdftotext', str(path), '-']).decode()
                self.assertGreater(text.count('\f'), 1)
                self.assertEqual(text.count('Zwischensumme netto'), 2)
                self.assertIn('Hausvermietung', text)
                self.assertIn('Personalkosten', text)
