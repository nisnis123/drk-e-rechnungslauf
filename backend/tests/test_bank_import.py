"""Statement parsing, authorization, duplicate prevention and accounting invariants."""
from datetime import date
from decimal import Decimal
import unittest
from unittest.mock import patch

import database
import test_outgoing_cancellation as fixtures
import test_payment_discount
from api.bank_import import Profile
from app.bank_examples import sample_csv, sample_xml, ACCOUNT, OTHER
from core.bank_match import near
from core.bank_statement import money, parse_statement
from core.invoice_balance import balance
from models.bank_import import ImportedMovement
from models.budget_booking import BudgetBooking
from models.notifications import NotificationEvent
from models.workflows import Workflows
from models.invoice import Invoice
from models.invoice_correction import InvoiceSettlement


DAY = date(2026, 11, 3)
BASE = '/api/v1/bank-import'


def statement(*rows):
    return ('Auftragskonto;Buchungstag;Betrag;Währung;Name;Verwendungszweck;Status\n' +
            ''.join(f'{ACCOUNT};03.11.26;{amount};EUR;{name};{text};gebucht\n' for amount, name, text in rows)).encode()


class StatementTests(unittest.TestCase):
    def test_padding_is_exact_but_unmarked_grouping_in_csv_remains_ambiguous(self):
        for raw in ('1020.3000', '1.020,3000', '1020,30'):
            self.assertEqual(money(raw), Decimal('1020.30'))
        self.assertEqual(money('1.000', xml=True), Decimal('1.00'))
        for raw in ('1,000', '-1.000', '0.001', '1020,3001', '1.020,3001'):
            with self.assertRaises(ValueError):
                money(raw)
        with self.assertRaises(ValueError):
            money('1020.3001', xml=True)

    def test_cp1252_diacritics_signs_pending_and_reversal(self):
        rows, meta = parse_statement(sample_csv(DAY).encode('cp1252'), Profile())
        self.assertEqual(len(meta['headers']), 17)
        self.assertEqual(len(rows), 17)
        self.assertEqual(rows[1].amount, Decimal('249.90'))
        self.assertEqual(rows[6].amount, Decimal('-70.52'))
        self.assertEqual(rows[7].party, 'Förderkreis Süd')
        self.assertTrue(rows[-2].blocked(DAY))
        self.assertTrue(rows[-1].blocked(DAY))
        self.assertTrue(near('bi2026352', 'bi2026325'))
        self.assertTrue(near('bi2026352', 'bi202652'))
        self.assertFalse(near('bi2026352', 'bi2026553'))

    def test_custom_columns_debit_credit_and_csv_escaping(self):
        data = 'Tag;Plus;Minus;Text\n03.11.2026;;1.987,32;"A;B"\n'.encode()
        self.assertFalse(parse_statement(data, Profile())[0])
        rows, _ = parse_statement(data, Profile(columns=dict(day=0, credit=1, debit=2, purpose=3),
                                                account=ACCOUNT, booked=True, eur=True))
        self.assertEqual((rows[0].purpose, rows[0].amount), ('A;B', Decimal('-1987.32')))
        with self.assertRaises(ValueError):
            parse_statement(statement(('1.000', 'A', 'B')), Profile())

    def test_camt_and_invalid_documents(self):
        xml = sample_xml(DAY)
        rows, meta = parse_statement(xml.encode(), Profile())
        self.assertEqual(meta['format'], 'camt.053.001.08')
        self.assertEqual((rows[1].other, rows[1].amount, rows[1].party), (OTHER, -5, 'Vereinsbank'))
        self.assertEqual(rows[2].signature, parse_statement(sample_csv(DAY).encode(), Profile())[0][0].signature)
        for value in (xml.replace('camt.053', 'pain.001'), '<!DOCTYPE foo>'+xml, xml.replace('CRDT', 'xxxx')):
            with self.assertRaises(ValueError):
                parse_statement(value.encode(), Profile())
        pending = xml.replace('<BookgDt><Dt>2026-11-03</Dt></BookgDt>', '', 1).replace('BOOK', 'PDNG', 1)
        rows, _ = parse_statement(pending.encode(), Profile())
        self.assertIsNone(rows[0].day)
        self.assertEqual(rows[0].blocked(DAY), 'Nur vorgemerkt')
        self.assertFalse(rows[1].blocked(DAY))

    def test_camt_batch_conserves_money(self):
        part = '<TxDtls><Amt Ccy="EUR">36.00</Amt></TxDtls>'
        xml = sample_xml(DAY).replace('<TxDtls>', part+'<TxDtls><Amt Ccy="EUR">36.00</Amt>', 1)
        rows, _ = parse_statement(xml.encode(), Profile())
        self.assertEqual([x.amount for x in rows], [36,36,-5,119])
        self.assertNotEqual(rows[0].stable, rows[1].stable)
        with self.assertRaises(ValueError):
            parse_statement(xml.replace('36.00', '35.00', 1).encode(), Profile())

    def test_incomplete_or_contradictory_camt_entries_are_rejected(self):
        xml = sample_xml(DAY)
        for value in ('<Amt Ccy="EUR">71.00</Amt>', '<CdtDbtInd>DBIT</CdtDbtInd>',
                      '<Amt Ccy="USD">72.00</Amt>'):
            with self.assertRaises(ValueError):
                parse_statement(xml.replace('<TxDtls>', '<TxDtls>' + value, 1).encode(), Profile())
        for count in ['2', 'unbekannt']:
            with self.assertRaises(ValueError):
                parse_statement(xml.replace('<TxDtls>', f'<Btch><NbOfTxs>{count}</NbOfTxs></Btch><TxDtls>', 1).encode(), Profile())
        for old in ['02', '04', '11']:
            rows, _ = parse_statement(xml.replace('001.08', '001.'+old).replace(
                '<Sts><Cd>BOOK</Cd></Sts>', '<Sts>BOOK</Sts>').encode(), Profile())
            self.assertEqual(rows[1].status, 'booked')

    def test_csv_profile_preserves_status_and_return_flags(self):
        data = statement(('20', 'Bank', 'Test'))
        with self.assertRaises(ValueError):
            parse_statement(data, Profile(booked=True, columns=dict(account=0, day=1, amount=2, currency=3, purpose=5)))
        data = data.replace(b'Status', b'Status;Kosten').replace(b'gebucht', b'gebucht;2,00')
        rows, _ = parse_statement(data, Profile(columns=dict(account=0, day=1, amount=2, currency=3,
                                                            purpose=5, status=6, return_amount=7)))
        self.assertTrue(rows[0].returned)


