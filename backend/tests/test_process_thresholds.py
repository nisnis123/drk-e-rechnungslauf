"""Configurable thresholds: signed history, role boundaries and real invoice actions."""
import time
from copy import deepcopy
from unittest import TestCase
from sqlalchemy import update
from fastapi import HTTPException

import database
import test_processes
import test_workflow_policy_v2
from models.identity import UserIdentity
from models.invoice import Invoice
from models.notifications import NotificationEvent
from models.process import ProcessVersion
from models.organizational_unit import OrganizationalUnit
from processes import store
from processes.thresholds import DEFAULT_THRESHOLDS

BASE = test_processes.BASE


def limits(lower='750.50', upper='1500.75'):
    return {'leadership_information_eur_from': lower, 'leadership_approval_eur_above': upper}


class ThresholdAdminTests(TestCase):
    setUpClass = classmethod(test_processes.ProcessTests.setUpClass.__func__)
    setUp = test_processes.ProcessTests.setUp
    signed = test_processes.ProcessTests.signed
    local_session = test_processes.ProcessTests.local_session
    create = test_processes.ProcessTests.create
    start = test_processes.ProcessTests.start
    callback = test_processes.ProcessTests.callback
    sign = test_processes.ProcessTests.sign
    activate = test_processes.ProcessTests.activate

    def save(self, version, document):
        return self.client.put(BASE + '/draft/' + version['id'], headers=self.origin,
            json={'revision': version['revision'], 'document': document})

    def test_validation_rejects_invalid_limits_without_changing_draft(self):
        version = self.create()
        for thresholds in [limits('0'), limits('-1'), limits('750.501'), limits('NaN'),
                           limits('Infinity'), limits('1e3'), limits('750,50'), limits('1000000000000'),
                           limits(500), limits(True), limits('1500.75'), limits('1600'),
                           {}, None, {**limits(), 'extra': '1'}]:
            with self.subTest(thresholds=thresholds):
                result = self.save(version, {**version['document'], 'thresholds': thresholds})
                self.assertEqual(result.status_code, 422, result.text)
        draft = self.client.get(BASE).json()['draft']
        self.assertEqual(draft['revision'], version['revision'])
        self.assertEqual(draft['document']['thresholds'], DEFAULT_THRESHOLDS)
        for thresholds in [limits('0.01', '0.02'), limits('999999999999.98', '999999999999.99')]:
            result = self.save(draft, {**draft['document'], 'thresholds': thresholds})
            self.assertEqual(result.status_code, 200, result.text)
            draft = result.json()

    def test_bank_allocation_rule_requires_a_signed_boolean(self):
        version = self.create()
        for bad in [1, 'true', None]:
            self.assertEqual(self.save(version, {**version['document'], 'bank_require_allocation':bad}).status_code, 422)
        version = self.save(version, {**version['document'], 'bank_require_allocation':True}).json()
        self.callback(self.start(version))
        signed = self.sign(version).json()
        self.assertTrue(signed['attestation']['policy']['bank_require_allocation'])
        self.assertTrue(self.client.get(BASE).json()['policy']['bank_require_allocation'])

    def test_admin_can_sign_a_nonnegative_waiver_cap(self):
        version = self.create()
        self.assertEqual(version['document']['waiver_limit_eur'], '50.00')
        for bad in ['-1', '1e2', '1,00', '0.001', '', None, 50, True]:
            response = self.save(version, {**version['document'], 'waiver_limit_eur': bad})
            self.assertEqual(response.status_code, 422, response.text)
        for limit in ['0', '20.01']:
            version = self.save(version, {**version['document'], 'waiver_limit_eur': limit}).json()
        self.callback(self.start(version))
        signed = self.sign(version).json()
        self.assertEqual(signed['attestation']['policy']['waiver_limit_eur'], '20.01')

    def test_thresholds_invalidate_reauth_are_signed_and_detect_tampering(self):
        version = self.create()
        self.callback(self.start(version))
        response = self.save(version, {**version['document'], 'thresholds': limits()})
        self.assertEqual(response.status_code, 200, response.text)
        changed = response.json()
        self.assertEqual(self.sign(changed).status_code, 409)
        self.assertEqual(self.save(version, version['document']).status_code, 409)
        self.callback(self.start(changed))
        signed = self.sign(changed)
        self.assertEqual(signed.status_code, 200, signed.text)
        self.assertEqual(signed.json()['attestation']['policy']['leadership_information_eur_from'], '750.50')
        self.assertEqual(self.client.get(BASE).json()['policy']['leadership_approval_eur_above'], '1500.75')
        with self.sessions() as db:
            version = db.get(ProcessVersion, changed['id'])
            db.execute(update(ProcessVersion).where(ProcessVersion.id == version.id).values(
                document={**version.document, 'thresholds': limits('10', '20')}))
            db.commit()
            db.expire_all()
            with self.assertRaises(HTTPException):
                store.require_verified(db, db.get(ProcessVersion, changed['id']))
            db.execute(update(ProcessVersion).where(ProcessVersion.id == changed['id']).values(
                document={**version.document, 'thresholds': None}))
            db.commit()
        result = self.client.get(BASE)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertFalse(result.json()['active']['integrity_valid'])
        self.assertFalse(result.json()['can_edit_thresholds'])

    def test_historical_v3_signature_without_threshold_field_remains_valid(self):
        version = self.create()
        old_document = {k: v for k, v in version['document'].items() if k not in {'thresholds', 'waiver_limit_eur'}}
        version = self.save(version, old_document).json()
        self.callback(self.start(version))
        original = self.sign(version).json()
        with self.sessions() as db:
            signature = db.get(ProcessVersion, original['id']).signature
        draft = self.create()
        changed = self.save(draft, {**draft['document'], 'thresholds': limits()}).json()
        self.callback(self.start(changed))
        self.assertEqual(self.sign(changed).status_code, 200)
        with self.sessions() as db:
            old = store.require_verified(db, db.get(ProcessVersion, original['id']))
            self.assertNotIn('thresholds', old.document)
            self.assertNotIn('waiver_limit_eur', old.attestation['policy'])
            self.assertEqual(old.signature, signature)
            self.assertEqual(old.attestation, original['attestation'])

    def test_treasurer_can_change_and_sign_only_thresholds(self):
        active = self.activate()
        self.local_session(roles=['treasurer'], username='cashier', subject='cashier-sub')
        state = self.client.get(BASE).json()
        self.assertFalse(state['can_edit_process'])
        self.assertTrue(state['can_edit_thresholds'])
        draft = self.create()
        for field, value in [('waiver_limit_eur', '5000'), ('title', 'Unzulässige Änderung'), ('note', 'Neue Notiz'), ('incoming_required_fields', [])]:
            denied = self.save(draft, {**draft['document'], field: value})
            self.assertEqual(denied.status_code, 403, denied.text)
        steps = deepcopy(draft['document'])
        steps['branches'][0]['steps'][0]['action'] = 'Andere Aktion'
        self.assertEqual(self.save(draft, steps).status_code, 403)
        self.assertEqual(self.client.post(BASE + '/draft/' + draft['id'] + '/standard', headers=self.origin,
            json={'revision': draft['revision'], 'confirm': True}).status_code, 403)
        self.assertEqual(self.client.post(BASE + '/adopt-legacy', headers=self.origin,
            json={'version_id': active['id'], 'invoice_ids': [1], 'confirm': True}).status_code, 403)
        response = self.save(draft, {**draft['document'], 'thresholds': limits()})
        self.assertEqual(response.status_code, 200, response.text)
        draft = response.json()
        callback, _ = self.callback(self.start(draft), sub='cashier-sub')
        self.assertEqual(callback.headers['location'], '/administration/prozesse?verified=1')
        signed = self.sign(draft)
        self.assertEqual(signed.status_code, 200, signed.text)
        self.assertTrue(signed.json()['integrity_valid'])

    def test_treasurer_cannot_overwrite_an_admin_draft(self):
        active = self.activate()
        draft = self.create()
        draft = self.save(draft, {**draft['document'], 'title': 'Admin-Änderungen'}).json()
        self.local_session(roles=['treasurer'], username='cashier', subject='cashier-sub')
        self.assertFalse(self.client.get(BASE).json()['can_edit_thresholds'])
        restored = {**active['document'], 'thresholds': limits()}
        self.assertEqual(self.save(draft, restored).status_code, 403)
        self.assertEqual(self.client.post(BASE + '/draft', headers=self.origin,
            json={'revision': self.client.get(BASE).json()['revision'], 'fresh_standard': True}).status_code, 403)

    def test_treasurer_cannot_initialize_or_upgrade_a_process(self):
        self.local_session(roles=['treasurer'], username='cashier', subject='cashier-sub')
        state = self.client.get(BASE).json()
        self.assertFalse(state['can_edit_thresholds'])
        self.assertEqual(self.client.post(BASE + '/draft', headers=self.origin,
            json={'revision': state['revision']}).status_code, 403)
        from process_fixture import install
        with self.sessions() as db:
            install(db, self.admin_id, policy=2)
            db.commit()
        state = self.client.get(BASE).json()
        for fresh in [False, True]:
            self.assertEqual(self.client.post(BASE + '/draft', headers=self.origin,
                json={'revision': state['revision'], 'fresh_standard': fresh}).status_code, 403)

    def test_demotion_to_treasurer_cannot_sign_other_process_changes(self):
        self.activate()
        draft = self.create()
        draft = self.save(draft, {**draft['document'], 'title': 'Andere Prozessänderung'}).json()
        self.callback(self.start(draft))
        with self.sessions() as db:
            db.query(UserIdentity).filter_by(user_id=self.admin_id).one().local_roles = ['treasurer']
            db.commit()
        self.assertEqual(self.sign(draft).status_code, 403)

    def test_treasurer_role_is_rechecked_at_callback_and_signing(self):
        self.activate()
        cashier = self.local_session(roles=['treasurer'], username='cashier', subject='cashier-sub')
        draft = self.create()
        query = self.start(draft)
        with self.sessions() as db:
            db.query(UserIdentity).filter_by(user_id=cashier).one().local_roles = []
            db.commit()
        response, _ = self.callback(query, sub='cashier-sub')
        self.assertIn('error=', response.headers['location'])
        self.assertEqual(self.sign(draft).status_code, 403)
        with self.sessions() as db:
            db.query(UserIdentity).filter_by(user_id=cashier).one().local_roles = ['treasurer']
            db.commit()
        self.callback(self.start(draft), sub='cashier-sub')
        with self.sessions() as db:
            db.query(UserIdentity).filter_by(user_id=cashier).one().local_roles = []
            db.commit()
        self.assertEqual(self.sign(draft).status_code, 403)

    def test_other_roles_cannot_read_edit_or_sign_thresholds(self):
        draft = self.create()
        for role in ['secretary', 'org_editor', 'org_reader', 'member']:
            self.local_session(roles=[role], username=role, subject=role)
            self.assertEqual(self.client.get(BASE).status_code, 403)
            self.assertEqual(self.save(draft, {**draft['document'], 'thresholds': limits()}).status_code, 403)
            self.assertEqual(self.sign(draft).status_code, 403)


