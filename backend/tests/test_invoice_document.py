from decimal import Decimal
import unittest
from pydantic import ValidationError
from core.invoice_document import InvoiceDocument
from core.einvoice_extract import extract_xml
from core.invoice_xml import cii, ubl
from tests.invoice_samples import invoice_data


class InvoiceDocumentTests(unittest.TestCase):
    def test_distinct_exemptions_share_one_tax_group_and_keep_position_notes(self):
        from lxml import etree
        from core.budget_distribution import document_lines
        from core.invoice_xml import NS
        data = invoice_data()
        first = data['posten'][0]
        first.update(steuerkategorie='E', umsatzsteuersatz='0', steuerbefreiungsgrund='§ 4 Nr. 17 Buchst. b UStG')
        second = dict(first, positionsnummer='2', steuerbefreiungsgrund='§ 4 Nr. 22 Buchst. a UStG')
        doc = InvoiceDocument(**{**data, 'posten': [first, second]})
        self.assertEqual(len(doc.tax_groups), 1)
        self.assertEqual(doc.tax_groups[0]['base'], doc.net)
        self.assertEqual(sum(line['amount'] for line in document_lines(doc).values()), doc.gross)
        for xml, path in (
            (ubl(doc), 'cac:InvoiceLine/cbc:Note'),
            (cii(doc), './/ram:AssociatedDocumentLineDocument/ram:IncludedNote/ram:Content'),
        ):
            self.assertEqual([note.text for note in etree.fromstring(xml).findall(path, NS)],
                             ['Steuerbefreit nach ' + line['steuerbefreiungsgrund'] for line in [first, second]])
        shared = InvoiceDocument(**{**data, 'posten': [first]})
        self.assertEqual(shared.shared_tax_reason, 'Steuerbefreit nach § 4 Nr. 17 Buchst. b UStG')
        self.assertIsNone(etree.fromstring(ubl(shared)).find('cac:InvoiceLine/cbc:Note', NS))

    def test_introduction_and_subject_share_one_document_note_in_all_formats(self):
        from lxml import etree
        from core.invoice_xml import NS
        introduction = 'Sehr geehrte Frau Beispiel,\n\nvielen Dank für Ihren Auftrag & Ihr Vertrauen.\nZuordnung: <Projekt A>.'
        for subject, intro in [('Sanitätsdienst', introduction), (None, introduction), ('Nur Betreff', None), (None, None), ('', '  ')]:
            doc = InvoiceDocument(**invoice_data(betreff=subject, einleitung=intro))
            expected = '\n\n'.join(x.strip() for x in (subject, intro) if x and x.strip())
            for generate, path in [(ubl, 'cbc:Note'), (cii, 'rsm:ExchangedDocument/ram:IncludedNote/ram:Content'),
                                   (lambda d: cii(d, xrechnung=True), 'rsm:ExchangedDocument/ram:IncludedNote/ram:Content')]:
                with self.subTest(subject=subject, format=path):
                    xml = generate(doc)
                    notes = etree.fromstring(xml).findall(path, NS)
                    self.assertEqual([n.text for n in notes], [expected] if expected else [])
                    self.assertEqual(extract_xml(xml)['metadaten']['rechnungstexte'],
                                     [{'text': expected, 'betreff_code': None}] if expected else [])
                    self.assertNotIn(b'<Projekt', xml)

    def test_introduction_limits_legacy_default_and_cancellation(self):
        from datetime import date
        from core.invoice_document import cancellation_document
        self.assertIsNone(InvoiceDocument(**invoice_data()).einleitung)
        self.assertEqual(len(InvoiceDocument(**invoice_data(einleitung='a' * 5000)).einleitung), 5000)
        for value in ['a' * 5001, 'Hallo\x00Welt']:
            with self.subTest(value=value[:20]), self.assertRaises(ValidationError):
                InvoiceDocument(**invoice_data(einleitung=value))
        original = InvoiceDocument(**invoice_data(einleitung='Vielen Dank für Ihren Auftrag.'))
        cancellation = cancellation_document(original, 'STORNO-1', date(2026, 11, 7))
        self.assertIsNone(cancellation.einleitung)
        self.assertNotIn(original.einleitung, cancellation.invoice_note)
        self.assertEqual(original.einleitung, 'Vielen Dank für Ihren Auftrag.')

    def test_comma_and_dot_position_values_have_identical_exact_amounts(self):
        for discount in ({"rabatt_prozent": "2.50"}, {"rabatt_betrag": "1.25"}):
            data = invoice_data()
            data["posten"][0].update(
                menge="2.500001", einzelpreis_netto="40.123456",
                umsatzsteuersatz="19.00", **discount,
            )
            expected = InvoiceDocument(**data)
            line = data["posten"][0]
            for field in ("menge", "einzelpreis_netto", "umsatzsteuersatz", *discount):
                line[field] = line[field].replace(".", ",")
            with self.subTest(discount=discount):
                actual = InvoiceDocument(**data)
                self.assertEqual(actual, expected)
                for serialize in (ubl, cii):
                    self.assertEqual(serialize(actual), serialize(expected))

    def test_invalid_comma_position_values_still_fail_validation(self):
        for field, values in {
            "menge": ("0,0", "-1,5", "1,1234567"),
            "einzelpreis_netto": ("1.234,56", "1,234.56", "1,2,3", "", "NaN", "-1,00", "0,1234567"),
            "rabatt_prozent": ("100,01", "1,234"),
            "rabatt_betrag": ("100,01", "1,234"),
            "umsatzsteuersatz": ("100,01", "19,001"),
        }.items():
            for value in values:
                data = invoice_data()
                data["posten"][0][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                    InvoiceDocument(**data)

    def test_mail_addresses_are_normalized_and_reject_header_injection(self):
        document = InvoiceDocument(**invoice_data(kunde_email="kunde@bücher.example.org"))
        self.assertEqual(document.kunde_email, "kunde@xn--bcher-kva.example.org")
        for field in ["kunde_email", "lieferant_email"]:
            for address in ["ü@example.org", "a@example.org\r\nBcc: victim@example.org",
                            "Name <a@example.org>", "a@example.org,b@example.org", "a@..example.org"]:
                with self.subTest(field=field, address=address), self.assertRaises(ValidationError):
                    InvoiceDocument(**invoice_data(**{field: address}))

    def test_exact_tax_rounding_per_group(self):
        lines = [
            dict(
                positionsnummer=str(n),
                beschreibung="Rundungsfall",
                menge="1",
                einheit="H87",
                einzelpreis_netto="0.03",
                umsatzsteuersatz="19",
                steuerkategorie="S",
            )
            for n in range(1, 4)
        ]
        doc = InvoiceDocument(**invoice_data(posten=lines))
        self.assertEqual(doc.net, Decimal("0.09"))
        self.assertEqual(
            doc.tax, Decimal("0.02")
        )  # not three individually rounded cents
        self.assertEqual(doc.gross, Decimal("0.11"))

    def test_discount_and_prepayment_do_not_change_tax_basis_twice(self):
        data = invoice_data(vorausgezahlt="20.00", skonto_prozent="2", skonto_tage=10)
        data["posten"][0]["rabatt_prozent"] = "10"
        doc = InvoiceDocument(**data)
        self.assertEqual(
            (doc.net, doc.tax, doc.payable),
            (Decimal("90"), Decimal("17.10"), Decimal("87.10")),
        )
        self.assertIn("#SKONTO#TAGE=10#PROZENT=2.00#", doc.terms)

    def test_exempt_discount_amount_in_terms_matches_validated_balance(self):
        data = invoice_data(skonto_prozent="2", skonto_tage=10,
                            zahlungsbedingung_text="Bitte die Referenz angeben.\nMit Skonto überweisen Sie 1,00 €.")
        data["posten"][0].update(menge="1", einzelpreis_netto="1234", steuerkategorie="E",
                                 umsatzsteuersatz="0", steuerbefreiungsgrund="§ 4 Nr. 14 Buchst. a UStG")
        doc = InvoiceDocument(**data)
        self.assertEqual(doc.payable, Decimal("1234"))
        self.assertEqual(doc.display_terms.count("Mit Skonto überweisen Sie 1.209,32 €."), 1)
        self.assertNotIn("1,00 €", doc.display_terms)
        self.assertIn("Bitte die Referenz angeben.", doc.display_terms)
        self.assertEqual(doc.terms, doc.display_terms + "\n#SKONTO#TAGE=10#PROZENT=2.00#\n")
        data.update(skonto_prozent="2.5", skonto_tage=1, vorausgezahlt="1223.79", rundungsbetrag="-0.01",
                    waehrung="CHF", zahlungsbedingung_text=None)
        doc = InvoiceDocument(**data)
        self.assertEqual(doc.payable, Decimal("10.20"))
        self.assertIn("1 Tag nach Rechnungsdatum können Sie 2,5 % Skonto", doc.display_terms)
        self.assertIn("Mit Skonto überweisen Sie 9,94 CHF.", doc.display_terms)

    def test_inconsistent_or_implicit_financial_data_rejected(self):
        cases = [
            dict(posten=[]),
            dict(gesamtbetrag_brutto="120.00"),
            dict(iban="DE00000000000000000000"),
            dict(vorausgezahlt="999"),
            dict(waehrung="EURO"),
            dict(lieferant_name=""),
            dict(unknown="discard me"),
        ]
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                InvoiceDocument(**invoice_data(**changes))
        for field, value in [
            ("umsatzsteuersatz", "NaN"),
            ("menge", "0"),
            ("einzelpreis_netto", "-1"),
            ("steuerkategorie", "E"),
        ]:
            data = invoice_data()
            data["posten"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValidationError):
                InvoiceDocument(**data)

    def test_formats_share_amounts_and_escape_markup(self):
        data = invoice_data(
            lieferant_name='A & B <img src="https://attacker.invalid"/>'
        )
        doc = InvoiceDocument(**data)
        for content in [cii(doc), ubl(doc)]:
            meta = extract_xml(content)["metadaten"]
            self.assertEqual(meta["lieferant_name"], data["lieferant_name"])
            self.assertEqual(meta["gesamtbetrag_brutto"], "119.00")
            self.assertEqual(meta["zahlbetrag"], "119.00")
            self.assertNotIn(b"<img", content)

    def test_no_silent_tax_exemption_or_credit_note_reference(self):
        data = invoice_data()
        data["posten"][0]["umsatzsteuersatz"] = "0"
        with self.assertRaises(ValidationError):
            InvoiceDocument(**data)
        with self.assertRaises(ValidationError):
            InvoiceDocument(**invoice_data(dokumenttyp="381"))
        doc = InvoiceDocument(
            **invoice_data(dokumenttyp="381", bezugsrechnung="DEMO-ORIGINAL")
        )
        self.assertEqual(extract_xml(ubl(doc))["metadaten"]["dokumenttyp"], "381")

    def test_xrechnung_requires_buyer_reference_and_contact(self):
        doc = InvoiceDocument(**invoice_data(kundennummer=None))
        with self.assertRaises(ValueError):
            ubl(doc)
        self.assertTrue(cii(doc).startswith(b"<?xml"))


class GenerationBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_worker_report_or_hash_never_returns_document(self):
        import base64
        import hashlib
        from unittest.mock import patch
        from fastapi import HTTPException
        from api.e_invoices_outgoing import checked_document

        doc = InvoiceDocument(**invoice_data())
        xml, pdf = ubl(doc), b"%PDF-test"
        base = {
            "generated": True,
            "xml_base64": base64.b64encode(xml).decode(),
            "pdf_base64": base64.b64encode(pdf).decode(),
            "xml_sha256": hashlib.sha256(xml).hexdigest(),
            "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
        }
        report = {
            "status": "gueltig",
            "scope": "xml",
            "input_sha256": base["xml_sha256"],
            "report_sha256": "a" * 64,
            "validator_manifest_sha256": "b" * 64,
        }
        for change in [
            {"status": "ungueltig"},
            {"partial_profile": True},
            {"input_sha256": "c" * 64},
            {"scope": "hybrid_pdf"},
        ]:
            with self.subTest(change=change), patch(
                "api.e_invoices_outgoing.generate_invoice_document",
                return_value={**base, "pruefbericht": {**report, **change}},
            ):
                with self.assertRaises(HTTPException):
                    await checked_document(doc, "xrechnung")
        with patch(
            "api.e_invoices_outgoing.generate_invoice_document",
            return_value={
                **base,
                "xml_base64": base64.b64encode(b"<?xml tampered").decode(),
                "pruefbericht": report,
            },
        ):
            with self.assertRaises(HTTPException):
                await checked_document(doc, "xrechnung")
