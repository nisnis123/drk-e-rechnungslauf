"""Recipient address supplements survive saving and both EN16931 syntaxes."""
import hashlib
import json
import unittest
from unittest.mock import patch

from lxml import etree
from pydantic import ValidationError

from core.invoice_document import InvoiceDocument
from core.invoice_xml import NS, cii, ubl
from core.letterhead_worker import placeholder_values
from core.outgoing import RECIPIENT_FIELDS, RecipientData, recipient_fingerprint
from models.outgoing import Recipient
from tests.invoice_samples import invoice_data, mock_generated
import test_api as fixture


DEPARTMENT = "Stabsstelle Musterprojekte und Verwaltung"


class RecipientAddressTests(unittest.TestCase):
    def test_bt51_is_a_separate_buyer_address_line_in_each_syntax(self):
        supplement = DEPARTMENT + " & Verwaltung <Team>"
        doc = InvoiceDocument(**invoice_data(kunde_adresszusatz=supplement))
        cases = [
            (ubl(doc), ".//cac:AccountingCustomerParty/cac:Party/cac:PostalAddress", "cbc:StreetName", "cbc:AdditionalStreetName"),
            (cii(doc), ".//ram:BuyerTradeParty/ram:PostalTradeAddress", "ram:LineOne", "ram:LineTwo"),
            (cii(doc, xrechnung=True), ".//ram:BuyerTradeParty/ram:PostalTradeAddress", "ram:LineOne", "ram:LineTwo"),
        ]
        for xml, path, street, extra in cases:
            with self.subTest(path=path, xml=xml[:80]):
                root = etree.fromstring(xml)
                address = root.find(path, NS)
                self.assertEqual(address.findtext(street, namespaces=NS), doc.kunde_adresse)
                self.assertEqual(address.findtext(extra, namespaces=NS), supplement)
                self.assertEqual(len(root.findall(".//" + extra, NS)), 1)
                self.assertNotIn(b"<Team>", xml)

    def test_optional_address_line_is_omitted_when_empty(self):
        for value in (None, "", "   "):
            doc = InvoiceDocument(**invoice_data(kunde_adresszusatz=value))
            for serialize, path in ((ubl, ".//cbc:AdditionalStreetName"), (cii, ".//ram:LineTwo")):
                with self.subTest(value=value, syntax=serialize.__name__):
                    self.assertIsNone(etree.fromstring(serialize(doc)).find(path, NS))
            self.assertEqual(placeholder_values(doc, 1, 1)["empfaenger"],
                "Beispielkunde GmbH\nBeispielweg 2\n54321 Beispielstadt\nDE")

    def test_letterhead_recipient_places_department_before_street(self):
        doc = InvoiceDocument(**invoice_data(kunde_name="Stadtverwaltung Musterstadt",
            kunde_adresszusatz=DEPARTMENT, kunde_adresse="Musterweg 3", kunde_plz="12345", kunde_ort="Musterstadt"))
        self.assertEqual(placeholder_values(doc, 1, 1)["empfaenger"],
            f"Stadtverwaltung Musterstadt\n{DEPARTMENT}\nMusterweg 3\n12345 Musterstadt\nDE")

    def test_address_supplement_is_bounded_in_document_and_address_book(self):
        for model, data in ((InvoiceDocument, invoice_data()),
                            (RecipientData, {k: v for k, v in invoice_data().items() if k in RECIPIENT_FIELDS})):
            self.assertIsNone(model(**data).kunde_adresszusatz)
            self.assertEqual(model(**data, kunde_adresszusatz="  Abteilung  ").kunde_adresszusatz, "Abteilung")
            self.assertEqual(len(model(**data, kunde_adresszusatz="A" * 250).kunde_adresszusatz), 250)
            for value in ("A" * 251, "Abteilung\x00"):
                with self.subTest(model=model.__name__, value=value), self.assertRaises(ValidationError):
                    model(**data, kunde_adresszusatz=value)

    def test_empty_supplement_preserves_existing_contact_fingerprint(self):
        data = RecipientData(**{k: v for k, v in invoice_data().items() if k in RECIPIENT_FIELDS}).model_dump()
        del data["kunde_adresszusatz"]
        old_hash = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        for value in (None, ""):
            self.assertEqual(recipient_fingerprint(dict(data, kunde_adresszusatz=value)), old_hash)
        self.assertNotEqual(recipient_fingerprint(dict(data, kunde_adresszusatz=DEPARTMENT)), old_hash)


class RecipientAddressAPITests(unittest.TestCase):
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = fixture.APIRegressionTests.setUp
    headers = fixture.APIRegressionTests.headers
    reserve_number = fixture.APIRegressionTests.reserve_number
    prepare_generated_invoice = fixture.APIRegressionTests.prepare_generated_invoice

    def test_saved_document_and_contact_retain_independent_address_supplements(self):
        payload = self.prepare_generated_invoice()
        payload["document"]["kunde_adresszusatz"] = DEPARTMENT
        payload["save_recipient"] = True
        with patch("api.e_invoices_outgoing.generate_invoice_document", side_effect=mock_generated):
            response = self.client.post("/api/v1/outgoing-e-invoices/invoice", headers=self.headers(), json=payload)
            self.assertEqual(response.status_code, 201, response.text)
            invoice_id = response.json()["id"]
            url = f"/api/v1/outgoing-e-invoices/invoice/{invoice_id}"
            saved = self.client.get(url, headers=self.headers()).json()
            self.assertEqual(saved["document"]["kunde_adresszusatz"], DEPARTMENT)
            self.assertEqual(self.client.put(url, headers=self.headers(), json=payload).status_code, 200)
        contacts = self.client.get("/api/v1/outgoing/recipients", headers=self.headers()).json()["items"]
        self.assertEqual(len(contacts), 1)
        contact = contacts[0]
        self.assertEqual(contact["data"]["kunde_adresszusatz"], DEPARTMENT)
        self.assertIn(DEPARTMENT, contact["subtitle"])
        contact["data"]["kunde_adresszusatz"] = "Andere Abteilung"
        response = self.client.put(f"/api/v1/outgoing/recipients/{contact['id']}", headers=self.headers("treasurer"),
            json={"budget_id": 1, "revision": contact["revision"], "data": contact["data"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["data"]["kunde_adresszusatz"], "Andere Abteilung")
        self.assertEqual(self.client.get(url, headers=self.headers()).json()["document"]["kunde_adresszusatz"], DEPARTMENT)
        detail = self.client.get(f"/api/v1/invoices/{invoice_id}", headers=self.headers()).json()
        self.assertEqual(detail["customer_address_addition"], DEPARTMENT)

    def test_old_contact_is_reused_and_departments_remain_distinct(self):
        data = RecipientData(**{k: v for k, v in invoice_data().items() if k in RECIPIENT_FIELDS}).model_dump()
        del data["kunde_adresszusatz"]
        old_hash = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with fixture.database.SessionLocal() as db:
            db.add(Recipient(budget_id=1, name=data["kunde_name"], data=data, fingerprint=old_hash))
            db.commit()
        payload = {"budget_id": 1, "data": dict(data, kunde_adresszusatz=None)}
        self.assertEqual(self.client.post("/api/v1/outgoing/recipients", headers=self.headers("admin"), json=payload).status_code, 409)
        for department in (DEPARTMENT, "Stadtkasse"):
            payload["data"]["kunde_adresszusatz"] = department
            response = self.client.post("/api/v1/outgoing/recipients", headers=self.headers("admin"), json=payload)
            self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(len(self.client.get("/api/v1/outgoing/recipients", headers=self.headers()).json()["items"]), 3)