class ImportRequests:
    def preview(self, content, user='treasurer', status=200):
        res = self.client.post(BASE+'/preview', headers=self.headers(user), files={'file': ('test.csv', content)})
        self.assertEqual(res.status_code, status, res.text[:250])
        return res.json()

    def confirm(self, rows, user='treasurer', status=200, **extra):
        res = self.client.post(BASE+'/confirm', headers=self.headers(user), json=dict(confirmed=True, rows=rows, **extra))
        self.assertEqual(res.status_code, status, res.text[:250])
        return res.json()

    def choice(self, row, *parts, **extra):
        return dict(token=row['token'], reviewed=True, parts=list(parts), **extra)

    def manual(self, row, **extra):
        return self.choice(row, manual=dict(budget_id=1, description='Spende', reference='Auszug 42',
            counterparty='Muster', payment_method='transfer', **extra))


class BankTests(ImportRequests, unittest.TestCase):
    PROCESS_POLICY = 3
    setup = fixtures.OutgoingCancellationTests
    setUpClass = classmethod(setup.setUpClass.__func__)
    tearDownClass = classmethod(setup.tearDownClass.__func__)
    headers = setup.headers
    setUp = setup.setUp
    make_invoice = setup.make_invoice
    outgoing = setup.outgoing

    def require_allocation(self, required=True):
        import time
        from models.identity import UserIdentity
        from processes import store
        with database.SessionLocal() as db:
            signer = db.get(UserIdentity, 'test-process-signer')
            draft = store.create_draft(db, signer.user_id)
            store.save_draft(db, draft, dict(draft.document, bank_require_allocation=required), signer.user_id)
            store.activate(db, draft, signer, int(time.time()))
            db.commit()

    def test_signed_import_rule_rechecks_restored_previews_before_booking_any_group(self):
        file = statement(('13', 'Firma', 'Beitrag'), ('14', 'Muster', 'Spende'))
        preview = self.preview(file)
        self.assertFalse(preview['require_allocation'])
        first, second = preview['rows']
        self.require_allocation()
        policy = self.client.get(BASE+'/policy', headers=self.headers('treasurer'))
        self.assertTrue(policy.json()['require_allocation'])
        self.assertEqual(self.client.get(BASE+'/policy', headers=self.headers('member')).status_code, 403)
        fresh = self.preview(file)
        self.assertTrue(fresh['require_allocation'])
        self.confirm([self.manual(first)], status=409)
        self.confirm([self.manual(first), self.manual(fresh['rows'][1])], status=409)
        self.confirm([self.manual(first), self.choice(second)], status=422)
        self.confirm([self.manual(first)], duplicates=[second['token']], status=422)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(ImportedMovement).count(), 0)
        self.require_allocation(False)
        self.assertIn('targets', self.confirm([self.manual(first)])[0])

    def test_required_allocation_ignores_imported_pending_and_other_accounts(self):
        file = statement(('12', 'Bank', 'Spende'), ('14', 'Bank', 'Hilfe'),
                         ('16', 'Bank', 'Test'), ('17', 'Bank', 'Anderes Konto')).decode()
        file = file.replace('Test;gebucht', 'Test;vorgemerkt')
        file = OTHER.join(file.rsplit(ACCOUNT, 1)).encode()
        self.assertIn('targets', self.confirm([self.manual(self.preview(file)['rows'][0])])[0])
        self.require_allocation()
        old, next_row, pending, other = self.preview(file)['rows']
        self.assertTrue(old['blocked'] and pending['blocked'])
        self.assertNotEqual(next_row['account_key'], other['account_key'])
        self.assertIn('targets', self.confirm([self.manual(next_row)])[0])

    def test_only_explicit_duplicates_count_as_resolved_and_are_never_booked_twice(self):
        self.require_allocation()
        first, second = self.preview(statement(('12', 'Anna', 'Beitrag'), ('12', 'Anna', 'Beitrag')))['rows']
        self.assertTrue(first['possible'] and second['possible'])
        chosen = dict(self.manual(first), distinct=True)
        self.confirm([chosen], status=409)
        self.confirm([chosen], duplicates=[first['token']], status=422)
        self.confirm([chosen], duplicates=[second['token'][:-12]], status=409)
        self.confirm([self.manual(first)], duplicates=[second['token']], status=422)
        results = self.confirm([chosen], duplicates=[second['token']])
        self.assertIn('targets', results[0])
        self.assertEqual(self.confirm([chosen], duplicates=[second['token']]), results)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(ImportedMovement).count(), 1)
            self.assertEqual(db.query(BudgetBooking).count(), 1)

    def test_budget_retry_cross_format_and_authorization(self):
        file = sample_csv(DAY).encode()
        self.preview(file, 'admin', 403)
        data = self.preview(file)
        row = data['rows'][0]
        self.assertNotIn('token', data['rows'][-1])
        choices = [self.manual(row)]
        self.confirm(choices, 'member', 403)
        self.confirm([dict(choices[0], token='wrong')], status=409)
        self.confirm(choices*2, status=422)
        one = self.confirm(choices)
        self.assertIn('targets', one[0])
        self.assertEqual(one, self.confirm(choices))
        self.assertTrue(self.preview(file)['rows'][0]['blocked'])
        xml = self.preview(sample_xml(DAY).encode())
        self.assertTrue(xml['rows'][2]['possible'])
        self.assertIn('error', self.confirm([self.manual(xml['rows'][2])])[0])
        with database.SessionLocal() as db:
            self.assertEqual(db.query(ImportedMovement).count(), 1)
            self.assertEqual(db.query(BudgetBooking).one().amount, 119)

    def test_chargeback_suggests_original_and_keeps_fees_separate(self):
        bill = self.outgoing()
        csv = statement(('-124', 'Example recipient', 'Rücklastschrift SYNTHETIC-3')).decode().replace(
            'Status','Status;Lastschrift Ursprungsbetrag;Auslagenersatz Ruecklastschrift').replace(
            'gebucht','gebucht;119,00;5,00')
        row = self.preview(csv.encode())['rows'][0]
        self.assertNotIn('token',row)
        self.assertEqual(row['targets']['invoices'][0]['id'],bill)
        self.assertEqual((row['original_amount'],row['return_fee']),('119.00','5.00'))

    def test_expense_requires_authorization(self):
        row = self.preview(statement(('-12', 'Bank', 'Gebühr')))['rows'][0]
        self.assertIn('error', self.confirm([self.manual(row)])[0])
        self.assertIn('targets', self.confirm([self.manual(row, authorization_reference='Vertrag')])[0])

    def test_batch_and_its_details_cannot_both_be_booked(self):
        xml = sample_xml(DAY)
        parts = ('<TxDtls><Amt Ccy="EUR">22.00</Amt></TxDtls>'
                 '<TxDtls><Amt Ccy="EUR">50.00</Amt>')
        def detailed(value):
            return self.preview(value.replace('<TxDtls>', parts, 1).encode())['rows'][:2]
        parent = self.preview(xml.encode())['rows'][0]
        children = detailed(xml)
        self.confirm([self.manual(parent), self.manual(children[0])], status=422)
        self.assertIn('targets', self.confirm([self.manual(parent)])[0])
        self.assertTrue(all(r['blocked'] for r in detailed(xml)))
        other = xml.replace('BANK-DEMO-', 'OTHER-')
        first, second = detailed(other)
        self.assertIn('targets', self.confirm([self.manual(first)])[0])
        self.assertTrue(self.preview(other.encode())['rows'][0]['blocked'])
        self.assertIn('targets', self.confirm([self.manual(second)])[0])

    def test_wrong_direction_stale_version_and_distinct_duplicate(self):
        bill = self.outgoing()
        wrong, payment, first, second = self.preview(statement(
            ('-119', 'Example recipient', 'SYNTHETIC-3'), ('119', 'Example recipient', 'SYNTHETIC-3'),
            ('25', 'Party', 'Spende'), ('25', 'Party', 'Spende')))['rows']
        self.assertNotIn('token', wrong)
        self.assertTrue(wrong['reversal'])
        self.assertEqual(wrong['targets']['invoices'][0]['id'], bill)
        self.assertIn('error', self.confirm([self.choice(payment, dict(id=bill, version=9, amount='119'))])[0])
        self.assertTrue(first['possible'] and second['possible'])
        self.assertIn('error', self.confirm([self.manual(first)])[0])
        results = self.confirm([dict(self.manual(r), distinct=True) for r in [first, second]])
        self.assertTrue(all('targets' in r for r in results))
        with database.SessionLocal() as db:
            self.assertEqual(db.query(BudgetBooking).count(), 2)
            self.assertEqual(db.query(InvoiceSettlement).count(), 0)

    def test_approval_and_exact_amount_are_mandatory(self):
        id_ = self.outgoing(sent=False)
        row = self.preview(statement(('119', 'Example recipient', 'SYNTHETIC-3')))['rows'][0]
        self.assertFalse(row['auto'])
        self.assertIn('error', self.confirm([self.manual(row)])[0])
        self.assertIn('error', self.confirm([self.choice(row, dict(id=id_, version=1, amount='119'))])[0])

    def test_auto_matching_partial_overpayment_and_grouped_invoices(self):
        a,b,c = self.outgoing(), self.outgoing(), self.outgoing()
        example = statement(('119', 'Example recipient', 'Re. SYNTHETIC-3 / SYNTHETIC-3 Danke'),
                            ('70', 'Example recipient', 'SYNTHETIC-4 Rate 1'),
                            ('49', 'Example recipient', 'SYNTHETIC-4 Rate 2'),
                            ('120', 'Example recipient', 'SYNTHETIC-5'))
        rows = self.preview(example)['rows']
        self.assertTrue(rows[0]['auto'], rows[0]['reason'])
        self.assertEqual(rows[0]['suggested'], [a])
        self.assertFalse(rows[-1]['auto'])
        self.assertEqual([r['plan'][0]['mode'] for r in rows[:3]], ['payment','partial','payment'])
        choices = [self.choice(row, dict(id=i, version=1, amount=row['amount'], mode=mode))
            for row,i,mode in zip(rows,[a,b,b,c],['payment','partial','payment','overpayment'])]
        choices[0]['reviewed'] = False
        results = self.confirm(choices)
        self.assertTrue(all('targets' in r for r in results), results)
        with database.SessionLocal() as db:
            self.assertEqual(balance(db, db.get(Invoice,c)).refundable, 1)
            self.assertEqual(db.query(InvoiceSettlement).count(), 4)
            self.assertTrue(db.get(Invoice,b).is_archived)

    def test_exact_batch_and_partial_without_party_but_not_conflicting_name(self):
        self.outgoing()
        self.outgoing()
        row = self.preview(statement(('238', '', 'SYNTHETIC-3 / SYNTHETIC-4')))['rows'][0]
        self.assertTrue(row['auto'], row['reason'])
        self.assertEqual(len(row['plan']), 2)
        row = self.preview(statement(('55', '', 'SYNTHETIC-3')))['rows'][0]
        self.assertEqual(row['plan'][0]['mode'], 'partial')
        row = self.preview(statement(('55', 'Wrong company', 'SYNTHETIC-3')))['rows'][0]
        self.assertFalse(row['auto'])

    def test_atomic_split_and_independent_success(self):
        a,b = self.outgoing(),self.outgoing()
        first,other = self.preview(statement(('238', 'Example recipient', 'SYNTHETIC-3 / SYNTHETIC-4'),
                                           ('9', 'Muster', 'Spende')))['rows']
        self.assertEqual(set(first['suggested']), {a,b})
        self.assertTrue(first['auto'])
        self.assertEqual([x['amount'] for x in first['plan']], ['119.00','119.00'])
        parts = [dict(id=a, version=1, amount='119'), dict(id=b, version=1, amount='119', mode='partial')]
        results = self.confirm([self.choice(first,*parts), self.manual(other)])
        self.assertIn('error', results[0])
        self.assertIn('targets', results[1])
        with database.SessionLocal() as db:
            self.assertEqual(db.query(InvoiceSettlement).count(), 0)
            self.assertFalse(db.get(Invoice,a).is_archived)
        parts[1]['mode'] = 'payment'
        self.assertIn('targets', self.confirm([self.choice(first,*parts)])[0])


