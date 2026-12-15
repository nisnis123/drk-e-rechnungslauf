"""Read-only invoice source details: no intake activation or float conversion."""
from unittest import TestCase
from unittest.mock import patch

import test_mailbox
from models.budget import Budget
from models.invoice import Invoice
from models.mailbox import InboxDocument, InboxMailboxAction
from models.process import ProcessHead
from models.user_org_unit import UserOrgUnit

INBOX = test_mailbox.INBOX


class MailboxPreviewTests(TestCase):
    setUpClass = classmethod(test_mailbox.MailboxTests.setUpClass.__func__)
    setUp = test_mailbox.MailboxTests.setUp
    local_session = test_mailbox.MailboxTests.local_session
    source = test_mailbox.MailboxTests.source
    imported = test_mailbox.MailboxTests.imported

    def secretary(self):
        self.local_session(roles=['secretary'], username='secretary', subject='secretary')

    def details(self, document_id, version=1):
        return self.client.get(INBOX + f'/documents/{document_id}/details', params={'version': version})

    def test_source_details_work_without_active_process_and_do_not_modify_finances(self):
        _, document_id = self.imported(xml=True)
        metadata = {'rechnungsnummer': 'SOURCE-1', 'waehrung': 'CHF',
                    'gesamtbetrag_brutto': '9999999999999999.99',
                    'posten': [{'positionsnummer': '1', 'beschreibung': '<script>plain source text</script>',
                                'menge': '123456789.001250', 'einzelpreis_netto': '0.000125',
                                'positions_gesamtpreis_netto': '15432.098625156250', 'umsatzsteuersatz': '0'}]}
        with self.sessions() as db:
            db.query(ProcessHead).one().active_id = None
            row = db.get(InboxDocument, document_id)
            row.extracted = {**row.extracted, 'metadata': metadata}
            db.commit()
        self.secretary()
        self.assertEqual(self.client.get('/api/v1/incoming-e-invoices/requirements').status_code, 409)
        with patch('api.inbox.check_incoming') as recheck:
            response = self.details(document_id)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['metadata'], metadata)
            self.assertEqual(response.json()['validation_report']['status'], 'gueltig')
            recheck.assert_not_called()
        self.assertEqual(set(response.json()), {'id', 'version', 'filename', 'media_type',
                                               'metadata', 'validation_report', 'validation_error'})
        with self.sessions() as db:
            self.assertEqual(db.query(Invoice).count(), 0)
            self.assertEqual(db.query(InboxMailboxAction).count(), 0)
            self.assertEqual(db.get(Budget, 1).remaining_amount, 1000)
            self.assertEqual(db.get(InboxDocument, document_id).version, 1)

    def test_access_follows_document_scope_and_rejects_admin_without_financial_role(self):
        _, document_id = self.imported(xml=True)
        self.assertEqual(self.details(document_id).status_code, 403)
        member = self.local_session(roles=[], username='member', subject='member')
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=member, org_unit_id=1, responsible=False))
            db.commit()
        self.assertEqual(self.details(document_id).status_code, 404)
        with self.sessions() as db:
            db.get(InboxDocument, document_id).budget_id = 2
            db.commit()
        self.assertEqual(self.details(document_id).status_code, 404)
        with self.sessions() as db:
            db.get(InboxDocument, document_id).budget_id = 1
            db.commit()
        self.assertEqual(self.details(document_id).status_code, 200)

    def test_stale_and_quarantined_documents_are_not_previewed(self):
        _, document_id = self.imported(xml=True)
        self.secretary()
        self.assertEqual(self.details(document_id, version=2).status_code, 409)
        with self.sessions() as db:
            row = db.get(InboxDocument, document_id)
            row.status, row.error_code = 'quarantined', 'DOCUMENT_INVALID'
            db.commit()
        self.assertEqual(self.details(document_id).status_code, 409)

    def test_plain_pdf_and_completed_documents_remain_readable_without_fabricated_metadata(self):
        _, document_id = self.imported()
        self.secretary()
        response = self.details(document_id)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['metadata'], {})
        self.assertEqual(response.json()['media_type'], 'application/pdf')
        with self.sessions() as db:
            db.get(InboxDocument, document_id).status = 'ignored'
            db.commit()
        self.assertEqual(self.details(document_id).status_code, 200)
