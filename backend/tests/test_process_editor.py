"""Exercise the editor and the resulting plans through the real authenticated endpoints."""
import time
from datetime import date, datetime
from unittest import TestCase
from unittest.mock import patch
from fastapi import HTTPException
import database
import test_process_thresholds as fixtures
import test_review_improvements
import test_budget_distribution
from core import incoming_policy, org_memberships
from models.identity import UserIdentity
from models.invoice import Invoice
from models.mail_outbox import MailOutbox
from models.process import ProcessVersion, ProcessRoleBinding
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows
from processes import store, legacy, rules
from processes.preview import Preview, simulate
from processes.standard import standard_document
from workflows.notification_dispatch import Task
from workflows.approval_policy import payment_permission

BASE = fixtures.BASE
ADMIN = fixtures.ThresholdAdminTests
FLOW = fixtures.ThresholdWorkflowTests
REVIEW = 'REVIEW_0123456789abcdef'


def plan(key='INCOMING_LOW', roles=None, relations=None, position=0, **rule):
    doc = dict(standard_document(), policy_version=4)
    if key:
        branch = next(b for b in doc['branches'] if b['key'] == key)
        branch['steps'].insert(position, dict(id=REVIEW, description='Unterlagen vollständig prüfen', action='Bestätigen',
            role_ids=[] if roles is None else roles, relations=['budget_owner'] if relations is None else relations,
            review=rule))
    return doc


def configure(doc):
    with database.SessionLocal() as db:
        draft = store.create_draft(db, 3)
        store.save_draft(db, draft, doc, 3)
        store.activate(db, draft, db.get(UserIdentity, 'test-process-signer'), int(time.time()))
        db.commit()


