"""Independent rule suites validate our serializers, including rounding/tax cases."""
import unittest

from core.invoice_document import InvoiceDocument
from core.invoice_xml import ubl, cii
from core.document_jobs import run_job
from tests.invoice_samples import invoice_data


class GeneratedInvoiceTests(unittest.TestCase):
    def test_catalog_units_are_readable_in_pdf_and_keep_their_xml_codes(self):
        import base64
        import json
        import subprocess
        from xml.etree import ElementTree
        from reportlab.pdfbase import pdfmetrics
        from core.invoice_units import invoice_units
        from core.letterhead_fonts import FONT_FAMILIES, font_name, register_fonts

        register_fonts()
        symbols = {ord(char) for unit in invoice_units().values() for char in unit["pdf"] if not char.isspace()}
        for family in FONT_FAMILIES:
            characters = pdfmetrics.getFont(font_name(family)).face.charToGlyph
            self.assertTrue(symbols <= characters.keys(), family)

        examples = {"MTK": "m²", "XZJ": "IBC", "E48": "Dienstl.-Einh.", "XCT": "Ktn."}
        data = invoice_data()
        base = data["posten"][0]
        data["posten"] = [
            dict(base, positionsnummer=str(position), menge="12,5", einheit=code)
            for position, code in enumerate(examples, 1)
        ]
        for format_, tag in (("xrechnung", "InvoicedQuantity"), ("zugferd", "BilledQuantity")):
            with self.subTest(format=format_):
                result = run_job(json.dumps({"format": format_, "document": data}).encode(), mode="generate", timeout=120)
                self.assertTrue(result["generated"], result.get("pruefbericht"))
                xml = ElementTree.fromstring(base64.b64decode(result["xml_base64"]))
                self.assertEqual([node.get("unitCode") for node in xml.findall(f".//{{*}}{tag}")], list(examples))
                pdf = base64.b64decode(result["pdf_base64"])
                text = subprocess.check_output(["pdftotext", "-layout", "-", "-"], input=pdf).decode()
                for code, label in examples.items():
                    self.assertIn(label, text)
                    self.assertNotIn(code, text)

    def test_discount_is_readable_once_in_pdf_and_structured_in_both_xml_formats(self):
        import subprocess
        from core.invoice_pdf import invoice_pdf

        net_terms = "Bitte überweisen Sie den Rechnungsbetrag innerhalb von 30 Tagen auf unser Vereinskonto."
        discount = "Bei Zahlung innerhalb von 10 Tagen nach Rechnungsdatum können Sie 2 % Skonto abziehen."
        for terms in (net_terms + "\n" + discount, net_terms, None):
            with self.subTest(terms=terms):
                doc = InvoiceDocument(**invoice_data(zahlungsbedingung_text=terms, skonto_prozent="2.00", skonto_tage=10))
                raw = subprocess.check_output(["pdftotext", "-", "-"], input=invoice_pdf(doc))
                text = " ".join(raw.decode().split())
                self.assertEqual(text.count(discount), 1)
                self.assertEqual(text.count("Mit Skonto überweisen Sie 116,62 €."), 1)
                self.assertNotIn("#SKONTO#", text)
                if terms:
                    self.assertIn(net_terms, text)
                for xml in (ubl(doc), cii(doc)):
                    self.assertEqual(xml.count(b"#SKONTO#TAGE=10#PROZENT=2.00#"), 1)
                    self.assertEqual(xml.count("Mit Skonto überweisen Sie 116,62 €.".encode()), 1)

    def test_pdf_groups_tax_reasons_before_payment_terms(self):
        import base64
        import json
        import subprocess
        from core.invoice_pdf import invoice_pdf

        transport = '§ 4 Nr. 17 Buchst. b UStG'
        instruction = '§ 4 Nr. 22 Buchst. a UStG'
        terms = 'Bitte überweisen Sie den Rechnungsbetrag innerhalb von 14 Tagen.'
        data = invoice_data(lieferant_id='LIEFERANT-4711', zahlungsbedingung_text=terms)
        first = data['posten'][0]
        taxable = dict(first, beschreibung='Material', positionsnummer='4')
        first.update(beschreibung='Beförderung', steuerkategorie='E', umsatzsteuersatz='0',
                     steuerbefreiungsgrund=transport)
        second = dict(first, beschreibung='Unterricht', positionsnummer='2', steuerbefreiungsgrund=instruction)
        third = dict(first, beschreibung='Rückfahrt', positionsnummer='3')
        data['posten'].extend([second, third, taxable])
        mixed = InvoiceDocument(**data)
        for xml in (ubl(mixed), cii(mixed), cii(mixed, xrechnung=True)):
            report = run_job(xml, mode='validate', timeout=75)
            self.assertEqual(report['status'], 'gueltig', report)
            self.assertIn(b'LIEFERANT-4711', xml)
        hybrid = run_job(json.dumps({'format': 'zugferd', 'document': data}).encode(), mode='generate', timeout=120)
        self.assertTrue(hybrid['generated'], hybrid.get('pruefbericht'))
        self.assertTrue(hybrid['pruefbericht']['pdfa_valid'])

        def text(pdf):
            raw = subprocess.check_output(['pdftotext', '-', '-'], input=pdf)
            return ' '.join(raw.decode().split())

        mixed_text = text(base64.b64decode(hybrid['pdf_base64']))
        transport_note = 'Zu Positionen 1 und 3: Steuerbefreit nach ' + transport
        instruction_note = 'Zu Position 2: Steuerbefreit nach ' + instruction
        self.assertEqual(mixed_text.count('Steuerbefreit nach ' + transport), 1)
        self.assertEqual(mixed_text.count('Steuerbefreit nach ' + instruction), 1)
        self.assertLess(mixed_text.index('Zu zahlen'), mixed_text.index(transport_note))
        self.assertLess(mixed_text.index(transport_note), mixed_text.index(instruction_note))
        self.assertLess(mixed_text.index(instruction_note), mixed_text.index(terms))
        self.assertNotIn('Zu Position 4:', mixed_text)
        self.assertIn('Lieferantenkennung: LIEFERANT-4711', mixed_text)

        second['steuerbefreiungsgrund'] = transport
        one_reason_with_taxable = text(invoice_pdf(InvoiceDocument(**data)))
        self.assertIn('Zu Positionen 1, 2 und 3: Steuerbefreit nach ' + transport, one_reason_with_taxable)

        data['posten'].remove(taxable)
        shared_text = text(invoice_pdf(InvoiceDocument(**data)))
        shared_note = 'Steuerbefreit nach ' + transport
        self.assertEqual(shared_text.count(shared_note), 1)
        self.assertNotIn('Zu Position', shared_text)
        self.assertLess(shared_text.index('Zu zahlen'), shared_text.index(shared_note))
        self.assertLess(shared_text.index(shared_note), shared_text.index(terms))

    def test_postal_hybrid_invoice_requires_no_recipient_email(self):
        import json
        data = invoice_data(kunde_email=None, kunde_endpoint=None, kunde_endpoint_scheme=None)
        result = run_job(json.dumps({'format': 'zugferd', 'document': data}).encode(), mode='generate', timeout=120)
        self.assertTrue(result['generated'], result.get('pruefbericht'))
        self.assertTrue(result['pruefbericht']['pdfa_valid'])
        self.assertTrue(result['pruefbericht']['xml_valid'])

    def test_introduction_in_valid_xml_hybrid_and_paginated_pdf(self):
        import base64
        import io
        import json
        import subprocess
        import tempfile
        from pathlib import Path
        import pikepdf
        from core.einvoice_extract import extract_pdf
        from core.invoice_pdf import invoice_pdf
        from core.letterhead_schema import default_layout

        introduction = 'Sehr geehrte Frau Beispiel,\n\nvielen Dank für Ihren Auftrag & Ihr Vertrauen.\nZuordnung: <Projekt A>.'
        data = invoice_data(betreff='Abrechnung Projekt A', einleitung=introduction, kunde_land='AT')
        doc = InvoiceDocument(**data)
        for xml in (ubl(doc), cii(doc), cii(doc, xrechnung=True)):
            report = run_job(xml, mode='validate', timeout=75)
            self.assertEqual(report['status'], 'gueltig', report)
        hybrid = run_job(json.dumps({'format': 'zugferd', 'document': data}).encode(), mode='generate', timeout=120)
        self.assertTrue(hybrid['generated'], hybrid.get('pruefbericht'))
        self.assertTrue(hybrid['pruefbericht']['pdfa_valid'])
        pdf = base64.b64decode(hybrid['pdf_base64'])
        self.assertEqual(extract_pdf(pdf)['metadaten']['rechnungstexte'], [{'text': doc.invoice_note, 'betreff_code': None}])
        long_intro = introduction + '\n\n' + '\n'.join(f'Zuordnungshinweis {i:03}: Beispielprojekt mit weiteren Angaben.' for i in range(65))
        self.assertLessEqual(len(long_intro), 5000)
        for text in (introduction, long_intro):
            for layout in (None, {'layout': default_layout().model_dump()}):
                with self.subTest(long=len(text) > 1000, letterhead=bool(layout)), tempfile.TemporaryDirectory() as folder:
                    document = InvoiceDocument(**{**data, 'einleitung': text})
                    path = Path(folder) / 'invoice.pdf'
                    content = invoice_pdf(document, layout)
                    path.write_bytes(content)
                    rendered = subprocess.check_output(['pdftotext', str(path), '-']).decode()
                    for line in text.splitlines():
                        if line:
                            self.assertEqual(rendered.count(line), 1, line)
                    self.assertLess(rendered.index('Abrechnung Projekt A'), rendered.index('Sehr geehrte Frau'))
                    self.assertLess(rendered.index('Zuordnung: <Projekt A>.'), rendered.index('Sanitätsdienst'))
                    bank_page = next(page for page in rendered.split('\f') if 'Kontoverbindung' in page)
                    self.assertIn('IBAN: ' + doc.iban, bank_page)
                    self.assertIn('Verwendungszweck: ' + doc.rechnungsnummer, bank_page)
                    with pikepdf.Pdf.open(io.BytesIO(content)) as result:
                        self.assertFalse(any(page.obj.get('/Annots') for page in result.pages))
                        if len(text) > 1000:
                            self.assertGreater(len(result.pages), 1)
                            self.assertIn('Zuordnungshinweis 064', rendered)

    def test_cancellation_documents_pass_real_xrechnung_and_zugferd_validators(self):
        import base64
        import json
        import subprocess
        import tempfile
        from datetime import date
        from pathlib import Path
        from core.invoice_document import cancellation_document

        cases = [invoice_data(), invoice_data(vorausgezahlt='20', rundungsbetrag='0.01')]
        for discount in [{'rabatt_prozent':'12.5'}, {'rabatt_betrag':'7.53'}]:
            data = invoice_data()
            data['posten'][0].update(discount)
            data['posten'].append({**data['posten'][0], 'positionsnummer':'2', 'umsatzsteuersatz':'7'})
            cases.append(data)
        for index, data in enumerate(cases):
            original = InvoiceDocument(**data)
            reversal = cancellation_document(original, f'STORNO-2026-{index}', date(2026,11,5))
            for syntax, generate in [('ubl',ubl), ('cii',cii), ('cii-xr',lambda d:cii(d,xrechnung=True))]:
                with self.subTest(case=index,syntax=syntax):
                    report = run_job(generate(reversal),mode='validate',timeout=75)
                    self.assertEqual(report['status'],'gueltig',report)
                    from core.einvoice_extract import extract_xml
                    metadata = extract_xml(generate(reversal))['metadaten']
                    self.assertEqual(metadata['bezugsrechnung'],original.rechnungsnummer)
                    self.assertEqual(metadata['bezugsrechnungsdatum'],original.rechnungsdatum.isoformat())
                    self.assertEqual(metadata['gesamtbetrag_brutto'],str(reversal.gross))
            if index == 0:
                result = run_job(json.dumps({'format':'zugferd','document':reversal.model_dump(mode='json')}).encode(),mode='generate',timeout=120)
                self.assertTrue(result['generated'],result.get('pruefbericht'))
                self.assertTrue(result['pruefbericht']['pdfa_valid'])
                with tempfile.TemporaryDirectory() as folder:
                    pdf = Path(folder) / 'storno.pdf'
                    pdf.write_bytes(base64.b64decode(result['pdf_base64']))
                    rendered = subprocess.check_output(['pdftotext',str(pdf),'-']).decode()
                    self.assertIn('Stornorechnung',rendered)
                    self.assertIn(original.rechnungsnummer,rendered)
                    self.assertIn('-119,00',rendered)

    def test_recipient_address_supplement_in_valid_xml_pdf_and_hybrid(self):
        import base64
        import json
        import subprocess
        import tempfile
        from pathlib import Path
        from core.einvoice_extract import extract_pdf
        from core.invoice_pdf import invoice_pdf
        from core.letterhead_schema import default_layout

        department = 'Stabsstelle Musterprojekte und Verwaltung'
        data = invoice_data(kunde_name='Stadtverwaltung Musterstadt', kunde_adresszusatz=department,
            kunde_adresse='Musterweg 3', kunde_plz='54321', kunde_ort='Musterstadt')
        doc = InvoiceDocument(**data)
        for xml in (ubl(doc), cii(doc), cii(doc, xrechnung=True)):
            report = run_job(xml, mode='validate', timeout=75)
            self.assertEqual(report['status'], 'gueltig', report)
        hybrid = run_job(json.dumps({'format': 'zugferd', 'document': data}).encode(), mode='generate', timeout=120)
        self.assertTrue(hybrid['generated'], hybrid.get('pruefbericht'))
        self.assertTrue(hybrid['pruefbericht']['pdfa_valid'])
        pdf = base64.b64decode(hybrid['pdf_base64'])
        self.assertIn(department, extract_pdf(pdf)['metadaten']['kunde_adresse'])
        contents = [pdf, invoice_pdf(doc), invoice_pdf(doc, {'layout': default_layout().model_dump()})]
        for index, content in enumerate(contents):
            with self.subTest(pdf=index), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'invoice.pdf'
                path.write_bytes(content)
                text = subprocess.check_output(['pdftotext', str(path), '-']).decode()
                self.assertEqual(text.count(department), 1)
                self.assertLess(text.index('Stadtverwaltung Musterstadt'), text.index(department))
                self.assertLess(text.index(department), text.index('Musterweg 3'))
                self.assertLess(text.index('Musterweg 3'), text.index('54321 Musterstadt'))

    def test_pdf_prices_always_use_two_german_decimal_places(self):
        import re
        import subprocess
        import tempfile
        from pathlib import Path
        from core.invoice_pdf import invoice_pdf
        from core.letterhead_schema import default_layout

        cases = [('10', '10,00'), ('10.5', '10,50'), ('1234.56', '1.234,56'),
                 ('0', '0,00'), ('10.005', '10,01')]
        data = invoice_data()
        data['posten'] = [dict(data['posten'][0], positionsnummer=str(i),
            beschreibung=f'Preisfall{i}', menge='1', einzelpreis_netto=price,
            umsatzsteuersatz='0', steuerkategorie='Z') for i, (price, _) in enumerate(cases, 1)]
        document = InvoiceDocument(**data)
        for template in (None, {'layout': default_layout().model_dump()}):
            with self.subTest(letterhead=bool(template)), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / 'invoice.pdf'
                path.write_bytes(invoice_pdf(document, template))
                text = subprocess.check_output(['pdftotext', '-layout', str(path), '-']).decode().replace('\u00a0', ' ')
                for i, (_, expected) in enumerate(cases, 1):
                    row = next(line for line in text.splitlines() if f'Preisfall{i}' in line)
                    columns = re.split(r'\s{2,}', row.strip())
                    self.assertEqual(columns[:2], [str(i), f'Preisfall{i}'])
                    self.assertEqual(columns[2].replace(' ', ''), '1h')
                    self.assertEqual(columns[3], expected)
                    self.assertEqual(columns[-1], expected)
                self.assertIn('1.265,07 EUR', text)

    def test_generated_variants_pass_independent_rules(self):
        variants = {'standard': invoice_data(), 'credit': invoice_data(dokumenttyp='381', bezugsrechnung='ORIGINAL', bezugsrechnungsdatum='2026-10-01'),
                    'prepaid': invoice_data(vorausgezahlt='20.00', rundungsbetrag='0.01'),
                    'skonto': invoice_data(skonto_prozent='2', skonto_tage=10)}
        data=invoice_data(); data['posten'][0]['rabatt_prozent']='10'; variants['discount']=data
        data=invoice_data(); data['posten'][0].update(rabatt_betrag='12.34', steuerkategorie='E', umsatzsteuersatz='0', steuerbefreiungsgrund='Umsatzsteuerbefreite Leistung'); variants['absolute-exempt']=data
        data=invoice_data(); data['posten'] += [dict(data['posten'][0], positionsnummer='2', umsatzsteuersatz='7')]; variants['mixed']=data
        for category, reason in [('E','Steuerfreie Leistung gemäß § 4 UStG (Testfall)'), ('Z',None), ('O','Nicht steuerbarer Umsatz (Testfall)'), ('AE','Reverse charge'), ('K','Innergemeinschaftliche Lieferung (Testfall)'), ('G','Ausfuhrlieferung (Testfall)')]:
            data=invoice_data(ust_idnr='DE123456789', kunde_ust_idnr='FR12345678901', kunde_land='FR', leistung_beginn='2026-10-01', leistung_ende='2026-10-10') if category in {'AE','K','G'} else invoice_data()
            data['posten'][0].update(steuerkategorie=category, umsatzsteuersatz='0', steuerbefreiungsgrund=reason)
            if category == 'K':
                data.update(lieferland='FR', lieferadresse='1 Rue Exemple', lieferplz='75001', lieferort='Paris')
            variants[category]=data
        for name,data in variants.items():
            for syntax, generate in [('ubl',ubl),('cii',cii),('cii-xr',lambda x:cii(x,xrechnung=True))]:
                with self.subTest(case=name, syntax=syntax):
                    report=run_job(generate(InvoiceDocument(**data)), mode='validate', timeout=75)
                    self.assertEqual(report['status'],'gueltig',report)

    def test_generated_hybrids_roundtrip_and_pdfa(self):
        import base64
        import hashlib
        import json
        from core.einvoice_extract import extract_pdf
        cases = [invoice_data(), invoice_data(dokumenttyp='381',bezugsrechnung='ORIGINAL'),
                 invoice_data(lieferant_name='Beispiel & Verein <Text>')]
        absolute = invoice_data(); absolute['posten'][0].update(rabatt_betrag='12.34', steuerkategorie='E', umsatzsteuersatz='0', steuerbefreiungsgrund='Umsatzsteuerbefreite Leistung'); cases.append(absolute)
        for data in cases:
            with self.subTest(number=data['rechnungsnummer'],type=data.get('dokumenttyp')):
                result=run_job(json.dumps({'format':'zugferd','document':data}).encode(),mode='generate',timeout=120)
                self.assertTrue(result['generated'],result.get('pruefbericht'))
                pdf=base64.b64decode(result['pdf_base64'])
                xml=base64.b64decode(result['xml_base64'])
                self.assertEqual(result['pruefbericht']['status'],'gueltig')
                self.assertTrue(result['pruefbericht']['pdfa_valid'])
                extracted=extract_pdf(pdf)
                self.assertEqual(extracted['xml_sha256'],hashlib.sha256(xml).hexdigest())
                self.assertEqual(extracted['metadaten']['gesamtbetrag_brutto'],format(InvoiceDocument(**data).gross,'.2f'))

    def test_pdf_markup_is_text_and_long_positions_paginate(self):
        import io
        from unittest.mock import patch
        import pikepdf
        from core.invoice_pdf import invoice_pdf
        data=invoice_data(lieferant_name='<img src="https://attacker.invalid/x"/>')
        data['posten']=[dict(data['posten'][0],positionsnummer=str(i),beschreibung=('Langer Text & <img src="file:///etc/passwd"/> ' * 12)) for i in range(1,13)]
        with patch('urllib.request.urlopen',side_effect=AssertionError('Network access')):
            content=invoice_pdf(InvoiceDocument(**data))
        with pikepdf.Pdf.open(io.BytesIO(content)) as pdf:
            self.assertGreater(len(pdf.pages),1)
            self.assertLess(len(pdf.pages),10)
            self.assertFalse(any(page.obj.get('/Annots') for page in pdf.pages))

    def test_unsupported_glyph_is_not_silently_replaced(self):
        from core.invoice_pdf import invoice_pdf
        from core.document_jobs import DocumentError
        with self.assertRaises(DocumentError) as exc:
            invoice_pdf(InvoiceDocument(**invoice_data(kunde_name='Beispiel 🧾')))
        self.assertEqual(exc.exception.code,'DOCUMENT_FONT_UNSUPPORTED')
