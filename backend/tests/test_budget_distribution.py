"""Multi-budget accounting, partial approvals and inherited leadership scope."""
from decimal import Decimal
from uuid import uuid4
import unittest
from pydantic import ValidationError
import test_api as fixture
from api.invoices import create_invoice_record
from core.budget_distribution import amounts
from models.budget import Budget
from models.invoice import Invoice
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit
from schema.invoice import InvoiceCreate


class BudgetDistributionTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    headers = fixture.APIRegressionTests.headers

    def setUp(self):
        fixture.APIRegressionTests.setUp(self)
        with fixture.database.SessionLocal() as db:
            for row in db.query(UserOrgUnit):
                row.responsible = True
            db.add(OrganizationalUnit(id=3, name='Leitung', voted=True))
            db.flush()
            for id in [1, 2]:
                db.get(OrganizationalUnit, id).parent_id = 3
            db.add(UserOrgUnit(user_id=3, org_unit_id=3, responsible=True))
            db.commit()

    def distribution(self):
        return [dict(position='manual:plasters', description='Pflaster', amount='60.00', quantity='100',
            shares=[dict(budget_id=1, amount='30.00', quantity='50'), dict(budget_id=2, amount='30.00', quantity='50')])]

    def make(self, amount='100', **changes):
        values = dict(invoice_number=str(uuid4()), description='Gemeinsame Bestellung', is_outgoing=False,
            amount=amount, currency='EUR', budget_id=1, budget_distribution=self.distribution()) | changes
        with fixture.database.SessionLocal() as db:
            row = create_invoice_record(db, InvoiceCreate(**values), 2, True)
            id = row.id
            db.commit()
            return id

    def execute(self, id, user='member', roles=None, comment=None):
        headers = self.headers(user, roles)
        invoice = self.client.get(f'/api/v1/invoices/{id}', headers=headers).json()
        steps = self.client.get(f'/api/v1/workflows/invoice/{id}', headers=headers).json()
        step = next(s for s in steps if not s['completed'])
        return self.client.post(f'/api/v1/workflows/invoice/{id}/execute', headers=headers, json={
            'expected_invoice_version': invoice['version'], 'expected_step_id': step['step_id'], 'expected_step_position': step['step_position'],
            **({'comment':comment} if comment is not None else {})})

    def test_comments_of_all_partial_approvers_are_attached_to_the_shared_step(self):
        id = self.make()
        response = self.execute(id, comment='Anteil der Bereitschaft geprüft.')
        self.assertEqual(response.status_code, 200, response.text)
        steps = self.client.get(f'/api/v1/workflows/invoice/{id}', headers=self.headers()).json()
        self.assertFalse(steps[0]['completed'])
        self.assertEqual([c['comment'] for c in steps[0]['comments']], ['Anteil der Bereitschaft geprüft.'])
        response = self.execute(id, 'outsider', comment='Anteil der Jugend geprüft.')
        self.assertEqual(response.status_code, 200, response.text)
        steps = self.client.get(f'/api/v1/workflows/invoice/{id}', headers=self.headers()).json()
        self.assertTrue(steps[0]['completed'])
        self.assertEqual([c['comment'] for c in steps[0]['comments']],
                         ['Anteil der Bereitschaft geprüft.', 'Anteil der Jugend geprüft.'])
        self.assertIsNone(steps[0]['comments'][0]['completed_at'])
        self.assertIsNotNone(steps[0]['comments'][1]['completed_at'])
        self.assertEqual(steps[1]['comments'], [])

    def test_position_split_reserves_and_reports_each_share_once(self):
        id = self.make()
        with fixture.database.SessionLocal() as db:
            self.assertEqual(amounts(db.get(Invoice, id)), {1: Decimal('70'), 2: Decimal('30')})
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9830'))
            self.assertEqual(db.get(Budget, 2).remaining_amount, Decimal('9870'))
        for budget, amount in [(1, 70), (2, 30)]:
            response = self.client.get(f'/api/v1/budgets/{budget}/journal', headers=self.headers('treasurer'))
            self.assertEqual(response.status_code, 200, response.text)
            row = next(r for r in response.json()['items'] if r['source'] == 'invoice' and r['id'] == id)
            self.assertEqual(row['amount'], amount)
        self.assertEqual(self.client.get(f'/api/v1/invoices/{id}', headers=self.headers('outsider')).status_code, 200)
        listed = self.client.get('/api/v1/invoices/?budget_id=2', headers=self.headers('outsider'))
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertIn(id, [r['id'] for r in listed.json()['items']])

    def test_partial_approval_cannot_be_replayed_or_edited_and_all_are_required(self):
        id = self.make()
        first = self.execute(id)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertFalse(first.json()['completed'])
        with fixture.database.SessionLocal() as db:
            rows = {a.budget_id: a for a in db.get(Invoice, id).budget_allocations}
            self.assertEqual(rows[1].approved_by, 1)
            self.assertIsNone(rows[2].approved_by)
        self.assertEqual(self.execute(id).status_code, 403)
        self.assertEqual(self.execute(id, 'treasurer').status_code, 403)
        edit = self.client.put(f'/api/v1/invoices/{id}', headers={**self.headers('treasurer'), 'If-Match': '2'}, json={'amount': '100'})
        self.assertEqual(edit.status_code, 409, edit.text)
        second = self.execute(id, 'outsider')
        self.assertEqual(second.status_code, 200, second.text)
        self.assertTrue(second.json()['completed'])
        self.assertEqual(self.execute(id, 'treasurer').status_code, 200)

    def test_leader_approves_every_direct_and_indirect_budget_with_one_action(self):
        id = self.make()
        response = self.execute(id, 'admin', [])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()['completed'])
        with fixture.database.SessionLocal() as db:
            self.assertEqual({a.approved_by for a in db.get(Invoice, id).budget_allocations}, {3})

    def test_leadership_scope_does_not_cross_to_an_unrelated_budget(self):
        with fixture.database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=3).one().org_unit_id = 1
            db.commit()
        id = self.make()
        response = self.execute(id, 'admin', [])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()['completed'])
        with fixture.database.SessionLocal() as db:
            rows = {a.budget_id: a for a in db.get(Invoice, id).budget_allocations}
            self.assertEqual(rows[1].approved_by, 3)
            self.assertIsNone(rows[2].approved_by)

    def test_threshold_uses_full_amount_and_independent_leadership_covers_all_budgets(self):
        distribution = [dict(position='manual:total', description='Bestellung', amount='1200',
            shares=[dict(budget_id=1, amount='600'), dict(budget_id=2, amount='600')])]
        id = self.make('1200', budget_distribution=distribution)
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            self.assertEqual(invoice.process_branch, 'INCOMING_HIGH')
            invoice.creator_id = 3
            db.commit()
        self.assertEqual(self.execute(id).status_code, 200)
        self.assertEqual(self.execute(id, 'outsider').status_code, 200)
        with fixture.database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=1, org_unit_id=3, responsible=True))
            db.commit()
        # Even the first partial approver is excluded from all lead approvals.
        self.assertEqual(self.execute(id).status_code, 403)
        response = self.execute(id, 'admin', [])
        self.assertEqual(response.status_code, 200, response.text)
        with fixture.database.SessionLocal() as db:
            self.assertEqual({a.lead_approved_by for a in db.get(Invoice, id).budget_allocations}, {3})
        self.assertEqual(self.execute(id, 'treasurer').status_code, 200)

    def test_invalid_quantities_and_amounts_are_rejected_before_booking(self):
        from schema.budget_distribution import DistributionLine
        for changes in [dict(amount='61'), dict(quantity='101')]:
            with self.assertRaises(ValidationError):
                DistributionLine.model_validate(self.distribution()[0] | changes)
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):
            self.make('50')

    def test_signed_shares_cannot_reverse_a_line_or_invent_a_return(self):
        from fastapi import HTTPException
        from schema.budget_distribution import DistributionLine
        for amount, quantity, amounts, quantities in [
                ('10', '2', ('12', '-2'), ('1', '1')),
                ('-10', '-2', ('-12', '2'), ('-1', '-1')),
                ('-10', '-2', ('-15', '5'), ('-3', '1')),
                ('0', '2', ('0', '0'), ('1', '1')),
                ('10', '0', ('5', '5'), ('0', '0'))]:
            with self.subTest(amounts=amounts, quantities=quantities), self.assertRaises(ValidationError):
                DistributionLine(position='1', description='Ware', amount=amount, quantity=quantity,
                    shares=[dict(budget_id=i, amount=a, quantity=q) for i, (a, q) in enumerate(zip(amounts, quantities), 1)])
        with self.assertRaises(HTTPException) as error:
            self.make(budget_distribution=[dict(position='manual:1', description='Abzug', amount='-5',
                shares=[dict(budget_id=1, amount='-5')])])
        self.assertEqual(error.exception.status_code, 422)

    def test_padded_decimal_values_preserve_return_and_tax_group(self):
        from core.budget_distribution import source_lines
        rows = source_lines(dict(gesamtbetrag_brutto='101.3300', posten=[
            dict(positions_gesamtpreis_netto=net, umsatzsteuersatz=rate) for net, rate in
            [('100.00', '19'), ('57.98', '19.0'), ('-72.8300', '19.0000')]]))
        self.assertEqual([row['amount'] for row in rows.values()],
                         [Decimal('119'), Decimal('69'), Decimal('-86.67')])

    def test_quantity_rounding_never_creates_an_opposite_sign_final_share(self):
        from schema.budget_distribution import DistributionLine
        for sign in ('', '-'):
            def validate(parts):
                return DistributionLine(position='3', description='Pfand', amount=sign + '0.0200',
                    quantity=sign + '4.0000000', shares=[dict(budget_id=i, quantity=sign + '1.0000000',
                    amount=sign + value) for i, value in enumerate(parts, 1)])
            validate(['0.01', '0.01', '0', '0'])
            with self.assertRaises(ValidationError):
                validate(['0.01', '0.01', '0.01', '0'])
            with self.assertRaises(ValidationError):
                validate(['0.01', '0', '0.01', '0'])

    def test_negative_tax_base_and_last_return_use_symmetric_rounding(self):
        from core.budget_distribution import source_lines
        rows = source_lines(dict(gesamtbetrag_brutto='1.78', posten=[
            dict(positions_gesamtpreis_netto=net, umsatzsteuersatz='19') for net in ('-0.50', '3', '-1')]))
        self.assertEqual([row['amount'] for row in rows.values()],
                         [Decimal('-0.60'), Decimal('3.58'), Decimal('-1.20')])

    def test_replacing_and_releasing_allocations_preserves_each_budget_balance(self):
        id = self.make()
        lines = [dict(position='manual:all', description='Bestellung', amount='100', shares=[dict(budget_id=1, amount='35'), dict(budget_id=2, amount='65')])]
        response = self.client.put(f'/api/v1/invoices/{id}', headers=self.headers('treasurer'), json={'budget_distribution': lines})
        self.assertEqual(response.status_code, 200, response.text)
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9865'))
            self.assertEqual(db.get(Budget, 2).remaining_amount, Decimal('9835'))
        response = self.client.delete(f'/api/v1/invoices/{id}', headers={**self.headers('treasurer'), 'If-Match': '2'})
        self.assertEqual(response.status_code, 204, response.text)
        with fixture.database.SessionLocal() as db:
            for budget in [1, 2]:
                self.assertEqual(db.get(Budget, budget).remaining_amount, Decimal('9900'))

    def test_zero_share_header_budget_grants_no_access_and_actual_owner_can_approve(self):
        lines = [dict(position='manual:all', description='Ganze Position', amount='100', shares=[dict(budget_id=2, amount='100')])]
        id = self.make(budget_distribution=lines)
        response = self.client.get('/api/v1/invoices/', headers=self.headers())
        self.assertNotIn(id, [r['id'] for r in response.json()['items']])
        self.assertEqual(self.client.get(f'/api/v1/invoices/{id}', headers=self.headers()).status_code, 403)
        self.assertEqual(self.execute(id, 'outsider').status_code, 200)

    def test_summary_counts_split_receipts_once(self):
        from models.invoice import InvoiceStatus
        id = self.make(is_outgoing=True)
        with fixture.database.SessionLocal() as db:
            db.get(Invoice, id).status = InvoiceStatus.OUT_SENT_AWAITING_PAYMENT
            db.commit()
        response = self.client.get('/api/v1/dashboard/summary/comprehensive', headers=self.headers('treasurer'))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['outstanding_income_count'], 1)
        self.assertEqual(response.json()['total_outstanding_income_amount'], 100)

    def test_completed_workflow_without_all_budget_evidence_fails_closed(self):
        from core.browser_sessions import utcnow
        from models.workflows import Workflows
        id = self.make()
        with fixture.database.SessionLocal() as db:
            step = db.query(Workflows).filter_by(invoice_id=id, step_id='BUDGET_APPROVAL').one()
            step.completed, step.completed_by, step.completed_at = True, 1, utcnow()
            db.commit()
        self.assertEqual(self.execute(id, 'treasurer').status_code, 403)

    def test_waiver_above_limit_needs_all_affected_leadership_units(self):
        from datetime import datetime
        from core.budget_year import today
        from models.invoice import InvoiceStatus
        from models.mail_outbox import MailOutbox

        key = self.make(is_outgoing=True)
        with fixture.database.SessionLocal() as db:
            db.get(OrganizationalUnit, 2).voted = True
            invoice = db.get(Invoice, key)
            invoice.status = InvoiceStatus.OUT_SENT_AWAITING_PAYMENT
            for share in invoice.budget_allocations:
                share.approved_by, share.approved_at = 1, datetime(2026, 12, 16)
            for step in sorted(invoice.workflows, key=lambda row: row.step_position):
                step.completed, step.completed_by, step.completed_at = True, 1, datetime(2026, 12, 16)
                if step.step_id == 'SENT2CUSTOMER':
                    break
            db.add(MailOutbox(invoice_id=key, purpose='SENT2CUSTOMER', state='sent',
                sender='billing@example.org', recipients=['recipient@example.org'], message=b'Demo original'))
            version = invoice.version
            db.commit()
        path = f'/api/v1/invoice-corrections/invoice/{key}'
        result = self.client.post(path + '/settle', headers=self.headers('treasurer'), json=dict(
            expected_invoice_version=version, kind='payment', amount='40', booking_date=today().isoformat(),
            close_with='request_waiver', evidence='Synthetischer Testfall'))
        self.assertEqual(result.status_code, 200, result.text)
        for actor, remaining in [('admin', 60), ('outsider', 0)]:
            result = self.client.post(path + '/waiver', headers=self.headers(actor), json=dict(
                expected_invoice_version=result.json()['version'], decision='approve'))
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(Decimal(result.json()['balance']['outstanding']), remaining)
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).outgoing_amount, Decimal('28'))
            self.assertEqual(db.get(Budget, 2).outgoing_amount, Decimal('12'))

    def test_outgoing_income_and_secondary_owner_work_queue_use_allocations(self):
        id = self.make(is_outgoing=True)
        with fixture.database.SessionLocal() as db:
            from models.invoice import InvoiceStatus
            from core.budget_income import budget_income_totals
            self.assertEqual(db.get(Budget, 1).outgoing_amount, Decimal('70'))
            self.assertEqual(db.get(Budget, 2).outgoing_amount, Decimal('30'))
            db.get(Invoice, id).status = InvoiceStatus.OUT_PROCESS_CLOSED
            db.flush()
            totals = budget_income_totals(db, [1, 2])
            self.assertEqual(totals[1].paid, Decimal('70'))
            self.assertEqual(totals[2].paid, Decimal('30'))
        incoming = self.make()
        response = self.client.get('/api/v1/workspace', headers=self.headers('outsider'))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn(incoming, [r['id'] for r in response.json()['tasks']['items']])


class LegacyMultiBudgetThresholdTests(unittest.TestCase):
    PROCESS_POLICY = 1
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = BudgetDistributionTests.setUp
    headers = BudgetDistributionTests.headers
    distribution = BudgetDistributionTests.distribution
    make = BudgetDistributionTests.make

    def test_legacy_signed_plan_is_preserved_and_strengthened_for_new_multi_budget_invoices(self):
        from models.workflows import Workflows
        from processes.store import invoice_version
        id = self.make('1200', is_outgoing=True)
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            self.assertEqual(invoice.process_branch, 'OUTGOING_INVOICE')
            ids = [s.step_id for s in db.query(Workflows).filter_by(invoice_id=id).order_by(Workflows.step_position)]
            self.assertEqual(ids[:2], ['BUDGET_ALLOCATION_APPROVAL', 'LEAD_APPROVAL'])
            self.assertIn('SENT2CUSTOMER', ids)
            invoice_version(db, invoice)