class BankDiscountTests(ImportRequests, test_payment_discount.PaymentSetup):
    def transfer(self, amount, kind='Überweisung'):
        file = statement((amount, 'Supplier', 'Rechnung SYNTHETIC')).decode().replace(
            'Status', 'Status;Buchungstext').replace('gebucht', 'gebucht;' + kind)
        return self.preview(file.encode())['rows'][0]

    def test_importer_approves_early_debit_and_system_closes_once(self):
        headers = self.headers('member', ['treasurer'])
        with patch.object(self, 'headers', return_value=headers):
            row = self.transfer('-69', 'SEPA-Lastschrift')
            self.assertIn('targets', self.confirm([dict(token=row['token'], parts=row['plan'])])[0])
        url = '/api/v1/invoice-corrections/invoice/' + self.id
        detail = self.client.get(url, headers=self.headers()).json()
        event, = detail['timeline']
        self.assertEqual(event['early_bank_method'], 'direct_debit')
        self.assertEqual(Decimal(event['amount']), 69)
        self.assertNotIn('evidence', event)
        self.assertFalse(detail['bank_review']['can_verify'])
        approved = self.execute(self.command(), 'member')
        self.assertEqual(approved.status_code, 200, approved.text)
        detail = self.client.get(url, headers=self.headers()).json()
        self.assertEqual(detail['timeline'], [event])
        self.assertIsNone(detail['bank_review'])
        steps = self.client.get(self.base, headers=self.headers()).json()
        self.assertTrue(all(s['completed'] for s in steps))
        self.assertTrue(steps[-1]['statement_closure'])
        self.assertIn('System · Kontoauszug', steps[-1]['completed_by_name'])
        with database.SessionLocal() as db:
            bill = db.get(Invoice, self.id)
            self.assertTrue(bill.is_archived)
            self.assertEqual(bill.payment_date, DAY)
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=self.id,kind='payment').count(),1)
            self.assertEqual(db.query(NotificationEvent).filter_by(kind='bank_warning').count(),0)
        tasks = self.client.get('/api/v1/workspace', headers=self.headers('treasurer')).json()['tasks']
        self.assertFalse(any(item['id'] == self.id for item in tasks['items']))

    def test_early_transfer_retains_task_warns_board_and_closes_after_approval(self):
        row = self.transfer('-69')
        self.assertTrue(row['auto'], row['reason'])
        result = self.confirm([dict(token=row['token'], parts=row['plan'])])[0]
        self.assertIn('targets', result)
        with database.SessionLocal() as db:
            bill = db.get(Invoice, self.id)
            self.assertFalse(bill.is_archived)
            self.assertEqual(balance(db, bill).outstanding, 0)
            self.assertTrue(bill.bank_review)
            self.assertEqual(db.query(NotificationEvent).filter_by(kind='bank_warning').one().recipient, 'member@example.org')
        self.assertEqual(self.command()['expected_step_id'], 'BUDGET_APPROVAL')
        approved = self.execute(self.command(), 'member')
        self.assertEqual(approved.status_code, 200, approved.text)
        with database.SessionLocal() as db:
            bill = db.get(Invoice, self.id)
            self.assertTrue(bill.is_archived)
            self.assertIsNone(bill.bank_review)
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=self.id,kind='payment').count(),1)
            self.assertFalse(db.query(Workflows).filter_by(invoice_id=self.id,completed=False).count())

    def test_sole_treasurer_early_payment_waits_for_independent_lead_then_auto_closes(self):
        from models.organizational_unit import OrganizationalUnit
        from models.user_org_unit import UserOrgUnit
        with database.SessionLocal() as db:
            db.add(OrganizationalUnit(id=3, name='Leitung', voted=True))
            db.flush()
            db.get(OrganizationalUnit, 1).parent_id = 3
            db.add_all([UserOrgUnit(user_id=2, org_unit_id=1, responsible=True),
                        UserOrgUnit(user_id=3, org_unit_id=3, responsible=True)])
            db.commit()
        row = self.transfer('-67.62', 'SEPA-Lastschrift')
        self.assertIn('targets', self.confirm([dict(token=row['token'], parts=row['plan'])])[0])
        approved = self.execute(self.command(), 'treasurer')
        self.assertEqual(approved.status_code, 200, approved.text)
        command = self.command()
        self.assertEqual(command['expected_step_id'], 'LEAD_APPROVAL')
        url = '/api/v1/invoice-corrections/invoice/' + self.id
        detail = self.client.get(url, headers=self.headers('treasurer')).json()
        self.assertFalse(detail['bank_review']['can_verify'])
        self.assertEqual(detail['timeline'][0]['early_bank_method'], 'direct_debit')
        self.assertEqual(Decimal(detail['balance']['outstanding']), 0)
        self.assertEqual(self.execute(command, 'treasurer').status_code, 403)
        approved = self.execute(command, 'admin')
        self.assertEqual(approved.status_code, 200, approved.text)
        steps = self.client.get(self.base, headers=self.headers()).json()
        self.assertEqual([s['step_id'] for s in steps], ['BUDGET_APPROVAL','LEAD_APPROVAL','MARK_AS_PAID'])
        self.assertTrue(all(s['completed'] for s in steps))
        self.assertTrue(steps[-1]['statement_closure'])
        with database.SessionLocal() as db:
            bill = db.get(Invoice, self.id)
            self.assertTrue(bill.is_archived)
            self.assertIsNone(bill.bank_review)
            self.assertEqual(balance(db,bill).discount, Decimal('1.38'))
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=self.id, kind='payment').count(),1)

    def test_existing_review_reconciles_exactly_once_and_only_after_approval(self):
        from core.bank_review import reconcile
        headers = self.headers('member', ['treasurer'])
        with patch.object(self, 'headers', return_value=headers):
            row = self.transfer('-69')
            self.assertIn('targets', self.confirm([dict(token=row['token'], parts=row['plan'])])[0])
        with database.SessionLocal() as db:
            self.assertEqual(reconcile(db), 0)
        with patch('core.bank_review.finish', return_value=False):
            self.assertEqual(self.execute(self.command(), 'member').status_code, 200)
        with database.SessionLocal() as db:
            self.assertEqual(reconcile(db), 1)
            self.assertEqual(reconcile(db), 0)
            self.assertTrue(db.get(Invoice, self.id).is_archived)
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=self.id,kind='payment').count(),1)

    def test_transfer_before_later_approval_warns_without_reopening_task(self):
        from datetime import datetime, timezone
        self.ready()
        with database.SessionLocal() as db:
            db.query(Workflows).filter_by(invoice_id=self.id,step_id='BUDGET_APPROVAL').one().completed_at = datetime(2026,11,4,tzinfo=timezone.utc)
            db.commit()
        row = self.transfer('-69')
        self.assertIn('targets',self.confirm([dict(token=row['token'],parts=row['plan'])])[0])
        with database.SessionLocal() as db:
            self.assertIn('04.11.2026',db.query(NotificationEvent).filter_by(kind='bank_warning').one().detail)
            self.assertTrue(db.get(Invoice,self.id).is_archived)
        steps = self.client.get(self.base,headers=self.headers()).json()
        self.assertIn('System · Kontoauszug',next(s for s in steps if s['step_id']=='MARK_AS_PAID')['completed_by_name'])

    def test_early_debit_partial_never_warns_board_or_repeats_payment(self):
        row = self.transfer('-19', 'SEPA-Lastschrift')
        self.assertEqual(row['plan'][0]['mode'], 'partial')
        self.assertIn('targets', self.confirm([dict(token=row['token'],parts=row['plan'])])[0])
        with database.SessionLocal() as db:
            self.assertEqual(db.query(NotificationEvent).filter_by(kind='bank_warning').count(),0)
        approved = self.execute(self.command(), 'member')
        self.assertEqual(approved.status_code, 200, approved.text)
        with database.SessionLocal() as db:
            bill = db.get(Invoice, self.id)
            self.assertFalse(bill.is_archived)
            self.assertIsNone(bill.bank_review)
            self.assertEqual(balance(db,bill).outstanding,50)

    def test_automatic_discount_requires_matching_server_plan(self):
        self.ready()
        row = self.transfer('-67.62')
        self.assertTrue(row['auto'],row['reason'])
        self.assertEqual(row['plan'][0]['mode'],'discount')
        wrong = dict(row['plan'][0],mode='partial',discount_index=None)
        self.assertIn('error',self.confirm([dict(token=row['token'],parts=[wrong])])[0])
        self.assertIn('targets',self.confirm([dict(token=row['token'],parts=row['plan'])])[0])

    def test_import_needs_second_treasurer_without_signed_exception(self):
        self.ready()
        with patch.object(self, 'headers', side_effect=lambda user=None: test_payment_discount.PaymentSetup.headers(self, 'member', ['treasurer'])):
            row = self.transfer('-69')
            self.assertFalse(row['auto'])
            choice = self.choice(row,dict(id=self.id,version=self.command()['expected_invoice_version'],amount='69'))
            self.assertIn('error',self.confirm([choice])[0])
        row = self.transfer('-69')
        self.assertTrue(row['auto'])
        self.assertIn('targets',self.confirm([dict(token=row['token'],parts=row['plan'])])[0])

    def test_incoming_discount(self):
        self.ready()
        row = self.preview(statement(('-67.62','Muster','SYNTHETIC')))['rows'][0]
        choice = self.choice(row, dict(id=self.id, version=self.command()['expected_invoice_version'],
            amount='67.62', mode='discount', discount_index=0))
        result = self.confirm([choice])[0]
        self.assertIn('targets',result)
        with database.SessionLocal() as db:
            self.assertEqual(balance(db,db.get(Invoice,self.id)).discount,Decimal('1.38'))