class ThresholdWorkflowTests(TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_workflow_policy_v2.WorkflowPolicyV2Tests.setUpClass.__func__)
    tearDownClass = classmethod(test_workflow_policy_v2.WorkflowPolicyV2Tests.tearDownClass.__func__)
    setUp = test_workflow_policy_v2.WorkflowPolicyV2Tests.setUp
    headers = test_workflow_policy_v2.WorkflowPolicyV2Tests.headers
    make_invoice = test_workflow_policy_v2.WorkflowPolicyV2Tests.make_invoice
    execute = test_workflow_policy_v2.WorkflowPolicyV2Tests.execute
    actions = test_workflow_policy_v2.WorkflowPolicyV2Tests.actions

    def configure(self, lower='750.50', upper='1500.75'):
        with database.SessionLocal() as db:
            draft = store.create_draft(db, 3)
            store.save_draft(db, draft, {**draft.document, 'thresholds': limits(lower, upper)}, 3)
            store.activate(db, draft, db.get(UserIdentity, 'test-process-signer'), int(time.time()))
            db.commit()

    def test_custom_incoming_boundaries_and_notification_kind(self):
        for lower, upper, cases in [
            ('750.50', '1500.75', [('750.49', 'LOW', None), ('750.50', 'MEDIUM', 'leadership_info'),
                                ('1500.75', 'MEDIUM', 'leadership_info'), ('1500.76', 'HIGH', 'approval')]),
            ('250.25', '800.50', [('250.24', 'LOW', None), ('250.25', 'MEDIUM', 'leadership_info'),
                               ('800.50', 'MEDIUM', 'leadership_info'), ('800.51', 'HIGH', 'approval')])]:
            self.configure(lower, upper)
            for amount, branch, kind in cases:
                with self.subTest(amount=amount):
                    invoice_id = self.make_invoice(amount)
                    result = self.execute(invoice_id)
                    self.assertEqual(result.status_code, 200, result.text)
                    with database.SessionLocal() as db:
                        item = db.get(Invoice, invoice_id)
                        self.assertEqual(item.process_branch, 'INCOMING_' + branch)
                        store.invoice_version(db, item)
                        events = db.query(NotificationEvent).filter_by(invoice_id=invoice_id).filter(
                            NotificationEvent.kind.in_(['leadership_info', 'approval'])).all()
                        self.assertEqual([e.kind for e in events], [kind] if kind else [])
                    if branch == 'HIGH':
                        self.assertEqual(self.execute(invoice_id, username='treasurer').status_code, 403)
                        self.assertEqual(self.execute(invoice_id, username='admin', roles=[]).status_code, 200)
                    self.assertEqual(self.execute(invoice_id, username='treasurer').status_code, 200)

    def test_outgoing_boundaries_use_custom_approval_and_information(self):
        self.configure()
        for amount, high, info in [('750.49', False, False), ('750.50', False, True),
                                   ('1500.75', False, True), ('1500.76', True, True)]:
            invoice_id = self.make_invoice(amount, outgoing=True)
            if high:
                self.assertEqual(self.execute(invoice_id).status_code, 403)
                self.assertEqual(self.execute(invoice_id, username='admin', roles=[]).status_code, 200)
            result = self.execute(invoice_id)
            self.assertEqual(result.status_code, 200, result.text)
            with database.SessionLocal() as db:
                self.assertEqual(db.get(Invoice, invoice_id).process_branch, 'OUTGOING_HIGH' if high else 'OUTGOING_DIRECT')
                self.assertEqual(db.query(NotificationEvent).filter_by(invoice_id=invoice_id, kind='leadership_info').count(), int(info))

    def test_running_invoices_keep_previous_thresholds_and_cannot_skip_approval(self):
        old = self.make_invoice('600')
        self.configure()
        new = self.make_invoice('600')
        for invoice_id, expected in [(old, 'INCOMING_MEDIUM'), (new, 'INCOMING_LOW')]:
            with database.SessionLocal() as db:
                item = db.get(Invoice, invoice_id)
                self.assertEqual(item.process_branch, expected)
                store.invoice_version(db, item)
            self.assertEqual(self.execute(invoice_id).status_code, 200)
            with database.SessionLocal() as db:
                self.assertEqual(db.query(NotificationEvent).filter_by(invoice_id=invoice_id, kind='leadership_info').count(), int(invoice_id == old))
        with database.SessionLocal() as db:
            item = db.get(Invoice, new)
            item.amount = 1501
            with self.assertRaises(HTTPException):
                store.invoice_version(db, item)

    def test_exceptions_remain_and_elected_information_uses_custom_threshold(self):
        self.configure()
        foreign = self.make_invoice('2000', 'USD', outgoing=True)
        self.assertEqual(self.execute(foreign).status_code, 200)
        self.assertEqual(self.execute(foreign).status_code, 403)
        self.assertEqual(self.execute(foreign, username='treasurer').status_code, 200)
        treasury = self.make_invoice('2000', outgoing=True, treasury=True)
        self.assertEqual(self.execute(treasury, username='treasurer').status_code, 200)
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 1).voted = True
            db.commit()
        for amount, info in [('600', False), ('750.50', True), ('2000', True)]:
            invoice_id = self.make_invoice(amount, outgoing=True)
            self.assertEqual(self.execute(invoice_id).status_code, 200)
            with database.SessionLocal() as db:
                self.assertEqual(db.get(Invoice, invoice_id).process_branch, 'OUTGOING_ELECTED')
                self.assertEqual(db.query(NotificationEvent).filter_by(invoice_id=invoice_id, kind='leadership_info').count(), int(info))