class EditorTests(TestCase):
    setUpClass = classmethod(ADMIN.setUpClass.__func__)
    setUp, signed, local_session = ADMIN.setUp, ADMIN.signed, ADMIN.local_session
    create, start, callback, sign, activate, save = ADMIN.create, ADMIN.start, ADMIN.callback, ADMIN.sign, ADMIN.activate, ADMIN.save

    def delete(self, v, confirm=True):
        return self.client.delete(BASE + '/draft/' + v['id'], headers=self.origin, params=dict(revision=v['revision'],confirm=confirm))

    def test_confirm_revision_proof_and_recreation(self):
        active = self.activate()
        v = self.create()
        self.assertEqual(self.delete(active).status_code, 409)
        self.assertEqual(self.delete(v, False).status_code, 422)
        updated = self.save(v, plan()).json()
        self.assertEqual(self.delete(v).status_code, 409)
        self.callback(self.start(updated))
        response = self.delete(updated)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.delete(updated).status_code, 409)
        self.assertEqual(self.sign(updated).status_code, 409)
        result = self.client.get(BASE).json()
        self.assertIsNone(result['draft'])
        self.assertEqual(result['active']['id'], active['id'])
        self.assertTrue(result['active']['integrity_valid'])
        with self.sessions() as db:
            self.assertIsNone(db.get(ProcessVersion, updated['id']))
            self.assertFalse(db.query(ProcessRoleBinding).filter_by(version_id=updated['id']).count())
        new = self.create()
        self.assertGreater(new['number'], updated['number'])
        self.assertNotEqual(new['id'], updated['id'])

    def test_no_deletion_by_other_treasurer(self):
        self.activate()
        v = self.create()
        self.local_session(roles=['treasurer'],username='cashier',subject='cashier-sub')
        self.assertEqual(self.delete(v).status_code,403)
        v = self.save(v, dict(v['document'], thresholds=fixtures.limits())).json()
        self.assertEqual(self.delete(v).status_code,200)

    def test_signing_v4_and_copy_without_changing_original_or_bank_switch(self):
        original = self.activate()
        v = self.save(self.create(), plan(mode='two', roles=[2], checklist=['Rechnung geprüft'])).json()
        self.callback(self.start(v))
        signed = self.sign(v)
        self.assertEqual(signed.status_code,200,signed.text)
        self.assertNotIn('bank_statement_closure',signed.json()['document'])
        state = self.client.get(BASE).json()
        self.assertEqual(state['policy']['version'],4)
        copy = self.client.post(BASE+'/draft',headers=self.origin,json={
            'revision':state['revision'],'source_version_id':original['id']})
        self.assertEqual(copy.status_code,201,copy.text)
        self.assertEqual(copy.json()['document'],original['document'])
        self.assertEqual(self.client.get(BASE).json()['active']['id'],v['id'])

    def test_v4_cashier_can_edit_limits_only_and_cannot_switch_policy(self):
        v=self.save(self.create(), dict(plan(None),outgoing_thresholds=fixtures.limits(),manual_separation=True)).json()
        self.callback(self.start(v))
        self.assertEqual(self.sign(v).status_code,200)
        self.local_session(roles=['treasurer'],username='cashier',subject='cashier-sub')
        draft=self.create()
        bad=dict(draft['document'],manual_separation=False)
        self.assertEqual(self.save(draft,bad).status_code,403)
        bad=dict(draft['document'])
        del bad['outgoing_thresholds']
        self.assertEqual(self.save(draft,bad).status_code,403)
        good=dict(draft['document'],outgoing_thresholds=fixtures.limits('650','1750'))
        self.assertEqual(self.save(draft,good).status_code,200)

    def test_invalid_and_unreachable_rules(self):
        v = self.create()
        cases = [plan(minimum='500'), plan(minimum='90',maximum='89'),plan(currency='USD'),
                 plan('INCOMING_FOREIGN',minimum='1'),plan('OUTGOING_DIRECT',position=2),
                 plan(mode='all'),plan(mode='two',relations=['creator']),plan(exclude_creator=True,relations=['creator']),
                 plan(budgets=[123456]),plan(units=[1],budgets=[1]),plan(checklist=['x','x']),
                 plan(roles=[4]), plan(roles=[5]), plan(approvers=[123456]), plan(approvers=[1,1]),
                 plan(approvers=[1], inform=True), plan(approvers=[1],relations=[],inform=True,checklist=['Beleg']),
                 plan(roles=[6]),plan(roles=[2],per_budget=True),plan(reminder_days=0),plan(escalation_days=91)]
        tamper = plan()
        tamper['branches'][0]['steps'][1]['review'] = dict(minimum='99')
        cases.append(tamper)
        for doc in cases:
            r = self.save(v,doc)
            self.assertEqual(r.status_code,422,r.text)
        self.assertEqual(self.client.get(BASE).json()['draft']['revision'],v['revision'])

    def test_preview_boundaries_priority_distribution_and_conflicts(self):
        doc = plan('INCOMING_HIGH',minimum='2500')
        def check(expected,amount,**kwargs):
            result = self.client.post(BASE+'/preview',headers=self.origin,json=dict(document=doc,amount=amount,currency=kwargs.pop('currency','EUR'),**kwargs))
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()['branch'],expected)
            return result.json()
        self.assertFalse(check('INCOMING_LOW','499.99')['information'])
        self.assertTrue(check('INCOMING_MEDIUM','500')['information'])
        self.assertTrue(check('INCOMING_MEDIUM','1000.00')['information'])
        self.assertTrue(check('INCOMING_HIGH','1000.01')['skipped'])
        self.assertFalse(check('INCOMING_HIGH','2500')['skipped'])
        self.assertEqual(check('INCOMING_LOW','150',blocked=True)['steps'][-2]['id'],'BOARD')
        self.assertEqual(len(check('INCOMING_HIGH','1250',top=True)['steps']),2)
        check('OUTGOING_TREASURY','2000',outgoing=True,voted=True,treasury=True)
        check('OUTGOING_ELECTED','2000',outgoing=True,voted=True)
        check('OUTGOING_FOREIGN','2000',outgoing=True,treasury=True,currency='USD')
        distributed=check('OUTGOING_HIGH','2000',outgoing=True,voted=True,treasury=True,distributed=True)
        self.assertEqual(distributed['steps'][0]['id'],'BUDGET_ALLOCATION_APPROVAL')
        doc['manual_separation']=True
        self.assertTrue(any('blockiert' in s for s in check('INCOMING_LOW','1',sole=True)['warnings']))
        self.assertIsNone(self.client.get(BASE).json()['draft'])