class BankProcessTests(ImportRequests, test_payment_discount.PaymentSetup):
    transfer = BankDiscountTests.transfer

    def setUp(self):
        from processes.standard import standard_document
        document = dict(standard_document(), bank_statement_closure=True)
        with patch('processes.standard.standard_document', return_value=document):
            super().setUp()

    def test_signed_exception_only_applies_to_imported_evidence(self):
        command = self.ready()
        headers = self.headers('member', ['treasurer'])
        res = self.client.post(self.base + '/execute', headers=headers, json=command)
        self.assertIn(res.status_code, (403,409))
        with patch.object(self, 'headers', return_value=headers):
            row = self.transfer('-69')
            self.assertTrue(row['auto'], row['reason'])
            self.assertIn('targets', self.confirm([dict(token=row['token'],parts=row['plan'])])[0])
        with database.SessionLocal() as db:
            bill = db.get(Invoice,self.id)
            self.assertTrue(bill.is_archived)
            self.assertEqual(balance(db,bill).discount,0)
            from processes.store import invoice_version
            invoice_version(db,bill)
            from models.audit import AuditEvent
            closure = db.query(AuditEvent).filter_by(entity_id=str(self.id), action='invoice.balance_settled').one()
            self.assertIsNone(closure.actor_id)
            self.assertEqual(closure.data['action_comment'], 'Kontoauszug')
            self.assertIsNotNone(db.query(AuditEvent).filter_by(entity_id=str(self.id), action='bank_import.settled').one().actor_id)


