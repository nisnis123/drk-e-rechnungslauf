"""Budget limits through actual authenticated APIs and immutable approval evidence."""
from decimal import Decimal
import unittest
from invoice_fixture_ids import invoice_fixture_id
import database
import test_workflow_policy_v2 as fixture
from core import budget_monitoring as control
from core.notification_policy import effective_interval
from models.budget import Budget
from models.budget_monitoring import BudgetLimitApproval
from models.invoice import Invoice
from models.notifications import NotificationEvent
from models.user_org_unit import UserOrgUnit


class BudgetMonitoringTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(fixture.WorkflowPolicyV2Tests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.WorkflowPolicyV2Tests.tearDownClass.__func__)
    setUp = fixture.WorkflowPolicyV2Tests.setUp
    headers = fixture.WorkflowPolicyV2Tests.headers
    execute = fixture.WorkflowPolicyV2Tests.execute
    actions = fixture.WorkflowPolicyV2Tests.actions

    def budget(self, total, used, enabled=True):
        with database.SessionLocal() as db:
            b = db.get(Budget, 1)
            b.total_amount, b.remaining_amount = Decimal(total), Decimal(total) - Decimal(used)
            b.monitoring_enabled = enabled
            db.flush()
            control.reconcile(db, [1], actor_id=1)
            result = control.statuses(db, [b])[1]
            db.commit()
            return result

    def grant(self, user='admin', version=None, reason='Unaufschiebbare Ausgabe, Vorstandsbeschluss.'):
        if version is None:
            with database.SessionLocal() as db:
                version = db.get(Invoice, invoice_fixture_id(1)).version
        return self.client.post(f'/api/v1/invoices/{invoice_fixture_id(1)}/budget-control/approve', headers=self.headers(user),
                                json={'expected_invoice_version': version, 'reason': reason})

    def test_decimal_boundaries_and_zero_budget(self):
        for used, expected in [('79.99','green'),('80','yellow'),('99.99','yellow'),('100','orange'),('109.99','orange'),('110','red')]:
            self.assertEqual(self.budget('100', used)['state'], expected)
        self.assertEqual(self.budget('0','99.99')['state'], 'unplanned')
        zero = self.budget('0','100')
        self.assertEqual(zero['state'], 'red')
        self.assertIsNone(zero['percentage'])
        response = self.client.get('/api/v1/budgets/1', headers=self.headers())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()['usage_percentage'])

    def test_intake_is_allowed_but_payment_requires_independent_board(self):
        self.budget('100','110')
        self.assertEqual(self.execute().status_code, 200)
        denied = self.execute(username='treasurer')
        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertIn('Freigabe durch Leitung', denied.text)
        self.assertEqual(self.grant('treasurer').status_code, 403)
        self.assertEqual(self.grant(version=1).status_code, 409)
        granted = self.grant()
        self.assertEqual(granted.status_code, 200, granted.text)
        self.assertFalse(granted.json()['pending'])
        self.assertEqual(self.execute(username='treasurer').status_code, 200)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget,1).monitoring_state, 'red')
            self.assertEqual(db.query(BudgetLimitApproval).count(),1)

    def test_board_approval_not_before_budget_review_and_no_self_approval(self):
        self.budget('100','110')
        self.assertEqual(self.grant().status_code,403)
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=1,org_unit_id=3,responsible=True));db.commit()
        self.assertEqual(self.execute().status_code,200)
        self.assertEqual(self.grant('member').status_code,403)
        self.assertEqual(self.grant().status_code,200)

    def test_new_lock_generation_and_policy_changes_invalidate_evidence(self):
        self.budget('100','110')
        self.execute()
        self.assertEqual(self.grant().status_code,200)
        self.budget('200','110')
        self.budget('100','110')
        with database.SessionLocal() as db:
            self.assertTrue(control.pending(db,db.get(Invoice,invoice_fixture_id(1))))
        self.assertEqual(self.grant().status_code,200)
        response = self.client.put('/api/v1/admin/budget-monitoring', headers=self.headers('treasurer'),
            json={'revision':1,'yellow':'70','orange':'90','red':'105','zero_limit':'150','reason':'Neue Regeln beschlossen'})
        self.assertEqual(response.status_code,200,response.text)
        with database.SessionLocal() as db:
            self.assertTrue(control.pending(db,db.get(Invoice,invoice_fixture_id(1))))

    def test_exception_stays_visible_and_requires_reason(self):
        bad=self.client.put('/api/v1/budgets/1',headers=self.headers('treasurer'),json={'monitoring_enabled':False})
        self.assertEqual(bad.status_code,422,bad.text)
        self.budget('100','150')
        good=self.client.put('/api/v1/budgets/1',headers=self.headers('treasurer'),
            json={'monitoring_enabled':False,'monitoring_reason':'Durchlaufende Einsätze','monitoring_reference':'Beschluss 2026/4'})
        self.assertEqual(good.status_code,200,good.text)
        self.assertEqual(good.json()['monitoring']['state'],'purple')
        with database.SessionLocal() as db:
            self.assertFalse(control.pending(db,db.get(Invoice,invoice_fixture_id(1))))
        self.assertEqual(self.budget('0','1',False)['state'],'purple')

    def test_mail_for_owner_even_when_actor_and_no_duplicate_lock_events(self):
        self.budget('100','110')
        with database.SessionLocal() as db:
            events=db.query(NotificationEvent).filter_by(kind='budget_locked').all()
            self.assertEqual({e.recipient for e in events},{'member@example.org','admin@example.org'})
            self.assertTrue(all('gesperrt' in e.detail.lower() for e in events))
            self.assertEqual(effective_interval(db,'budget_locked',1),'immediate')
        self.budget('100','120')
        with database.SessionLocal() as db:
            self.assertEqual(db.query(NotificationEvent).filter_by(kind='budget_locked').count(),2)

    def test_settings_access_order_and_revision_conflicts(self):
        path='/api/v1/admin/budget-monitoring'
        self.assertEqual(self.client.get(path,headers=self.headers()).status_code,403)
        for who in ['treasurer','admin']:
            self.assertEqual(self.client.get(path,headers=self.headers(who)).status_code,200)
        data={'revision':1,'yellow':'80','orange':'100','red':'110','zero_limit':'200','reason':'Beschluss zur Nullbudgetgrenze'}
        self.assertEqual(self.client.put(path,headers=self.headers('admin'),json=data | {'red':'90'}).status_code,422)
        self.assertEqual(self.client.post(path+'/preview',headers=self.headers('admin'),json=data).status_code,200)
        self.assertEqual(self.client.put(path,headers=self.headers('admin'),json=data).status_code,200)
        self.assertEqual(self.client.put(path,headers=self.headers('admin'),json=data).status_code,409)
        self.assertEqual(self.budget('0','150')['state'],'unplanned')

    def test_stage_switches_skip_disabled_levels_and_cover_zero_budgets(self):
        from itertools import product
        self.budget('100', '120')
        with database.SessionLocal() as db:
            rules, budget = control.policy(db), db.get(Budget, 1)
            for yellow, orange, red in product((False, True), repeat=3):
                rules.yellow_enabled, rules.orange_enabled, rules.red_enabled = yellow, orange, red
                expected = 'red' if red else 'orange' if orange else 'yellow' if yellow else 'disabled'
                self.assertEqual(control.status(budget, rules)['state'], expected)
            rules.yellow_enabled = rules.orange_enabled = True
            rules.red_enabled = False
            budget.total_amount, budget.remaining_amount = Decimal(0), Decimal(-150)
            self.assertEqual(control.status(budget, rules)['state'], 'disabled')
            rules.red_enabled = True
            self.assertTrue(control.status(budget, rules)['locked'])
            rules.enabled = False
            self.assertEqual(control.status(budget, rules)['state'], 'disabled')

    def test_preview_precedes_reason_and_does_not_change_active_policy(self):
        path = '/api/v1/admin/budget-monitoring'
        headers = self.headers('admin')
        original = self.client.get(path, headers=headers).json()
        proposed = original | {'yellow': '75.25'}
        preview = self.client.post(path + '/preview', headers=headers, json=proposed)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(set(preview.json()), {'affected', 'locked_before', 'locked_after'})
        for invalid in (proposed, proposed | {'reason': '  a  '}, proposed | {'reason': '   '}):
            self.assertEqual(self.client.put(path, headers=headers, json=invalid).status_code, 422)
        unordered = proposed | {'yellow': proposed['orange'], 'reason': 'Unzulässige Grenzen'}
        self.assertEqual(self.client.post(path + '/preview', headers=headers, json=unordered).status_code, 422)
        self.assertEqual(self.client.put(path, headers=headers, json=unordered).status_code, 422)
        stale = proposed | {'revision': original['revision'] + 1}
        self.assertEqual(self.client.post(path + '/preview', headers=headers, json=stale).status_code, 409)
        self.assertEqual(self.client.get(path, headers=headers).json(), original)

    def test_switches_are_authorized_previewed_and_remove_the_extra_payment_gate(self):
        self.budget('100', '120'); self.execute()
        path = '/api/v1/admin/budget-monitoring'
        data = self.client.get(path, headers=self.headers('admin')).json() | {
            'red_enabled': False, 'reason': 'Sperrstufe vorübergehend aussetzen'}
        self.assertEqual(self.client.put(path, headers=self.headers(), json=data).status_code, 403)
        preview = self.client.post(path+'/preview', headers=self.headers('treasurer'), json=data)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()['locked_after'], 0)
        saved = self.client.put(path, headers=self.headers('treasurer'), json=data)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertFalse(saved.json()['red_enabled'])
        self.assertFalse(self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}/budget-control', headers=self.headers()).json()['pending'])
        self.assertEqual(self.execute(username='treasurer').status_code, 200)

    def test_global_switch_suppresses_notices_and_reactivation_requires_fresh_approval(self):
        self.budget('100', '120'); self.execute(); self.grant()
        path = '/api/v1/admin/budget-monitoring'
        data = self.client.get(path, headers=self.headers('admin')).json() | {
            'enabled': False, 'yellow_enabled': False, 'reason': 'Ampel zeitweise deaktivieren'}
        result = self.client.put(path, headers=self.headers('admin'), json=data)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.client.get('/api/v1/workspace', headers=self.headers()).json()['budget_notices'], [])
        with database.SessionLocal() as db:
            self.assertFalse(control.pending(db, db.get(Invoice, invoice_fixture_id(1))))
            event = db.query(NotificationEvent).filter_by(kind='budget_locked').first()
            self.assertFalse(control.notice_current(db, event, db.get(Budget, 1)))
        data = result.json() | {'enabled': True, 'reason': 'Ampel wieder aktivieren'}
        result = self.client.put(path, headers=self.headers('admin'), json=data)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertFalse(result.json()['yellow_enabled'])
        self.assertEqual(Decimal(str(result.json()['red'])), Decimal('110'))
        with database.SessionLocal() as db:
            self.assertTrue(control.pending(db, db.get(Invoice, invoice_fixture_id(1))))

    def test_impact_does_not_double_count_existing_invoice_and_scope_is_checked(self):
        self.budget('100','110')
        data={'budget_id':1,'invoice_id':invoice_fixture_id(1),'amount':'100'}
        response=self.client.post('/api/v1/budgets/monitoring/impact',headers=self.headers(),json=data)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(Decimal(str(response.json()['used_amount'])),110)
        self.assertEqual(self.client.post('/api/v1/budgets/monitoring/impact',headers=self.headers('outsider'),json=data).status_code,403)

    def test_start_page_assigns_board_task_and_owner_sees_explicit_lock(self):
        self.budget('100','110')
        self.execute()
        owner=self.client.get('/api/v1/workspace',headers=self.headers()).json()
        self.assertTrue(owner['budget_notices'][0]['monitoring']['locked'])
        board=self.client.get('/api/v1/workspace',headers=self.headers('admin')).json()
        tasks=[t for t in board['tasks']['items'] if t['id']==invoice_fixture_id(1)]
        self.assertEqual(len(tasks),1)
        self.assertIn('Freigabe durch Leitung',tasks[0]['next_action'])
        kasse=self.client.get('/api/v1/workspace',headers=self.headers('treasurer')).json()
        self.assertFalse(any(t['id']==invoice_fixture_id(1) for t in kasse['tasks']['items']))

    def test_content_revision_revokes_grant_without_losing_evidence(self):
        self.budget('100','110'); self.execute()
        self.assertEqual(self.grant().status_code,200)
        with database.SessionLocal() as db:
            invoice=db.get(Invoice,invoice_fixture_id(1))
            from core.audit import record_invoice_change
            invoice.description='Fachlich korrigierter Beleg'
            record_invoice_change(db,invoice,2,'invoice.update_invoice')
            db.commit()
            self.assertTrue(control.pending(db,invoice))
            self.assertEqual(db.query(BudgetLimitApproval).count(),1)

    def test_board_rejection_releases_reservation_and_preserves_history(self):
        self.budget('100','110'); self.execute()
        with database.SessionLocal() as db:
            version=db.get(Invoice,invoice_fixture_id(1)).version
        response=self.client.post(f'/api/v1/invoices/{invoice_fixture_id(1)}/budget-control/reject',headers=self.headers('admin'),
            json={'expected_invoice_version':version,'reason':'Ausgabe wird nicht genehmigt.'})
        self.assertEqual(response.status_code,200,response.text)
        with database.SessionLocal() as db:
            self.assertTrue(db.get(Invoice,invoice_fixture_id(1)).is_archived)
            self.assertEqual(db.get(Budget,1).remaining_amount,90)
            self.assertFalse(control.pending(db,db.get(Invoice,invoice_fixture_id(1))))

    def test_multiple_budget_gate_is_per_share_and_hides_other_budget_balances(self):
        from models.invoice import InvoiceBudgetAllocation
        with database.SessionLocal() as db:
            invoice=db.get(Invoice,invoice_fixture_id(1))
            invoice.budget_allocations=[InvoiceBudgetAllocation(budget_id=1,amount=60),
                                        InvoiceBudgetAllocation(budget_id=2,amount=40)]
            other=db.get(Budget,2);other.total_amount=100;other.remaining_amount=-20
            db.commit()
        self.budget('100','110')
        with database.SessionLocal() as db:
            rows=control.requirements(db,db.get(Invoice,invoice_fixture_id(1)),3)
            self.assertEqual({r['budget_id'] for r in rows if r['required']},{1,2})
            self.assertEqual({r['budget_id'] for r in rows if r['can_approve']},{1})
        visible=self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}/budget-control',headers=self.headers()).json()
        self.assertEqual([b['id'] for b in visible['budgets']],[1])
        self.assertEqual([r['budget_id'] for r in visible['rows']],[1])

    def test_null_budget_lock_mail_contains_absolute_limit_without_percent(self):
        self.budget('0','100')
        with database.SessionLocal() as db:
            details=[e.detail for e in db.query(NotificationEvent).filter_by(kind='budget_locked')]
            self.assertTrue(details)
            self.assertTrue(all('100,00 €' in text and '%' not in text for text in details))

    def test_foreign_amounts_are_not_interpreted_as_eur(self):
        with database.SessionLocal() as db:
            db.get(Invoice,invoice_fixture_id(1)).currency='JPY';db.commit()
        value=self.budget('100','110')
        self.assertEqual(value['used_amount'],10)
        self.assertEqual(value['unconverted_count'],1)
        self.assertEqual(value['state'],'green')

    def test_no_approval_replay_and_original_process_signature_is_preserved(self):
        self.budget('100','110');self.execute()
        with database.SessionLocal() as db:
            signature=db.get(Invoice,invoice_fixture_id(1)).process_version.signature
        self.assertEqual(self.grant().status_code,200)
        self.assertEqual(self.grant().status_code,403)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice,invoice_fixture_id(1)).process_version.signature,signature)
            self.assertEqual(db.query(BudgetLimitApproval).count(),1)

    def test_own_board_budget_may_be_approved_by_its_board_member_but_payment_stays_independent(self):
        from models.organizational_unit import OrganizationalUnit
        with database.SessionLocal() as db:
            unit=db.get(OrganizationalUnit,1)
            unit.parent_id,unit.voted=None,True
            db.commit()
        self.budget('100','110')
        self.assertEqual(self.execute().status_code,200)
        granted=self.grant('member')
        self.assertEqual(granted.status_code,200,granted.text)
        self.assertFalse(granted.json()['pending'])
        self.assertEqual(granted.json()['history'][0]['approved_by'],1)
        self.assertEqual(self.execute(username='member',roles=['treasurer']).status_code,403)
        self.assertEqual(self.execute(username='treasurer').status_code,200)
        history=self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}/budget-control',headers=self.headers('treasurer')).json()
        self.assertTrue(history['history'])

    def test_rejection_is_exposed_as_a_recorded_board_decision(self):
        self.budget('100','110');self.execute()
        with database.SessionLocal() as db:
            version=db.get(Invoice,invoice_fixture_id(1)).version
        response=self.client.post(f'/api/v1/invoices/{invoice_fixture_id(1)}/budget-control/reject',headers=self.headers('admin'),
            json={'expected_invoice_version':version,'reason':'Nicht gedeckte Sonderausgabe'})
        self.assertEqual(response.status_code,200,response.text)
        result=self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}/budget-control',headers=self.headers('treasurer')).json()
        self.assertEqual(result['rejection']['reason'],'Nicht gedeckte Sonderausgabe')