class ExecutionTests(TestCase):
    distribution = test_budget_distribution.BudgetDistributionTests.distribution
    make_distributed = test_budget_distribution.BudgetDistributionTests.make

    PROCESS_POLICY = 3
    setUpClass = classmethod(FLOW.setUpClass.__func__)
    tearDownClass = classmethod(FLOW.tearDownClass.__func__)
    setUp, headers, make_invoice, execute, actions = FLOW.setUp, FLOW.headers, FLOW.make_invoice, FLOW.execute, FLOW.actions

    def command(self,id,username='member',endpoint='execute',**body):
        with database.SessionLocal() as db:
            inv = db.get(Invoice,id)
            step = rules.current_step(db,id)
            command = dict(expected_invoice_version=inv.version,expected_step_id=step.step_id,expected_step_position=step.step_position,**body)
        return self.client.post(f'/api/v1/workflows/invoice/{id}/'+endpoint,headers=self.headers(username,None),json=command)

    def controlling(self):
        from models.organizational_unit import OrganizationalUnit
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 2).parent_id = 3
            db.get(OrganizationalUnit, 2).name = 'Controlling'
            db.get(OrganizationalUnit, 3).name = 'Ausschuss'
            db.query(UserOrgUnit).filter_by(user_id=4).one().responsible = True
            db.commit()

    def test_unit_only_for_current_approval_and_never_for_editing(self):
        self.controlling()
        configure(plan(relations=[], approvers=[2], position=1))
        id = self.make_invoice()
        url = f'/api/v1/invoices/{id}'
        headers = self.headers('outsider')
        self.assertEqual(self.client.get(url, headers=headers).status_code, 403)
        self.assertEqual(self.command(id).status_code, 200)
        result = self.client.get(url, headers=headers)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.client.put(url, headers=headers, json={'description':'Change'}).status_code,403)
        tasks = self.client.get('/api/v1/workspace', headers=headers).json()['tasks']['items']
        self.assertIn(id, [t['id'] for t in tasks])
        rows=self.client.get(f'/api/v1/workflows/invoice/{id}',headers=headers).json()
        self.assertTrue(rows[0]['temporary_review_access'])
        self.assertEqual(self.command(id).status_code,403)
        result = self.command(id, 'outsider')
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(self.client.get(url, headers=headers).status_code, 403)
        self.assertEqual(self.command(id, 'treasurer').status_code, 200)

    def test_info_only_at_its_position_and_membership_rechecked(self):
        from models.notifications import NotificationEvent
        from core.notification_recipients import Recipient
        from processes.units import information_text
        self.controlling()
        doc = plan(relations=[], approvers=[2], inform=True, position=1, minimum='100')
        configure(doc)
        id = self.make_invoice()
        with database.SessionLocal() as db:
            self.assertFalse(db.query(NotificationEvent).filter_by(kind='process_info').count())
            self.assertTrue(simulate(db,Preview(document=doc,amount='100',currency='EUR'))['steps'][1]['inform'])
            self.assertEqual(len(simulate(db,Preview(document=doc,amount='99.99',currency='EUR'))['steps']),2)
        self.assertEqual(self.command(id).status_code,200)
        with database.SessionLocal() as db:
            mail = db.query(NotificationEvent).filter_by(kind='process_info').one()
            self.assertEqual(mail.recipient, 'outsider@example.org')
            person = Recipient(4, mail.recipient, set(), {2})
            invoice = db.get(Invoice,id)
            self.assertIn('Keine Zustimmung', information_text(db,invoice,mail,person))
            from workflows.notification_dispatch import dispatch_events
            from workflows.notification_batch import DigestValidator
            from core.config import settings
            now = datetime.now()
            with patch.object(settings, 'MAIL_ENABLED', True):
                self.assertEqual(dispatch_events(db,[person],now,{}),1)
            db.flush()
            snapshot = db.get(MailOutbox,mail.mail_id)
            checker = DigestValidator(db,[person],now)
            self.assertTrue(checker.current(snapshot))
            db.query(UserOrgUnit).filter_by(user_id=4).one().responsible = False
            db.flush()
            self.assertFalse(checker.current(snapshot))
            self.assertIsNone(information_text(db,invoice,mail,person))
            self.assertEqual(rules.current_step(db,id).step_id,'MARK_AS_PAID')
        self.assertEqual(self.client.get(f'/api/v1/invoices/{id}',headers=self.headers('outsider')).status_code,403)

    def queue_information(self, *, temporary=False):
        from core.config import settings
        from core.notification_recipients import recipients
        from models.notifications import NotificationEvent
        from workflows.notification_batch import NotificationBatch
        from workflows.notification_dispatch import dispatch_events

        self.controlling()
        if temporary:
            with database.SessionLocal() as db:
                assignment = db.query(UserOrgUnit).filter_by(user_id=4).one()
                assignment.valid_from, assignment.valid_until = date(2026, 12, 1), date(2026, 12, 31)
                db.commit()
        configure(plan(relations=[], approvers=[2], inform=True))
        invoice_id = self.make_invoice()
        self.enterContext(patch.object(settings, 'MAIL_ENABLED', True))
        self.enterContext(patch('app.mail_worker.SessionLocal', database.SessionLocal))
        self.enterContext(patch('core.notification_recipients.keycloak_directory',
                                return_value=[({'id': 'outsider'}, set())]))
        with database.SessionLocal(autoflush=False) as db:
            people = recipients(db)
            now = datetime.now()
            batch = NotificationBatch(db, people, {}, now)
            self.assertEqual(dispatch_events(db, people, now, {}, batch=batch), 1)
            batch.flush()
            event = db.query(NotificationEvent).filter_by(invoice_id=invoice_id, kind='process_info').one()
            mail = db.get(MailOutbox, event.mail_id)
            self.assertEqual(mail.purpose, 'notification.process_info')
            self.assertEqual(mail.recipients, ['outsider@example.org'])
            self.assertEqual(mail.state, 'queued')
            mail_id = mail.id
            db.commit()
        return mail_id

    def test_information_worker_checks_responsibility_before_sending(self):
        from app.mail_worker import deliver_one
        from models.notifications import NotificationEvent
        mail_id = self.queue_information()
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=4).one().responsible = False
            db.commit()
        delivered = []
        self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
        self.assertEqual(len(delivered), 0)
        with database.SessionLocal() as db:
            mail = db.get(MailOutbox, mail_id)
            self.assertEqual((mail.state, mail.attempt_count), ('cancelled', 0))
            event = db.query(NotificationEvent).filter_by(kind='process_info').one()
            self.assertIsNone(event.mail_id)
            self.assertIsNone(event.processed_at)

    def test_information_worker_checks_end_of_temporary_responsibility(self):
        from app.mail_worker import deliver_one
        with patch('core.budget_year.today', return_value=date(2026, 12, 31)):
            mail_id = self.queue_information(temporary=True)
        delivered = []
        with patch('core.budget_year.today', return_value=date(2027, 1, 1)):
            self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
        self.assertEqual(len(delivered), 0)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(MailOutbox, mail_id).state, 'cancelled')

    def test_information_worker_waits_for_directory(self):
        from app.mail_worker import deliver_one
        mail_id = self.queue_information()
        delivered = []
        with patch('core.notification_recipients.keycloak_directory', side_effect=TimeoutError):
            self.assertFalse(deliver_one(lambda *args: delivered.append(args)))
        with database.SessionLocal() as db:
            mail = db.get(MailOutbox, mail_id)
            self.assertEqual((mail.state, mail.attempt_count), ('queued', 0))
        self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
        self.assertEqual(len(delivered), 1)

    def test_information_worker_preserves_limited_content_for_responsible_recipient(self):
        from app.mail_worker import deliver_one
        from email import policy
        from email.parser import BytesParser
        self.queue_information()
        delivered = []
        self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0][1], ['outsider@example.org'])
        message = BytesParser(policy=policy.default).parsebytes(delivered[0][2])
        for part in ('plain', 'html'):
            body = message.get_body((part,)).get_content()
            self.assertIn('SYNTHETIC-', body)
            self.assertIn('100.00 EUR', body)
            self.assertIn('Nur zur Information', body)
            self.assertNotIn('Synthetic only', body)
            self.assertNotIn('/rechnungen/', body)
        self.assertFalse(list(message.iter_attachments()))

    def queue_information_retry(self):
        from app.mail_worker import deliver_one
        from unittest.mock import Mock
        mail_id = self.queue_information()
        self.assertTrue(deliver_one(Mock(side_effect=TimeoutError)))
        with database.SessionLocal() as db:
            mail = db.get(MailOutbox, mail_id)
            self.assertEqual((mail.state, mail.attempt_count), ('uncertain', 1))
            retry = dict(attempt_id=mail.attempt_id, action='retry', reason='Extern geprüft und nicht zugestellt',
                         confirmed_external_check=True)
            db.commit()
        result = self.client.post(f'/api/v1/mail-outbox/{mail_id}/resolve', headers=self.headers('treasurer'), json=retry)
        self.assertEqual(result.status_code, 200, result.text)
        return mail_id

    def test_information_worker_allows_authorized_manual_retry(self):
        from app.mail_worker import deliver_one
        mail_id = self.queue_information_retry()
        delivered = []
        self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
        self.assertEqual(len(delivered), 1)
        with database.SessionLocal() as db:
            mail = db.get(MailOutbox, mail_id)
            self.assertEqual((mail.state, mail.attempt_count), ('sent', 2))

    def test_information_worker_rechecks_manual_retry_without_replaying_events(self):
        from app.mail_worker import deliver_one
        from models.notifications import NotificationEvent
        mail_id = self.queue_information_retry()
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=4).one().responsible = False
            db.commit()
        delivered = []
        self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
        self.assertEqual(len(delivered), 0)
        with database.SessionLocal() as db:
            mail = db.get(MailOutbox, mail_id)
            self.assertEqual((mail.state, mail.attempt_count), ('cancelled', 1))
            event = db.query(NotificationEvent).filter_by(kind='process_info').one()
            self.assertEqual(event.mail_id, mail_id)
            self.assertIsNotNone(event.processed_at)

    def test_dynamic_root_and_explicit_units_all(self):
        self.controlling()
        self.assertEqual(self.client.get('/api/v1/users/me/access',headers=self.headers()).json()['board_name'],'Ausschuss')
        doc = plan(relations=[], approvers=[2], board=True, mode='all')
        configure(doc)
        id = self.make_invoice()
        with database.SessionLocal() as db:
            preview=simulate(db,Preview(document=doc,amount='100',currency='EUR',budgets=[1]))
            self.assertEqual([s['responsible'] for s in preview['steps'][:2]],['Controlling','Ausschuss'])
        self.assertEqual(self.command(id, 'admin').status_code,403)
        self.assertEqual(self.command(id, 'outsider').status_code,200)
        self.assertEqual(self.command(id, 'admin').status_code,200)

    def test_custom_boundaries_and_no_outgoing_limits(self):
        self.controlling()
        item = dict(id=REVIEW,outgoing=False,unit=2,amount='1000.00',inclusive=False,inform=False)
        doc = dict(plan(None), disabled_limits=['outgoing_info','outgoing_approval','incoming_info'],
                   amount_rules=[item,dict(item,id='REVIEW_abcdef0123456789',inclusive=True,inform=True)])
        configure(doc)
        with database.SessionLocal() as db:
            for amount,count in [('999.99',0),('1000',1),('1000.01',2)]:
                result=simulate(db,Preview(document=doc,amount=amount,currency='EUR'))
                self.assertEqual(len([s for s in result['steps'] if s['id'].startswith('REVIEW_')]),count)
                self.assertFalse(result['information'])
            case=simulate(db,Preview(document=doc,amount='2000000',currency='EUR',outgoing=True))
            self.assertEqual(case['branch'],'OUTGOING_DIRECT')
            self.assertFalse(case['information'])
            self.assertNotIn('Infinity',str(case))
        id=self.make_invoice('1000.01')
        self.assertEqual(self.command(id).status_code,200)
        self.assertEqual(self.command(id,'admin').status_code,200)
        self.assertEqual(self.command(id,'treasurer').status_code,403)
        self.assertEqual(self.command(id,'outsider').status_code,200)
        self.assertEqual(self.command(id,'treasurer').status_code,200)

    def test_removed_information_limit_does_not_constrain_new_approval_limit(self):
        doc = dict(plan(None), disabled_limits=['outgoing_info'], outgoing_thresholds=fixtures.limits('500','100'))
        configure(doc)
        with database.SessionLocal() as db:
            for amount,branch in [('100','OUTGOING_DIRECT'),('100.01','OUTGOING_HIGH')]:
                self.assertEqual(simulate(db,Preview(document=doc,amount=amount,currency='EUR',outgoing=True))['branch'],branch)

    def test_monitoring_uses_open_amounts_and_euro_only(self):
        from models.budget import Budget
        self.controlling()
        doc = plan(None)
        with database.SessionLocal() as db:
            b = db.get(Budget,1)
            b.total_amount,b.remaining_amount = 100,70
            db.flush()
            def special(amount='80', **kwargs):
                result=simulate(db,Preview(document=doc,amount=amount,currency=kwargs.pop('currency','EUR'),budgets=[1],**kwargs))
                return [s for s in result['steps'] if s.get('special')]
            self.assertFalse(special('79.99'))
            self.assertEqual(special()[0]['responsible'],'Ausschuss')
            self.assertFalse(special(currency='USD'))
            self.assertFalse(special(outgoing=True))
            b.monitoring_enabled=False
            self.assertFalse(special('1000000'))
            b.plan_status='provisional'
            self.assertTrue(special('1'))

    def test_payment_next_year_preserves_captured_budget_and_review_evidence(self):
        configure(plan(budgets=[1], per_budget=True))
        id = self.make_invoice()
        self.assertEqual(self.command(id).status_code,200)
        self.assertEqual(self.command(id).status_code,200)
        with patch('core.budget_year.today',return_value=date(2027,1,3)):
            response=self.command(id,'treasurer',payment_date='2027-01-03')
            self.assertEqual(response.status_code,200,response.text)
        with database.SessionLocal() as db:
            invoice=db.get(Invoice,id)
            self.assertNotEqual(invoice.budget_id,1)
            self.assertEqual(invoice.process_context['posted'],{'1':invoice.budget_id})
            store.invoice_version(db,invoice)
            self.assertIn(REVIEW+'_B1',[step.step_id for step in invoice.workflows])
            invoice.budget_id=2
            with self.assertRaises(HTTPException):
                store.invoice_version(db,invoice)

    def test_rollover_follows_links_only_and_freezes_at_capture(self):
        from models.budget import Budget
        from core.budget_year import successor
        doc = plan(budgets=[1])
        configure(doc)
        with database.SessionLocal() as db:
            first = db.get(Budget,1)
            second,_ = successor(db,first,2027,'released')
            third,_ = successor(db,second,2028,'released')
            third.name='Neuer Name'
            db.get(Budget,2).name=first.name
            db.flush()
            def steps(bid):
                return simulate(db,Preview(document=doc,amount='20',currency='EUR',budgets=[bid]))['steps']
            self.assertEqual(steps(third.id)[0]['id'],REVIEW)
            self.assertEqual(steps(2)[0]['id'],'BUDGET_APPROVAL')
            frozen=rules.budget_context(db,[third])
            third.previous_budget_id=None
            self.assertEqual(rules.targets(type('I',(),dict(process_context=frozen)),dict(budgets=[1])),[None])
            self.assertEqual(steps(third.id)[0]['id'],'BUDGET_APPROVAL')

    def test_two_people_checklist_and_proof_tampering(self):
        configure(plan(roles=[2],mode='two',minimum='100',maximum='100',units=[1],checklist=['Beleg','Leistung'],comment_required=True))
        id = self.make_invoice()
        evidence = dict(comment='Geprüft',review_items=['Beleg','Leistung'])
        self.assertEqual(self.command(id).status_code,422)
        self.assertEqual(self.command(id,comment='prüfen',review_items=['Beleg']).status_code,422)
        self.assertEqual(self.command(id,**evidence).status_code,200)
        self.assertEqual(self.command(id,**evidence).status_code,403)
        self.assertFalse(self.actions(id,'member')['decline'])
        self.assertEqual(self.command(id,'treasurer',**evidence).status_code,200)
        self.assertEqual(self.command(id).status_code,200)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice,id)
            store.invoice_version(db,invoice)
            first = db.query(Workflows).filter_by(invoice_id=id,step_position=1).one()
            first.review_evidence = {'items':['Beleg']}
            db.flush()
            with self.assertRaises(HTTPException):
                store.invoice_version(db,invoice)
        for amount in ['99.99','100.01']:
            with database.SessionLocal() as db:
                self.assertEqual(rules.current_step(db,self.make_invoice(amount)).step_id,'BUDGET_APPROVAL')

    def test_all_stations_and_prior_reviewers(self):
        configure(plan(roles=[2],mode='all',exclude_previous=True))
        id = self.make_invoice()
        self.assertEqual(self.command(id).status_code,403)
        self.assertEqual(self.command(id,'treasurer').status_code,200)
        self.assertEqual(self.command(id).status_code,200)
        self.assertEqual(self.command(id).status_code,200)
        self.assertEqual(self.command(id,'treasurer').status_code,200)

    def test_question_response_and_withdrawal_never_approve(self):
        configure(plan(roles=[2],relations=[],clarification=True,exclude_creator=True))
        id = self.make_invoice()
        def message(actor,kind):
            return self.command(id,actor,'review-message',kind=kind,comment='Prüfung der Unterlagen')
        self.assertEqual(message('member','ask').status_code,403)
        self.assertEqual(message('treasurer','ask').status_code,200)
        self.assertEqual(self.command(id,'treasurer').status_code,403)
        self.assertEqual(message('treasurer','reply').status_code,403)
        self.assertEqual(message('treasurer','withdraw').status_code,200)
        self.assertEqual(message('treasurer','ask').status_code,200)
        self.assertEqual(message('member','reply').status_code,200)
        self.assertEqual(message('member','reply').status_code,403)
        self.assertEqual(self.command(id,'treasurer').status_code,200)
        with database.SessionLocal() as db:
            self.assertEqual(rules.current_step(db,id).step_id,'BUDGET_APPROVAL')
            r = db.query(Workflows).filter_by(invoice_id=id,step_position=1).one()
            self.assertEqual(len(r.review_evidence['exchange']),4)

    def test_frozen_plan_and_preview_agree_per_budget(self):
        doc = plan('INCOMING_MEDIUM',per_budget=True,budgets=[1],minimum='750')
        configure(doc)
        id = self.make_invoice('750')
        with database.SessionLocal() as db:
            result = simulate(db,Preview(document=doc,budgets=[1],amount='750',currency='EUR'))
            invoice=db.get(Invoice,id)
            self.assertEqual(result['branch'],invoice.process_branch)
            self.assertEqual([s['id'] for s in result['steps']],[s.step_id for s in sorted(invoice.workflows,key=lambda step:step.step_position)])
            self.assertEqual(result['steps'][0]['id'],REVIEW+'_B1')
        configure(plan(None))
        self.assertEqual(self.command(id).status_code,200)
        self.assertEqual(self.command(id).status_code,200)

    def test_per_budget_and_multiple_approvals_use_actual_share_owner(self):
        test_budget_distribution.BudgetDistributionTests.setUp(self)
        configure(dict(plan(per_budget=True),incoming_required_fields=[]))
        id=self.make_distributed()
        with database.SessionLocal() as db:
            rows=db.query(Workflows).filter_by(invoice_id=id).order_by(Workflows.step_position).all()
            self.assertEqual([s.step_id for s in rows[:2]],[REVIEW+'_B1', REVIEW+'_B2'])
        self.assertEqual(self.command(id).status_code,200)
        self.assertEqual(self.command(id).status_code,403)
        self.assertEqual(self.command(id,'outsider').status_code,200)
        self.assertEqual(self.command(id).status_code,200)
        self.assertEqual(self.command(id,'outsider').status_code,200)
        self.assertEqual(self.command(id,'treasurer').status_code,200)

    def test_stricter_outgoing_roles_and_direction_limits(self):
        configure(dict(plan(None),treasury_limit=True,elected_limit=True,outgoing_thresholds=fixtures.limits('100','200')))
        id = self.make_invoice('200.01',outgoing=True,treasury=True)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice,id).process_branch,'OUTGOING_TREASURY')
            self.assertEqual(rules.current_step(db,id).step_id,'LEAD_APPROVAL')
        self.assertEqual(self.execute(id,'treasurer').status_code,403)
        self.assertEqual(self.execute(id,'admin',roles=[]).status_code,200)
        self.assertEqual(self.execute(id,'member').status_code,403)
        self.assertEqual(self.execute(id,'treasurer').status_code,200)
        for amount,out,expected in [('200',True,'OUTGOING_DIRECT'),('200.01',True,'OUTGOING_HIGH'),('200.01',False,'INCOMING_LOW')]:
            id=self.make_invoice(amount,outgoing=out)
            with database.SessionLocal() as db:
                self.assertEqual(db.get(Invoice,id).process_branch,expected)

    def test_legacy_correct_branch_and_no_ambiguous_elevated_route(self):
        for amount,cur,out,expected in [('750','EUR',False,'INCOMING_MEDIUM'),('750','USD',False,'INCOMING_FOREIGN'),
                                       ('100','EUR',True,'OUTGOING_DIRECT'),('1001','EUR',True,'OUTGOING_HIGH')]:
            id=self.make_invoice(amount,cur,outgoing=out)
            with database.SessionLocal() as db:
                invoice=db.get(Invoice,id)
                version=invoice.process_version
                invoice.process_version_id=invoice.process_branch=None
                for s in invoice.workflows:
                    old=s.auth_rules
                    s.auth_rules={legacy.RELATION_RULES[r]:True for r in old['relations']}
                    if old['role_ids']: s.auth_rules={**s.auth_rules,'is_treasurer':True}
                db.flush()
                self.assertEqual(legacy.match(db,invoice,version.document)[0]['key'],expected)
                invoice.process_branch='OUTGOING_TREASURY'
                self.assertIsNone(legacy.match(db,invoice,version.document))
                invoice.process_branch=None
                legacy.adopt(db,version,[id],3)
                self.assertEqual(invoice.process_branch,expected)

    def test_historical_review_after_reminder_can_run_before_mail(self):
        doc=plan('OUTGOING_DIRECT',position=2)
        doc['policy_version']=3
        del doc['branches'][4]['steps'][2]['review']
        with patch('processes.rules.check_positions'):
            configure(doc)
        id=self.make_invoice(outgoing=True)
        self.assertEqual(self.command(id).status_code,200)
        with database.SessionLocal() as db:
            db.query(MailOutbox).filter_by(invoice_id=id).update({'state':'sent'})
            db.commit()
            self.assertEqual(rules.current_step(db,id).step_id,REVIEW)
            self.assertFalse(payment_permission(db,db.get(Invoice,id),2)[0])
        projected=self.client.get(f'/api/v1/workflows/invoice/{id}',headers=self.headers('member',None)).json()
        first=next(s for s in projected if not s['completed'])
        self.assertEqual((first['step_id'],first['step_position'],first['execution_order']),(REVIEW,3,2))
        self.assertEqual(self.command(id).status_code,200)
        with database.SessionLocal() as db:
            self.assertEqual(rules.current_step(db,id).step_id,'REMINDER_1_SENT')
            self.assertTrue(payment_permission(db,db.get(Invoice,id),2)[0])
            self.assertFalse(db.query(MailOutbox).filter_by(invoice_id=id,purpose='REMINDER_1_SENT').count())

    def test_conditional_requirements_and_payment_method_change(self):
        doc=dict(plan(None),incoming_required_fields=[],conditional_fields=[dict(payment_method='transfer',kind='invoice',fields=['iban'])])
        configure(doc)
        id=self.make_invoice()
        with database.SessionLocal() as db:
            inv=db.get(Invoice,id)
            self.assertIn('iban',incoming_policy.policy(db,inv)['required_fields'])
            inv.payment_method='direct_debit'
            self.assertNotIn('iban',incoming_policy.policy(db,inv)['required_fields'])
            db.commit()
            revision=inv.version
        response=self.client.put(f'/api/v1/workflows/invoice/{id}/payment-method',
            headers={**self.headers('treasurer',None),'If-Match':str(revision)},json={'payment_method':'transfer'})
        self.assertEqual(response.status_code,422,response.text)
        self.assertIn('iban',response.text)

    def test_deadlines_weekends_and_no_automatic_customer_mail(self):
        configure(dict(plan(None),first_reminder_days=2,second_reminder_days=5))
        id=self.make_invoice(outgoing=True)
        self.assertEqual(self.execute(id).status_code,200)
        with database.SessionLocal() as db:
            db.query(MailOutbox).update({'state':'sent'})
            db.commit()
        with patch('core.budget_year.today',return_value=date(2026,11,21)):
            self.assertEqual(self.execute(id,'treasurer').status_code,409)
            self.assertEqual(self.actions(id)['reminder_available_from'],'2026-11-22')
        with patch('core.budget_year.today',return_value=date(2026,11,22)):
            self.assertEqual(self.execute(id,'treasurer').status_code,200)
        with database.SessionLocal() as db:
            db.query(MailOutbox).update({'state':'sent'})
            db.commit()
        with database.SessionLocal() as db:
            first=db.query(Workflows).filter_by(invoice_id=id,step_id='REMINDER_1_SENT').one()
            first.completed_at=datetime(2026,11,22,12)
            db.commit()
        with patch('core.budget_year.today',return_value=date(2026,11,26)):
            self.assertEqual(self.execute(id,'treasurer').status_code,409)
        with patch('core.budget_year.today',return_value=date(2026,11,27)):
            self.assertEqual(self.execute(id,'treasurer').status_code,200)
        friday=datetime(2026,12,18,14)
        task=Task(Invoice(is_outgoing=False),Workflows(step_id=REVIEW,auth_rules={'review':{'reminder_days':2,'escalation_days':1}}),'test',friday,friday)
        self.assertEqual(task.reminder_at(),datetime(2026,12,22,14))
        self.assertEqual(task.escalation_at(),datetime(2026,12,23,14))

    def test_temporary_assignment_only_in_inclusive_window(self):
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=4,org_unit_id=1,responsible=True,valid_from=date(2026,12,17),valid_until=date(2026,12,18)))
            db.flush()
            for day,expected in [(16,False),(17,True),(18,True),(19,False)]:
                with patch('core.budget_year.today',return_value=date(2026,12,day)):
                    self.assertEqual(org_memberships.responsible_in(db,4,[1]),expected)

    def test_temporary_assignment_api_rejects_reversed_period_or_escalation(self):
        path='/api/v1/org-units/1/add-users'
        entry=dict(user_id=4,responsible=True,valid_from='2026-12-30',valid_until='2026-12-31')
        def post(data,role='admin'):
            return self.client.post(path,headers=self.headers('admin',[role]),json={'assignments':[data]})
        self.assertEqual(post(entry,'org_editor').status_code,403)
        self.assertEqual(post(dict(entry,valid_until='2026-12-28')).status_code,422)
        self.assertEqual(post(dict(entry,responsible=False)).status_code,422)
        self.assertEqual(post(entry).status_code,200)
        self.assertEqual(post(dict(user_id=4,responsible=True)).status_code,409)
        id=self.make_invoice()
        self.assertTrue(self.actions(id,'outsider')['action'])
        with patch('core.budget_year.today',return_value=date(2027,1,1)):
            self.assertIn(self.command(id,'outsider').status_code,[403,404])

    def test_highest_elected_body_and_direct_staffing_preview(self):
        from models.organizational_unit import OrganizationalUnit
        doc=plan(None)
        configure(doc)
        with database.SessionLocal() as db:
            unit=db.get(OrganizationalUnit,1)
            unit.voted=True
            unit.parent_id=None
            db.commit()
        id=self.make_invoice('1500')
        with database.SessionLocal() as db:
            result=simulate(db,Preview(document=doc,budgets=[1],amount='1500',currency='EUR'))
            self.assertFalse(result['information'])
            self.assertTrue(result['staffing'])
            self.assertEqual([s['id'] for s in result['steps']],['BUDGET_APPROVAL','MARK_AS_PAID'])
            self.assertTrue(db.get(Invoice,id).top_level_approval)

    def test_foreign_currency_condition_and_independent_creator(self):
        configure(plan('INCOMING_FOREIGN',currency='USD',minimum='90',roles=[2],exclude_creator=True))
        for currency in ['JPY','USD']:
            id=self.make_invoice('100',currency)
            with database.SessionLocal() as db:
                self.assertEqual(rules.current_step(db,id).step_id,REVIEW if currency=='USD' else 'BUDGET_APPROVAL')
            if currency=='USD':
                self.assertEqual(self.command(id).status_code,403)
                self.assertEqual(self.command(id,'treasurer').status_code,200)

    def test_bank_switch_and_manual_independence_are_distinct(self):
        test_review_improvements.TreasuryReviewTests.setUp(self)
        for bank,manual,expected in [(False,False,200),(True,True,403),(True,False,200),(False,True,403)]:
            configure(dict(plan(None),manual_separation=manual,bank_statement_closure=bank))
            id=self.make_invoice()
            self.assertEqual(self.execute(id,'treasurer').status_code,200)
            self.assertEqual(self.execute(id,'admin',roles=[]).status_code,200)
            self.assertEqual(self.execute(id,'treasurer').status_code,expected)


del ADMIN, FLOW