class IndependentBankReviewTests(ImportRequests, test_payment_discount.PaymentSetup):
    transfer = BankDiscountTests.transfer

    def setUp(self):
        from processes.standard import standard_document
        document = dict(standard_document(), bank_statement_closure=False)
        with patch('processes.standard.standard_document', return_value=document):
            super().setUp()

    def test_explicit_opt_out_keeps_independent_review_for_same_importer(self):
        headers = self.headers('member', ['treasurer'])
        with patch.object(self, 'headers', return_value=headers):
            row = self.transfer('-69', 'SEPA-Lastschrift')
            self.assertIn('targets', self.confirm([dict(token=row['token'], parts=row['plan'])])[0])
        self.assertEqual(self.execute(self.command(), 'member').status_code, 200)
        url = '/api/v1/invoice-corrections/invoice/' + self.id
        review = self.client.get(url, headers=headers).json()['bank_review']
        self.assertTrue(review['independent'])
        self.assertFalse(review['can_verify'])
        cmd = dict(expected_invoice_version=self.command()['expected_invoice_version'])
        self.assertEqual(self.client.post(url+'/bank-review', headers=headers, json=cmd).status_code, 409)
        result = self.client.post(url+'/bank-review', headers=self.headers('treasurer'), json=cmd)
        self.assertEqual(result.status_code, 200, result.text)
        with database.SessionLocal() as db:
            self.assertTrue(db.get(Invoice,self.id).is_archived)
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=self.id, kind='payment').count(),1)


def return_choice(row, **options):
    parts = [{k: p[k] for k in ('id', 'version', 'payment_id', 'amount')} for p in row['return_options']]
    return dict(token=row['return_token'], reviewed=True, return_order=dict(reopen=True, parts=parts, **options))


