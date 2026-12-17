"""From a synthetic BT-20 through treasury approval to the budget journal."""
from decimal import Decimal
import unittest

import database
import test_api
import test_incoming_documents
from core.budget_journal import read_budget_journal
from core.invoice_balance import balance
from core.payment_discount import after_discount, REASON
from models.audit import BudgetEntry
from models.budget import Budget
from models.invoice import Invoice
from models.user_org_unit import UserOrgUnit


class PaymentSetup(unittest.TestCase):
    PROCESS_POLICY = 3
    headers = test_api.APIRegressionTests.headers
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)
    create = test_incoming_documents.IncomingPersistenceTests.create

    def setUp(self):
        test_incoming_documents.IncomingPersistenceTests.setUp(self)
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1, org_unit_id=1).one().responsible = True
            db.commit()
        created = self.create_discount_invoice()
        self.assertEqual(created.status_code, 201, created.text)
        self.id = created.json()['id']
        self.base = '/api/v1/workflows/invoice/' + self.id
        self.approve = self.command()

    def create_discount_invoice(self):
        self.data = self.data.replace(b'</Invoice>', b'''<cac:PaymentTerms><cbc:Note>
#SKONTO#TAGE=14#PROZENT=2.00#
#SKONTO#TAGE=21#PROZENT=1.00#BASISBETRAG=51.50#
</cbc:Note></cac:PaymentTerms></Invoice>''')
        return self.create()

    def command(self):
        steps = self.client.get(self.base, headers=self.headers()).json()
        step = next(s for s in steps if not s['completed'])
        return dict(expected_invoice_version=step['invoice_version'], expected_step_id=step['step_id'],
                    expected_step_position=step['step_position'])

    def execute(self, command, user='treasurer', **extra):
        return self.client.post(self.base + '/execute', headers=self.headers(user), json={**command, **extra})

    def options(self, user='treasurer'):
        response = self.client.get(self.base + '/actionrequired/', headers=self.headers(user))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['discount_options']

    def ready(self):
        approved = self.execute(self.approve, 'member')
        self.assertEqual(approved.status_code, 200, approved.text)
        return self.command()


class PaymentDiscountTests(PaymentSetup):
    def test_on_deadline_releases_discount_once_and_preserves_original(self):
        payment = self.ready()
        self.assertEqual(self.options('member'), [])
        self.assertEqual(self.options()[0], dict(index=0, amount='67.62', percent='2.00', original='69.00',
                                                deadline='2026-11-03', deduction='1.38'))
        paid = dict(**payment, payment_date='2026-11-03', discount_index=0)
        response = self.execute(paid)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotEqual(self.execute(paid).status_code, 200)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, self.id)
            self.assertEqual(invoice.amount, Decimal('119.00'))
            self.assertEqual(invoice.xml_blob, self.data)
            value = balance(db, invoice)
            self.assertEqual((value.original, value.discount, value.paid, value.outstanding, value.refundable),
                             (Decimal('69.00'), Decimal('1.38'), Decimal('67.62'), 0, 0))
            self.assertEqual(after_discount(db, invoice), {1: Decimal('117.62')})
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9782.38'))
            entry = db.query(BudgetEntry).filter_by(invoice_id=self.id, reason=REASON).one()
            self.assertEqual(entry.incoming_delta, Decimal('-1.38'))
            journal = read_budget_journal(db, 1, page=1, page_size=100, search='SYNTHETIC')
            self.assertEqual(journal['items'][0].amount, Decimal('117.62'))

    def test_wrong_role_date_or_amount_does_not_change_budget(self):
        self.assertEqual(self.options(), [])
        self.assertEqual(self.execute(self.approve, 'member', discount_index=0, payment_date='2026-10-25').status_code, 422)
        payment = self.ready()
        self.assertNotEqual(self.execute(payment, 'member', discount_index=0, payment_date='2026-11-03').status_code, 200)
        for extra in [dict(discount_index=0), dict(discount_index=0, payment_date='2026-11-04'),
                      dict(discount_index=2, payment_date='2026-10-25'),
                      dict(discount_index=0, payment_date='2026-10-25', deduction='69.00')]:
            self.assertEqual(self.execute(payment, **extra).status_code, 422)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9781.00'))
            self.assertIsNone(db.get(Invoice, self.id).payment_date)
        response = self.execute(payment, payment_date='2026-11-04', discount_index=1)
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            self.assertEqual(balance(db, db.get(Invoice, self.id)).paid, Decimal('68.48'))
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9781.52'))

    def test_full_payment_does_not_release_budget_automatically(self):
        response = self.execute(self.ready(), payment_date='2026-10-21')
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9781.00'))
            self.assertEqual(balance(db, db.get(Invoice, self.id)).paid, Decimal('69.00'))

    def test_split_budget_releases_exact_cents_and_caps_later_credits(self):
        from datetime import date
        from core.payment_discount import book_discount, payment_options
        from models.invoice import InvoiceBudgetAllocation
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, self.id)
            invoice.budget_allocations = [InvoiceBudgetAllocation(budget_id=1, amount=Decimal('40')),
                                          InvoiceBudgetAllocation(budget_id=2, amount=Decimal('79'))]
            db.get(Budget, 1).remaining_amount += 79
            db.get(Budget, 2).remaining_amount -= 79
            invoice.payment_date = date(2026, 10, 28)
            db.flush()
            info = book_discount(db, invoice, 2, balance(db, invoice), 0)
            self.assertEqual(info['budget_shares'], {'1': '0.47', '2': '0.91'})
            self.assertEqual(after_discount(db, invoice), {1: Decimal('39.53'), 2: Decimal('78.09')})
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9860.47'))
            self.assertEqual(db.get(Budget, 2).remaining_amount, Decimal('9821.91'))
            self.assertEqual(payment_options(invoice, balance(db, invoice)), [])

    def test_changed_payable_or_partial_payment_excludes_automatic_discount(self):
        from core.payment_discount import payment_options
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, self.id)
            invoice.payment_amount = Decimal('67.62')
            self.assertEqual(payment_options(invoice, balance(db, invoice)), [])
            invoice.payment_amount = Decimal('69.00')
            invoice.cash_paid_amount = Decimal('1.00')
            self.assertEqual(payment_options(invoice, balance(db, invoice)), [])
