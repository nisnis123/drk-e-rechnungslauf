"""Boundary tests for number ownership, atomic contacts and template scopes."""
import unittest
from copy import deepcopy
from datetime import datetime
from uuid import uuid4
from unittest.mock import patch
from pydantic import ValidationError
from core.outgoing import OutgoingSettings
from core.invoice_document import InvoiceDocument
from core.invoice_xml import ubl, cii
from core.einvoice_extract import extract_xml
import test_api as fixture
from tests.invoice_samples import invoice_data, mock_generated
from models.outgoing import OutgoingNumber, Recipient


class OutgoingWorkspaceTests(unittest.TestCase):
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = fixture.APIRegressionTests.setUp
    headers = fixture.APIRegressionTests.headers
    reserve_number = fixture.APIRegressionTests.reserve_number
    prepare_generated_invoice = fixture.APIRegressionTests.prepare_generated_invoice

    def test_unit_catalog_is_available_to_signed_in_editors(self):
        path = '/api/v1/outgoing/units'
        self.assertIn(self.client.get(path).status_code, (401, 403))
        response = self.client.get(path, headers=self.headers())
        self.assertEqual(response.status_code, 200, response.text)
        units = {unit['code']: unit for unit in response.json()}
        self.assertEqual(len(units), 2162)
        self.assertEqual(units['MTK']['name'], 'Quadratmeter')
        self.assertEqual(units['MTK']['pdf'], 'm²')

    def test_introduction_survives_template_and_invoice_create_edit_and_reload(self):
        intro = 'Sehr geehrte Frau Beispiel,\n\nAbrechnung für das Projekt A & B.'
        payload = {'name': 'Mit Einleitung', 'budget_id': None,
                   'data': {'posten': invoice_data()['posten'], 'einleitung': intro, 'zahlungsbedingung_text': 'Zahlbar in 30 Tagen'}}
        response = self.client.post('/api/v1/outgoing/templates', headers=self.headers('admin'), json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        path = '/api/v1/outgoing/templates/' + str(response.json()['id'])
        self.assertEqual(self.client.get(path, headers=self.headers()).json()['data']['einleitung'], intro)
        payload['revision'] = response.json()['revision']
        payload['data']['einleitung'] = 'Geänderter Vorlagentext'
        self.assertEqual(self.client.put(path, headers=self.headers('admin'), json=payload).status_code, 200)
        self.assertEqual(self.client.get(path, headers=self.headers()).json()['data']['einleitung'], 'Geänderter Vorlagentext')
        payload['data']['einleitung'] = 'a' * 5001
        self.assertEqual(self.client.post('/api/v1/outgoing/templates', headers=self.headers('admin'), json=payload).status_code, 422)

        invoice = self.prepare_generated_invoice()
        invoice['document']['einleitung'] = intro
        invoice['notes'] = 'Nur interne Notiz'
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            response = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=invoice)
            self.assertEqual(response.status_code, 201, response.text)
            invoice_id = response.json()['id']
            path = f'/api/v1/outgoing-e-invoices/invoice/{invoice_id}'
            self.assertEqual(self.client.get(path, headers=self.headers()).json()['document']['einleitung'], intro)
            details = self.client.get(f'/api/v1/invoices/{invoice_id}', headers=self.headers()).json()
            self.assertEqual(details['introduction'], intro)
            xml = self.client.get(f'/api/v1/invoices/{invoice_id}/xml', headers=self.headers()).content
            self.assertIn(intro, extract_xml(xml)['metadaten']['rechnungstexte'][0]['text'])
            self.assertNotIn('Nur interne Notiz', xml.decode())
            for value in ['Neue Einleitung', None]:
                invoice['document']['einleitung'] = value
                version = self.client.get(path, headers=self.headers()).json()['version']
                edited = self.client.put(path, headers={**self.headers(), 'If-Match': str(version)}, json=invoice)
                self.assertEqual(edited.status_code, 200, edited.text)
                self.assertEqual(self.client.get(path, headers=self.headers()).json()['document']['einleitung'], value)
                self.assertEqual(self.client.get(f'/api/v1/invoices/{invoice_id}', headers=self.headers()).json()['introduction'], value)

    def test_reservations_idempotent_owned_scoped_and_not_reused(self):
        # A supplier's coincidentally identical number does not consume ours.
        from models.invoice import Invoice
        with fixture.database.SessionLocal() as db:
            db.add(Invoice(invoice_number='2026-B1-10-0001', is_outgoing=False,
                           supplier_name='Independent supplier', amount=1, budget_id=1, creator_id=1))
            db.commit()
        key = str(uuid4())
        number = self.reserve_number(key=key)
        self.assertEqual(number, '2026-B1-10-0001')
        self.assertEqual(self.reserve_number(key=key), number)
        self.assertEqual(self.reserve_number(), '2026-B1-10-0002')
        self.assertEqual(self.client.post('/api/v1/outgoing/number', headers=self.headers('outsider'),
            json={'budget_id': 1, 'invoice_date': '2026-10-20', 'key': key}).status_code, 403)
        stolen = self.client.post('/api/v1/outgoing/number', headers=self.headers('treasurer'),
            json={'budget_id': 1, 'invoice_date': '2026-10-20', 'key': key})
        self.assertEqual(stolen.status_code, 409)
        data = invoice_data(rechnungsnummer=number)
        with patch('api.e_invoices_outgoing.generate_invoice_document') as worker:
            for username, changes in [('treasurer', {}), ('member', {'rechnungsnummer': 'MANUAL'}), ('member', {'rechnungsdatum': '2026-10-21', 'faelligkeitsdatum': '2026-11-04'})]:
                response = self.client.post('/api/v1/outgoing-e-invoices/generate?budget_id=1',
                    headers=self.headers(username), json={**data, **changes})
                self.assertEqual(response.status_code, 409, response.text)
            worker.assert_not_called()

    def test_save_contacts_and_number_consumption_atomic_and_immutable(self):
        payload = self.prepare_generated_invoice()
        payload["save_recipient"] = True
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            response = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload)
            self.assertEqual(response.status_code, 201, response.text)
            invoice_id = response.json()['id']
            self.assertEqual(self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload).status_code, 409)
            modified = deepcopy(payload); modified['document']['rechnungsnummer'] = 'MANUAL'
            self.assertEqual(self.client.put(f'/api/v1/outgoing-e-invoices/invoice/{invoice_id}', headers=self.headers(), json=modified).status_code, 422)
            self.assertEqual(self.client.put(f'/api/v1/invoices/{invoice_id}', headers=self.headers(), json={'invoice_number': 'MANUAL'}).status_code, 422)
            # Re-generation does not duplicate a contact snapshot.
            self.assertEqual(self.client.put(f'/api/v1/outgoing-e-invoices/invoice/{invoice_id}', headers=self.headers(), json=payload).status_code, 200)
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.query(Recipient).count(), 1)
            self.assertEqual(db.query(OutgoingNumber).one().invoice_id, invoice_id)
        self.assertEqual(len(self.client.get('/api/v1/outgoing/recipients?search=Beispiel', headers=self.headers()).json()['items']), 1)
        self.assertEqual(self.client.get('/api/v1/outgoing/recipients', headers=self.headers('outsider')).json()['items'], [])
        recipient_id = self.client.get('/api/v1/outgoing/recipients', headers=self.headers()).json()['items'][0]['id']
        self.assertEqual(self.client.get(f'/api/v1/outgoing/recipients/{recipient_id}', headers=self.headers('outsider')).status_code, 404)
        self.assertEqual(self.client.get(f'/api/v1/outgoing/recipients/{recipient_id}', headers=self.headers('admin')).status_code, 200)
        self.assertEqual(self.client.get(f'/api/v1/outgoing/recipients/{recipient_id}', headers=self.headers('treasurer')).status_code, 200)
        contact = self.client.get(f'/api/v1/outgoing/recipients/{recipient_id}', headers=self.headers()).json()
        contact['data']['kunde_name'] = 'Neue Anschrift im Adressbuch'
        response = self.client.put(f'/api/v1/outgoing/recipients/{recipient_id}', headers=self.headers('treasurer'),
            json={'budget_id': 1, 'revision': contact['revision'], 'data': contact['data']})
        self.assertEqual(response.status_code, 200, response.text)
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.get(fixture.Invoice, invoice_id).document_data['kunde_name'], payload['document']['kunde_name'])

    def test_failed_workflow_keeps_reservation_but_no_contact_or_invoice(self):
        payload = self.prepare_generated_invoice()
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated), patch('api.invoices.Workflow.init', side_effect=fixture.HTTPException(409, 'test')):
            response = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload)
            self.assertEqual(response.status_code, 409)
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.query(Recipient).count(), 0)
            self.assertEqual(db.query(fixture.Invoice).count(), 2)
            self.assertIsNone(db.query(OutgoingNumber).one().invoice_id)
        self.assertEqual(self.client.post('/api/v1/invoices/', headers=self.headers(), json={
            'invoice_number': 'MANUAL', 'description': 'test', 'amount': 10, 'budget_id': 1, 'is_outgoing': True}).status_code, 422)

    def test_contact_is_not_saved_without_explicit_choice(self):
        payload = self.prepare_generated_invoice()
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            response = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.query(Recipient).count(), 0)

    def test_optional_delivery_preference_is_not_part_of_the_billing_address(self):
        url = '/api/v1/outgoing/recipients'
        headers = self.headers('admin')
        data = {key: value for key, value in invoice_data().items() if key.startswith('kunde')}
        base = {'budget_id': 1, 'data': data}
        preference = {'format': 'xrechnung', 'include_additional_file': True}
        result = self.client.post(url, headers=headers, json=base | {'delivery_preference': preference})
        self.assertEqual(result.status_code, 201, result.text)
        item = result.json()
        self.assertNotIn('_delivery', item['data'])
        self.assertEqual(item['delivery_preference'], preference)
        self.assertEqual(self.client.post(url, headers=headers, json=base).status_code, 409)
        path = f"{url}/{item['id']}"
        def update(revision, **patch):
            return self.client.put(path, headers=headers, json=base | {'revision': revision} | patch)
        self.assertEqual(update(1, delivery_preference={'format': 'pdf'}).status_code, 422)
        self.assertEqual(update(1, delivery_preference={'include_additional_file': 'true'}).status_code, 422)
        self.assertEqual(update(1).json()['delivery_preference'], preference)
        self.assertEqual(update(1, delivery_preference=None).status_code, 409)
        self.assertEqual(self.client.get(path, headers=headers).json()['delivery_preference'], preference)
        self.assertIsNone(update(2, delivery_preference=None).json()['delivery_preference'])

    def test_budget_choices_require_current_bookability_and_keep_access_scope(self):
        with fixture.database.SessionLocal() as db:
            db.get(fixture.OrganizationalUnit, 1).voted = True
            db.query(fixture.UserOrgUnit).filter_by(user_id=1).one().responsible = True
            for key, fields in enumerate([
                {"start_date": datetime(2025, 1, 1), "end_date": datetime(2025, 12, 31)},
                {"start_date": datetime(2027, 1, 1), "end_date": datetime(2027, 12, 31)},
                {"end_date": datetime(2026, 12, 30)},
                {"plan_status": "carried"},
                {"is_archived": True},
                {"retention_purged_at": datetime(2026, 12, 1)},
                {"plan_status": "provisional"},
            ], start=3):
                db.add(fixture.Budget(**({"id": key, "name": f"Budget {key}", "org_unit_id": 1,
                    "start_date": datetime(2026, 1, 1), "end_date": datetime(2026, 12, 31)} | fields)))
            db.commit()
        for directory in ("recipient-budgets", "template-budgets"):
            path = "/api/v1/outgoing/" + directory
            for username, expected in (("member", [1, 9]), ("admin", [1, 2, 9])):
                headers = self.headers(username)
                response = self.client.get(path, headers=headers)
                self.assertEqual([row["id"] for row in response.json()["items"]], expected)
                self.assertEqual(self.client.get(path + "?search=B3", headers=headers).json()["items"], [])
        path = "/api/v1/outgoing/template-budgets/"
        self.assertEqual(self.client.get(path + "3", headers=self.headers("admin")).status_code, 404)
        self.assertEqual(self.client.get(path + "2", headers=self.headers()).status_code, 404)
        self.assertEqual(self.client.get(path + "9", headers=self.headers()).status_code, 200)

    def test_historical_scopes_remain_readable_but_cannot_be_assigned_again(self):
        headers = self.headers("admin")
        contacts, templates = "/api/v1/outgoing/recipients", "/api/v1/outgoing/templates"
        contact = {"budget_id": 1, "data": {k: v for k, v in invoice_data().items() if k.startswith("kunde")}}
        template = {"name": "Projekt", "budget_id": 1, "data": {"posten": invoice_data()["posten"],
                    "zahlungsbedingung_text": "Zahlbar in 30 Tagen"}}
        old_contact = self.client.post(contacts, headers=headers, json=contact).json()
        old_template = self.client.post(templates, headers=headers, json=template).json()
        self.assertTrue(old_template["budget_bookable"])
        with fixture.database.SessionLocal() as db:
            budget = db.get(fixture.Budget, 1)
            budget.start_date, budget.end_date = datetime(2025, 1, 1), datetime(2025, 12, 31)
            db.commit()
        contact_path = f"{contacts}/{old_contact['id']}"
        template_path = f"{templates}/{old_template['id']}"
        self.assertEqual(self.client.get(contact_path, headers=headers).json()["budget_id"], 1)
        self.assertFalse(self.client.get(template_path, headers=headers).json()["budget_bookable"])
        self.assertFalse(self.client.get(templates, headers=headers).json()["items"][0]["budget_bookable"])
        contact["data"]["kunde_name"] = "Updated contact"
        self.assertEqual(self.client.post(contacts, headers=headers, json=contact).status_code, 409)
        self.assertEqual(self.client.post(templates, headers=headers, json=template).status_code, 409)
        self.assertEqual(self.client.put(contact_path, headers=headers, json=contact | {"revision": 1}).status_code, 200)
        self.assertEqual(self.client.put(template_path, headers=headers, json=template | {"revision": 1}).status_code, 200)
        moved = self.client.put(template_path, headers=headers, json=template | {"revision": 2, "budget_id": 2})
        self.assertTrue(moved.json()["budget_bookable"])
        self.assertEqual(self.client.put(template_path, headers=headers, json=template | {"revision": 3}).status_code, 409)

    def test_contact_crud_permissions_revision_duplicates_and_invoice_snapshot(self):
        data = {key: value for key, value in invoice_data().items() if key.startswith('kunde') or key == 'kundennummer'}
        payload = {'budget_id': 1, 'data': data}
        url = '/api/v1/outgoing/recipients'
        self.assertEqual(self.client.post(url, headers=self.headers(), json=payload).status_code, 403)
        self.assertEqual(self.client.post(url, headers=self.headers('outsider'), json=payload).status_code, 403)
        made = self.client.post(url, headers=self.headers('admin'), json=payload)
        self.assertEqual(made.status_code, 201, made.text)
        item = made.json(); path = f"{url}/{item['id']}"
        self.assertEqual(self.client.post(url, headers=self.headers('treasurer'), json=payload).status_code, 409)
        payload.update(revision=1); payload['data']['kunde_name'] = 'Geänderter Empfänger'
        self.assertEqual(self.client.put(path, headers=self.headers(), json=payload).status_code, 403)
        self.assertEqual(self.client.put(path, headers=self.headers('treasurer'), json=payload).status_code, 200)
        self.assertEqual(self.client.put(path, headers=self.headers('admin'), json=payload).status_code, 409)
        # Elected-office membership grants maintenance, while retaining budget scope.
        with fixture.database.SessionLocal() as db:
            db.get(fixture.OrganizationalUnit, 1).voted = True
            db.commit()
        payload['revision'] = 2
        self.assertEqual(self.client.put(path, headers=self.headers(), json=payload).status_code, 200)
        payload['budget_id'] = 2
        self.assertEqual(self.client.post(url, headers=self.headers(), json=payload).status_code, 403)
        self.assertEqual(self.client.get(path, headers=self.headers('outsider')).status_code, 404)
        directory = '/api/v1/outgoing/recipient-budgets'
        self.assertEqual(self.client.get(directory + '?search=B1', headers=self.headers()).json()['items'][0]['id'], 1)
        self.assertEqual(self.client.get(directory + '?search=B2', headers=self.headers()).json()['items'], [])
        templates = self.client.get('/api/v1/outgoing/template-budgets?search=b2', headers=self.headers('treasurer'))
        self.assertEqual([row['id'] for row in templates.json()['items']], [2])
        # Secretariat may create; invalid addresses and overposting are rejected.
        payload['data']['kunde_name'] = 'Sekretariat-Kontakt'
        headers = self.headers('outsider', roles=['secretary'])
        self.assertEqual(self.client.post(url, headers=headers, json=payload).status_code, 201)
        payload['data']['kunde_email'] = 'invalid'
        self.assertEqual(self.client.post(url, headers=headers, json=payload).status_code, 422)
        payload['data']['kunde_email'] = None; payload['data']['admin'] = True
        self.assertEqual(self.client.post(url, headers=headers, json=payload).status_code, 422)

    def test_defaults_format_validation_permissions_and_revision(self):
        response = self.client.get('/api/v1/outgoing/settings', headers=self.headers())
        defaults = response.json()
        self.assertEqual(defaults['settings']['tax_category'], 'E')
        self.assertEqual(defaults['settings']['payment_days'], 30)
        self.assertEqual(self.client.put('/api/v1/outgoing/settings', headers=self.headers(), json=defaults).status_code, 403)
        defaults['settings']['number_format'] = 'AR/{year}/{seq}'
        self.assertEqual(self.client.put('/api/v1/outgoing/settings', headers=self.headers('admin'), json=defaults).status_code, 200)
        self.assertEqual(self.client.put('/api/v1/outgoing/settings', headers=self.headers('treasurer'), json=defaults).status_code, 409)
        self.assertEqual(self.reserve_number(), 'AR/2026/0001')
        for fmt in ['fixed', '{seq.__class__}', '{seq}{seq}', '{seq}\nA', '{seq}:{budget}', '{seq}{unknown}']:
            with self.subTest(fmt=fmt), self.assertRaises(ValidationError):
                OutgoingSettings(number_format=fmt)

    def test_tax_reason_catalog_permissions_deactivation_and_reset(self):
        path = '/api/v1/outgoing/tax-reasons'
        settings_path = '/api/v1/outgoing/settings'
        admin, treasurer, member = self.headers('admin'), self.headers('treasurer'), self.headers()
        default = self.client.get(path, headers=member).json()
        tafelladen = next(entry for entry in default['items'] if 'Tafelladen' in entry['label'])
        self.assertEqual(tafelladen['basis'], '§ 4 Nr. 18 UStG')
        self.assertTrue(all(entry['enabled'] for entry in default['items']))
        self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.get(path + '?include_disabled=true', headers=member).status_code, 403)
        self.assertEqual(self.client.put(path, headers=member, json=default).status_code, 403)
        self.assertEqual(self.client.post(path + '/reset', headers=member,
                                          json={'revision': default['revision']}).status_code, 403)

        settings = self.client.get(settings_path, headers=treasurer).json()
        settings['settings'].update(exemption_reason=tafelladen['basis'], number_format='AR/{year}/{seq}')
        self.assertEqual(self.client.put(settings_path, headers=treasurer, json=settings).status_code, 200)
        line = invoice_data()['posten'][0]
        line.update(steuerkategorie='E', umsatzsteuersatz='0', steuerbefreiungsgrund=tafelladen['basis'])
        template = self.client.post('/api/v1/outgoing/templates', headers=admin, json={
            'name': 'Tafel', 'budget_id': None, 'data': {'posten': [line], 'zahlungsbedingung_text': 'Zahlbar in 30 Tagen'},
        })
        self.assertEqual(template.status_code, 201, template.text)

        current = self.client.get(path + '?include_disabled=true', headers=treasurer).json()
        custom = {'category': 'E', 'basis': '§ 4 Nr. 18 Satz 1 UStG',
                  'label': 'Weiteres soziales Angebot', 'help': 'Hinweistext für die Auswahl', 'enabled': True}
        for entry in current['items']:
            if entry['basis'] == tafelladen['basis']:
                entry['enabled'] = False
        payload = {**current, 'items': [custom, *current['items']]}
        saved = self.client.put(path, headers=treasurer, json=payload)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.client.get(path + '?include_disabled=true', headers=admin).json(), saved.json())
        active = self.client.get(path, headers=member).json()['items']
        self.assertIn(custom, active)
        self.assertNotIn(tafelladen['basis'], [entry['basis'] for entry in active])
        self.assertEqual(self.client.put(path, headers=admin, json=payload).status_code, 409)
        self.assertEqual(self.client.post(path + '/reset', headers=admin,
                                          json={'revision': current['revision']}).status_code, 409)

        stored = self.client.get(settings_path, headers=admin).json()['settings']
        self.assertEqual(stored['exemption_reason'], tafelladen['basis'])
        self.assertEqual(stored['number_format'], 'AR/{year}/{seq}')
        editor = self.client.get(settings_path + '?for_editor=true', headers=member).json()['settings']
        self.assertIsNone(editor['exemption_reason'])
        template_path = f"/api/v1/outgoing/templates/{template.json()['id']}"
        template_line = self.client.get(template_path, headers=admin).json()['data']['posten'][0]
        self.assertEqual(template_line['steuerbefreiungsgrund'], tafelladen['basis'])

        restored = self.client.post(path + '/reset', headers=admin, json={'revision': saved.json()['revision']})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()['items'], default['items'])
        restored_editor = self.client.get(settings_path + '?for_editor=true', headers=member).json()['settings']
        self.assertEqual(restored_editor['exemption_reason'], tafelladen['basis'])

    def test_tax_reason_catalog_rejects_invalid_and_ambiguous_entries(self):
        path = '/api/v1/outgoing/tax-reasons'
        admin = self.headers('admin')
        catalog = self.client.get(path, headers=admin).json()
        item = catalog['items'][0]
        for entries in ([{**item, 'basis': ' '}], [{**item, 'help': 'x' * 1001}], [{**item, 'category': 'S'}],
                        [item, {**item, 'basis': item['basis'].upper(), 'enabled': False}]):
            with self.subTest(entries=entries):
                response = self.client.put(path, headers=admin, json={'revision': catalog['revision'], 'items': entries})
                self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.get(path, headers=admin).json(), catalog)

    def test_templates_scope_responsibility_revision_and_bounded_schema(self):
        data = {'name': 'Sanitätsdienst', 'budget_id': None, 'data': {'posten': invoice_data()['posten'], 'zahlungsbedingung_text': 'Zahlbar in 30 Tagen'}}
        self.assertEqual(self.client.post('/api/v1/outgoing/templates', headers=self.headers(), json=data).status_code, 403)
        created = self.client.post('/api/v1/outgoing/templates', headers=self.headers('admin'), json=data)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertTrue(created.json()['can_manage'])
        data['budget_id'] = 1
        self.assertEqual(self.client.post('/api/v1/outgoing/templates', headers=self.headers(), json=data).status_code, 403)
        with fixture.database.SessionLocal() as db:
            db.query(fixture.UserOrgUnit).filter_by(user_id=1).one().responsible = True
            db.commit()
        created = self.client.post('/api/v1/outgoing/templates', headers=self.headers(), json=data)
        self.assertEqual(created.status_code, 201, created.text)
        path = '/api/v1/outgoing/templates/' + str(created.json()['id'])
        self.assertEqual(self.client.get(path, headers=self.headers()).status_code, 200)
        self.assertEqual(self.client.get(path, headers=self.headers('outsider')).status_code, 404)
        self.assertEqual(len(self.client.get('/api/v1/outgoing/templates', headers=self.headers('outsider')).json()['items']), 1)
        data['revision'] = 1
        self.assertEqual(self.client.put(path, headers=self.headers(), json=data).status_code, 200)
        self.assertEqual(self.client.put(path, headers=self.headers(), json=data).status_code, 409)
        data['revision'] = 2; data['budget_id'] = 2
        self.assertEqual(self.client.put(path, headers=self.headers(), json=data).status_code, 403)
        data['budget_id'] = None
        self.assertEqual(self.client.put(path, headers=self.headers(), json=data).status_code, 403)
        self.assertEqual(self.client.delete(path + '?revision=2', headers=self.headers()).status_code, 204)
        data['data']['rechnungsnummer'] = 'MANUAL'
        self.assertEqual(self.client.post('/api/v1/outgoing/templates', headers=self.headers('admin'), json=data).status_code, 422)

    def test_template_comma_values_can_be_created_updated_and_reloaded(self):
        line = invoice_data()['posten'][0]
        line.update(menge='2,5', einzelpreis_netto='10,50', rabatt_prozent='2,5', umsatzsteuersatz='19,0')
        payload = {'name': 'Kommawerte', 'budget_id': None,
                   'data': {'posten': [line], 'zahlungsbedingung_text': 'Zahlbar in 30 Tagen'}}
        response = self.client.post('/api/v1/outgoing/templates', headers=self.headers('admin'), json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        template = response.json()
        saved = template['data']['posten'][0]
        for field in ('menge', 'einzelpreis_netto', 'rabatt_prozent', 'umsatzsteuersatz'):
            self.assertEqual(saved[field], line[field].replace(',', '.'))
        path = f"/api/v1/outgoing/templates/{template['id']}"
        payload['revision'] = template['revision']
        line.update(einzelpreis_netto='38,25', rabatt_prozent='0', rabatt_betrag='1,25')
        response = self.client.put(path, headers=self.headers('admin'), json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        reloaded = self.client.get(path, headers=self.headers('admin')).json()['data']['posten'][0]
        self.assertEqual(reloaded['einzelpreis_netto'], '38.25')
        self.assertEqual(reloaded['rabatt_betrag'], '1.25')

    def test_invoice_comma_values_can_be_previewed_saved_and_updated(self):
        payload = self.prepare_generated_invoice()
        line = payload['document']['posten'][0]
        line.update(menge='2,5', einzelpreis_netto='10,50', rabatt_betrag='1,25', umsatzsteuersatz='19,0')
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            response = self.client.post('/api/v1/outgoing-e-invoices/generate?budget_id=1&format=xrechnung',
                headers=self.headers(), json=payload['document'])
            self.assertEqual(response.status_code, 200, response.text)
            response = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload)
            self.assertEqual(response.status_code, 201, response.text)
            invoice_id = response.json()['id']
            with fixture.database.SessionLocal() as db:
                document = db.get(fixture.Invoice, invoice_id).document_data
                self.assertEqual(document['posten'][0]['einzelpreis_netto'], '10.50')
                self.assertEqual(InvoiceDocument(**{k: v for k, v in document.items() if not k.startswith('_')}).net, 25)
            line['einzelpreis_netto'] = '38,25'
            response = self.client.put(f'/api/v1/outgoing-e-invoices/invoice/{invoice_id}', headers=self.headers(), json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            with fixture.database.SessionLocal() as db:
                self.assertEqual(db.get(fixture.Invoice, invoice_id).document_data['posten'][0]['einzelpreis_netto'], '38.25')


class AbsoluteDiscountTests(unittest.TestCase):
    def test_exact_absolute_discount_roundtrip_both_formats(self):
        data = invoice_data()
        data['posten'][0].update(rabatt_betrag='12.34', steuerkategorie='E', umsatzsteuersatz='0', steuerbefreiungsgrund='Umsatzsteuerbefreite Leistung')
        doc = InvoiceDocument(**data)
        self.assertEqual(str(doc.net), '87.66')
        self.assertEqual(doc.tax, 0)
        for content in [ubl(doc), cii(doc)]:
            self.assertEqual(extract_xml(content)['metadaten']['gesamtbetrag_brutto'], '87.66')
            self.assertNotIn(b'MultiplierFactorNumeric', content)
            self.assertNotIn(b'CalculationPercent', content)
        for changes in [{'rabatt_prozent': 1}, {'rabatt_betrag': '100.01'}, {'rabatt_betrag': '-1'}, {'rabatt_betrag': '0.001'}]:
            modified = deepcopy(data); modified['posten'][0].update(changes)
            with self.assertRaises(ValidationError): InvoiceDocument(**modified)