class ReturnTests(ImportRequests, unittest.TestCase):
    PROCESS_POLICY = 3
    setup = fixtures.OutgoingCancellationTests
    setUpClass = classmethod(setup.setUpClass.__func__)
    tearDownClass = classmethod(setup.tearDownClass.__func__)
    headers = setup.headers
    setUp = setup.setUp
    make_invoice = setup.make_invoice
    outgoing = setup.outgoing

    def reopen_outgoing(self, fee='2.50'):
        key = self.outgoing()
        pay = self.preview(statement(('119','Example recipient','SYNTHETIC-3')))['rows'][0]
        self.assertIn('targets', self.confirm([dict(token=pay['token'], parts=pay['plan'])])[0])
        base = '/api/v1/invoice-corrections/invoice/' + key
        detail = self.client.get(base, headers=self.headers('treasurer')).json()
        order = return_choice(dict(return_token='', return_options=detail['return_payments']), fee=fee)['return_order']
        order.update(day='2026-11-04', method='direct_debit', evidence='Rückbuchung Auszug 42')
        self.assertFalse(self.client.get(base, headers=self.headers()).json()['return_payments'])
        self.assertEqual(self.client.post(BASE+'/return/'+key, headers=self.headers(), json=order).status_code, 403)
        response = self.client.post(BASE+'/return/'+key, headers=self.headers('treasurer'), json=order)
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            return key, base, db.get(Invoice, key).version

    def test_return_owner_reminder_is_atomic_and_uses_verified_original(self):
        from email import policy
        from email.parser import BytesParser
        from models.mail_outbox import MailOutbox
        from core.budget_income import budget_income_totals
        key, base, version = self.reopen_outgoing()
        detail = self.client.get(base, headers=self.headers()).json()
        self.assertIn('clarify', detail['return_review']['allowed'])
        self.assertEqual(detail['return_review']['fee'], '2.50')
        tasks = self.client.get('/api/v1/workspace', headers=self.headers()).json()['tasks']['items']
        self.assertEqual(sum(t['id'] == key for t in tasks), 1)
        url = base + '/return-decision'
        cmd = dict(version=version, action='preview')
        self.assertEqual(self.client.post(url, headers=self.headers(), json=cmd).status_code, 422)
        cmd.update(pass_fee=True)
        self.assertEqual(self.client.post(url, headers=self.headers('outsider',['secretary']), json=cmd).status_code, 403)
        preview = self.client.post(url, headers=self.headers(), json=cmd)
        self.assertEqual(preview.status_code, 200, preview.text)
        draft = preview.json()
        self.assertIn('121,50 EUR', draft['body'])
        self.assertIn('2,50 EUR', draft['body'])
        cmd.update(action='remind', mail=dict(subject=draft['subject'], body=draft['body'], include_additional_file=True))
        self.assertEqual(self.client.post(url, headers=self.headers(), json=cmd).status_code, 422)
        cmd.update(confirmed=True)
        result = self.client.post(url, headers=self.headers(), json=cmd)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.client.post(url, headers=self.headers(), json=cmd).status_code, 409)
        with database.SessionLocal() as db:
            original = db.get(Invoice, key)
            self.assertFalse(original.return_review['pending'])
            self.assertEqual(balance(db, original).outstanding, Decimal('121.50'))
            self.assertEqual(budget_income_totals(db,[1])[1].outstanding,Decimal('121.50'))
            self.assertFalse(any(s.completed for s in original.workflows if s.step_id.startswith('REMINDER')))
            mail = db.query(MailOutbox).filter_by(invoice_id=key, purpose='RETURN_REMINDER').one()
            message = BytesParser(policy=policy.default).parsebytes(mail.message)
            self.assertEqual([a.get_payload(decode=True) for a in message.iter_attachments()],
                             [original.xml_blob, original.file_blob])
            self.assertEqual(str(message['to']), original.customer_email)
        again = self.preview(statement(('121,50','Example recipient','SYNTHETIC-3 erneut')))['rows'][0]
        self.assertEqual(again['plan'][0]['amount'], '121.50')
        self.assertIn('targets',self.confirm([dict(token=again['token'],parts=again['plan'])])[0])
        with database.SessionLocal() as db:
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=key,purpose='RETURN_REMINDER').one().state,'cancelled')
            self.assertEqual(budget_income_totals(db,[1])[1].paid,Decimal('121.50'))

    def test_stop_after_return_needs_confirmation_and_no_mail(self):
        from models.mail_outbox import MailOutbox
        from models.outgoing_cancellation import OutgoingCancellation
        key, base, version = self.reopen_outgoing('0')
        url = base + '/return-decision'
        cmd = dict(action='stop',version=version)
        self.assertEqual(self.client.post(url,headers=self.headers(),json=cmd).status_code,422)
        cmd.update(confirmed=True)
        self.assertEqual(self.client.post(url,headers=self.headers(),json=dict(cmd,pass_fee=True)).status_code,422)
        result = self.client.post(url,headers=self.headers('treasurer'),json=cmd)
        self.assertEqual(result.status_code,200,result.text)
        with database.SessionLocal() as db:
            original = db.get(Invoice,key)
            self.assertTrue(original.is_archived)
            self.assertFalse(original.is_paid)
            self.assertFalse(original.return_review['pending'])
            self.assertEqual(balance(db,original).outstanding,0)
            self.assertEqual(db.get(OutgoingCancellation,key).mode,'internal')
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=key).count(),1)

    def test_legacy_return_and_failed_dispatch_keep_decision_open(self):
        key, base, version = self.reopen_outgoing()
        with database.SessionLocal() as db:
            item = db.get(Invoice,key)
            item.return_review = dict(day='2026-11-04', tasks=['clarify'], pending=True)
            db.commit()
        self.assertEqual(self.client.get(base,headers=self.headers()).json()['return_review']['fee'],'2.50')
        cmd = dict(version=version, action='remind', confirmed=True, pass_fee=False,
                   mail=dict(subject='Zahlungserinnerung',body='Bitte die Rechnung begleichen.'))
        with patch('workflows.mail.Mail.send',side_effect=RuntimeError('Testfehler')):
            self.assertEqual(self.client.post(base+'/return-decision',headers=self.headers(),json=cmd).status_code,409)
        with database.SessionLocal() as db:
            self.assertTrue(db.get(Invoice,key).return_review['pending'])
        response = self.client.post(base+'/return-decision',headers=self.headers(),json=cmd)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(Decimal(self.client.get(base,headers=self.headers()).json()['balance']['outstanding']),119)

    def test_replacement_is_atomic_and_gets_a_new_number(self):
        from test_api import APIRegressionTests
        from tests.invoice_samples import mock_generated
        key, base, version = self.reopen_outgoing()
        self.reserve_number = APIRegressionTests.reserve_number.__get__(self)
        value = APIRegressionTests.prepare_generated_invoice(self)
        value['replaces_return'] = dict(id=key, version=version, pass_fee=True)
        def save():
            with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
                return self.client.post('/api/v1/outgoing-e-invoices/invoice',headers=self.headers(),json=value)
        failure = save()
        self.assertEqual(failure.status_code,422,failure.text)
        self.assertTrue(self.client.get(base,headers=self.headers()).json()['return_review']['pending'])
        value['document']['posten'].append(dict(positionsnummer='2',beschreibung='Bankgebühr zur Rückbuchung',
            menge='1',einheit='H87',einzelpreis_netto='2.10',umsatzsteuersatz='19',steuerkategorie='S'))
        response = save()
        self.assertEqual(response.status_code,201,response.text)
        with database.SessionLocal() as db:
            original, replacement = db.get(Invoice,key), db.get(Invoice,response.json()['id'])
            self.assertTrue(original.is_archived)
            self.assertEqual(original.return_review['replacement_id'], replacement.id)
            self.assertFalse(replacement.is_archived)
            self.assertNotEqual(original.invoice_number,replacement.invoice_number)
            self.assertEqual(replacement.amount,Decimal('121.50'))

    def test_return_existing_external_delivery_needs_evidence(self):
        from models.mail_outbox import MailOutbox
        key, base, version = self.reopen_outgoing()
        cmd = dict(action='remind', manual=True, confirmed=True, version=version, pass_fee=True,
                   mail=dict(subject='Erinnerung', body='Bitte 121,50 EUR überweisen.'))
        url = base + '/return-decision'
        self.assertEqual(self.client.post(url, headers=self.headers(), json=cmd).status_code, 422)
        cmd.update(note='Per Post am 04.11.2026')
        result = self.client.post(url, headers=self.headers(), json=cmd)
        self.assertEqual(result.status_code, 200, result.text)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, key)
            self.assertEqual(invoice.return_review['delivery'], 'manual')
            self.assertEqual(balance(db, invoice).outstanding, Decimal('121.50'))
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=key, purpose='RETURN_REMINDER').count(), 0)

    def test_reminder_accepted_does_not_consume_a_workflow_step(self):
        from models.mail_outbox import MailOutbox
        from app.mail_worker import accepted
        key, base, version = self.reopen_outgoing()
        cmd = dict(action='remind', confirmed=True, version=version, pass_fee=False,
                   mail=dict(subject='Erinnerung', body='Bitte 119,00 EUR überweisen.'))
        response = self.client.post(base+'/return-decision', headers=self.headers(), json=cmd)
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice,key)
            status = invoice.status
            mail = db.query(MailOutbox).filter_by(invoice_id=key,purpose='RETURN_REMINDER').one()
            mail.state = 'sent'
            accepted(db,mail)
            self.assertEqual(invoice.return_review['delivery'],'sent')
            self.assertEqual(invoice.status,status)
            self.assertFalse(any(s.completed for s in invoice.workflows if s.step_id.startswith('REMINDER')))

    def test_return_and_payment_in_same_statement_with_discount_and_fee(self):
        from core.budget_income import budget_income_totals
        from core.invoice_balance import reminder_balance
        from fastapi import HTTPException
        key = self.outgoing(skonto_prozent='2', skonto_tage=14)
        from datetime import datetime
        with database.SessionLocal() as db:
            bill = db.get(Invoice, key)
            bill.invoice_date = datetime(2026, 10, 20)
            bill.discount_percentage, bill.discount_days = Decimal('2'), 14
            db.commit()
        file = statement(('116,62','Example recipient','SYNTHETIC-3'),
                         ('-119,12','Example recipient','Rücklastschrift SYNTHETIC-3')).decode().replace(
            'Status','Status;Lastschrift Ursprungsbetrag;Auslagenersatz Ruecklastschrift').replace(
            'gebucht','gebucht;;',1).replace('3;gebucht\n','3;gebucht;116,62;2,50\n').encode()
        payment, row = self.preview(file)['rows']
        self.assertFalse(row['auto'])
        self.assertEqual(len(row['return_options']), 1)
        self.assertEqual(row['return_options'][0]['discount'], '2.38')
        first = dict(token=payment['token'], parts=payment['plan'])
        back = return_choice(row, fee='2.50', fee_budget_id=1, authorization_reference='Gebührenvereinbarung', pass_fee=True)
        for invalid in [dict(back, reviewed=False), dict(back, return_order=dict(back['return_order'], fee='2.40')),
                        dict(back,return_order=dict(back['return_order'], authorization_reference='')),
                        dict(back,manual=self.manual(payment)['manual'])]:
            self.assertTrue(all('error' in r for r in self.confirm([first, invalid])))
        with database.SessionLocal() as db:
            self.assertEqual(db.query(InvoiceSettlement).count(),0)
            self.assertEqual(db.query(BudgetBooking).count(),0)
        result = self.confirm([back, first])
        self.assertTrue(all('targets' in r for r in result),result)
        self.assertEqual(self.confirm([back, first]), result)
        self.assertTrue(self.preview(file)['rows'][1]['blocked'])
        with database.SessionLocal() as db:
            bill = db.get(Invoice, key)
            self.assertFalse(bill.is_archived)
            self.assertIsNone(bill.payment_date)
            value = balance(db, bill)
            self.assertEqual((value.outstanding,value.discount,value.paid),(119,0,0))
            self.assertEqual(budget_income_totals(db,[1])[1].outstanding,119)
            self.assertEqual(db.query(BudgetBooking).one().amount, Decimal('2.50'))
            self.assertEqual(db.query(InvoiceSettlement).filter_by(kind='return').one().reverses_id,
                             db.query(InvoiceSettlement).filter_by(kind='payment').one().id)
            self.assertEqual(bill.return_review['tasks'], ['clarify','fee'])
            with self.assertRaises(HTTPException):
                reminder_balance(db, bill)
            with patch('core.budget_year.today',return_value=date(2027,1,7)):
                with self.assertRaises(HTTPException):
                    reminder_balance(db,bill)
            version=bill.version
        url = '/api/v1/invoice-corrections/invoice/' + key
        detail=self.client.get(url, headers=self.headers('treasurer')).json()
        self.assertEqual({e['kind'] for e in detail['timeline']},{'return','payment','discount','undo_skonto'})
        tasks = self.client.get('/api/v1/workspace', headers=self.headers('treasurer')).json()['tasks']
        self.assertTrue(any(x['id']==key and 'Rückgabe klären' in x['next_action'] for x in tasks['items']))
        cmd=dict(version=version,task='clarify',note='Rückgabe geklärt')
        self.assertEqual(self.client.post(url+'/return-review',headers=self.headers('member'),json=cmd).status_code,403)
        self.assertEqual(self.client.post(url+'/return-review',headers=self.headers('treasurer'),json=cmd).status_code,403)
        preview = self.preview(statement(('116,62','Example recipient','SYNTHETIC-3 erneut')))
        again = preview['rows'][0]
        self.assertTrue(again['possible'])
        info = preview['invoices'][key]
        self.assertEqual(info['discounts'][0]['amount'], '116.62')
        part = dict(id=key,version=info['version'],amount='116.62',mode='discount',discount_index=0)
        self.assertIn('targets',self.confirm([self.choice(again,part,distinct=True)])[0])

    def test_collective_return_reopens_only_original_allocations(self):
        keys = [self.outgoing(), self.outgoing()]
        purpose='SYNTHETIC-3 / SYNTHETIC-4'
        pay = self.preview(statement(('238','Example recipient',purpose)))['rows'][0]
        self.confirm([dict(token=pay['token'],parts=pay['plan'])])
        row = self.preview(statement(('-238','Example recipient','Rückgabe ' + purpose)))['rows'][0]
        cmd=return_choice(row)
        self.assertEqual(len(cmd['return_order']['parts']),2)
        self.assertIn('error',self.confirm([dict(cmd,return_order=dict(cmd['return_order'],parts=cmd['return_order']['parts'][:1]))])[0])
        self.assertIn('targets',self.confirm([cmd])[0])
        with database.SessionLocal() as db:
            for key in keys:
                self.assertEqual(balance(db,db.get(Invoice,key)).outstanding,119)

    def test_camt_return_with_entry_fee_and_original_transaction_amount(self):
        key = self.outgoing()
        pay = self.preview(statement(('119','Example recipient','SYNTHETIC-3')))['rows'][0]
        self.confirm([dict(token=pay['token'],parts=pay['plan'])])
        xml = sample_xml(DAY).replace('5.00</Amt><CdtDbtInd>DBIT', '121.50</Amt><CdtDbtInd>DBIT').replace(
            'Monatliche Gebühr', 'SYNTHETIC-3').replace('<AcctSvcrRef>BANK-DEMO-2026-1',
            '<Chrgs><TtlChrgsAndTaxAmt Ccy="EUR">2.50</TtlChrgsAndTaxAmt></Chrgs><AcctSvcrRef>BANK-DEMO-2026-1')
        before, after = xml.split('BANK-DEMO-2026-1')
        xml = before + 'BANK-DEMO-2026-1' + after.replace('<TxDtls>', '<TxDtls><RtrInf/><Amt Ccy="EUR">119.00</Amt>', 1)
        row = self.preview(xml.encode())['rows'][1]
        self.assertEqual((row['original_amount'],row['return_fee']),('119.00','2.50'))
        self.assertEqual(row['return_options'][0]['id'],key)
        self.assertIn('targets',self.confirm([return_choice(row,fee='2.50')])[0])
        self.assertTrue(self.preview(xml.encode())['rows'][1]['blocked'])

    def test_manual_installment_return_uses_one_payment_once(self):
        key = self.outgoing()
        a,b = self.preview(statement(('30','Example recipient','SYNTHETIC-3'), ('89','Example recipient','SYNTHETIC-3')))['rows']
        self.confirm([dict(token=row['token'],parts=row['plan']) for row in (a,b)])
        url = '/api/v1/invoice-corrections/invoice/' + key
        detail=self.client.get(url,headers=self.headers('treasurer')).json()
        payment=next(p for p in detail['return_payments'] if Decimal(p['amount'])==30)
        command=return_choice(dict(return_token='',return_options=[payment]))['return_order']
        command.update(day='2026-11-04', method='direct_debit', evidence='Kontoauszug Nr. 12')
        def submit(user='treasurer'):
            return self.client.post(BASE+'/return/'+key,headers=self.headers(user),json=command)
        self.assertEqual(submit('member').status_code,403)
        self.assertEqual(submit().status_code,200)
        self.assertEqual(submit().status_code,409)
        with database.SessionLocal() as db:
            bill=db.get(Invoice,key)
            self.assertEqual(balance(db,bill).outstanding,30)
            command['parts'][0]['version']=bill.version
        self.assertEqual(submit().status_code,409)
        from models.budget import Budget
        with database.SessionLocal() as db:
            before = db.get(Budget,1).outgoing_amount
        response = self.client.post(url+'/return-decision', headers=self.headers(),
            json=dict(version=command['parts'][0]['version'], action='stop', confirmed=True))
        self.assertEqual(response.status_code,200,response.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget,1).outgoing_amount, before - Decimal('30.00'))
            value = balance(db,db.get(Invoice,key))
            self.assertEqual((value.paid,value.outstanding,value.refundable),(89,0,0))

    def test_return_of_workflow_only_payment_and_second_closure(self):
        key = self.outgoing()
        def finish(version, day):
            res = self.client.post(f'/api/v1/workflows/invoice/{key}/paid',
                headers=self.headers('treasurer') | {'If-Match':str(version)},json={'payment_date':day})
            self.assertEqual(res.status_code,200,res.text)
        finish(1,'2026-11-02')
        row = self.preview(statement(('-119','Example recipient','Rücklastschrift SYNTHETIC-3')))['rows'][0]
        self.assertEqual(row['return_options'][0]['payment_id'], 'legacy')
        self.assertIn('targets',self.confirm([return_choice(row)])[0])
        with database.SessionLocal() as db:
            bill = db.get(Invoice,key)
            self.assertEqual(balance(db,bill).outstanding,119)
            self.assertTrue(any(s.step_id=='SENT2CUSTOMER' and s.completed for s in bill.workflows))
            self.assertFalse(any(s.step_id=='PAID' for s in bill.workflows))
            version = bill.version
        finish(version,'2026-11-04')
        with database.SessionLocal() as db:
            bill=db.get(Invoice,key)
            self.assertTrue(bill.is_paid)
            self.assertEqual(balance(db,bill).paid,119)
            self.assertEqual(db.query(InvoiceSettlement).filter_by(kind='payment').count(),2)


class SupplierReturnTests(ImportRequests, test_payment_discount.PaymentSetup):
    transfer = BankDiscountTests.transfer

    def test_recalled_transfer_preserves_approval_and_reinstates_discount_options(self):
        self.ready()
        def pay(day):
            row=self.preview(statement(('-67.62','Supplier','Rechnung SYNTHETIC')).replace(b'03.11.26',day))['rows'][0]
            self.assertEqual(row['plan'][0]['mode'],'discount')
            self.assertIn('targets',self.confirm([self.choice(row,*row['plan'],distinct=True)])[0])
        pay(b'02.11.26')
        row=self.transfer('67.62','Rücküberweisung')
        result=self.confirm([return_choice(row)])
        self.assertIn('targets',result[0],result)
        with database.SessionLocal() as db:
            bill=db.get(Invoice,self.id)
            self.assertEqual(balance(db,bill).outstanding,69)
            self.assertEqual(bill.return_review['tasks'],['account'])
            self.assertEqual([s.step_id for s in bill.workflows if not s.completed],['MARK_AS_PAID'])
        tasks = self.client.get('/api/v1/workspace', headers=self.headers('member')).json()['tasks']
        self.assertTrue(any(x['id']==self.id and 'Bankverbindung prüfen' in x['next_action'] for x in tasks['items']))
        pay(b'03.11.26')

    def test_early_debit_return_keeps_open_approvals(self):
        pay=self.transfer('-19','Lastschrift')
        self.confirm([dict(token=pay['token'],parts=pay['plan'])])
        row=self.transfer('19','Rücklastschrift')
        self.assertIn('targets',self.confirm([return_choice(row)])[0])
        with database.SessionLocal() as db:
            bill=db.get(Invoice,self.id)
            self.assertEqual(balance(db,bill).outstanding,69)
            self.assertFalse(bill.bank_review)
        self.assertEqual(self.command()['expected_step_id'],'BUDGET_APPROVAL')
