"""SCIM groups grant live organizational scope, never copied user assignments."""
from types import SimpleNamespace
from unittest import TestCase
from uuid import uuid4

import test_scim
from core.access import assigned_org_ids, responsible_org_ids
from core.org_memberships import responsible_in, responsible_users
from models.identity import AppConfiguration, UserIdentity
from models.organizational_unit import OrganizationalUnit
from models.provisioning import ScimGroup, ScimUser, SecurityEvent
from models.user import User
from models.user_org_unit import UserOrgUnit
from workflows.action_validaton_utils import ActionValidationUtils
from workflows.notifications import leadership_users

ROOT = '/api/v1/org-units'


class OrgGroupTests(TestCase):
    setUpClass = classmethod(test_scim.ScimTests.setUpClass.__func__)
    local_session = test_scim.ScimTests.local_session
    admin_request = test_scim.ScimTests.admin_request
    user = test_scim.ScimTests.user
    group = test_scim.ScimTests.group
    patch = test_scim.ScimTests.patch
    session_cookie = test_scim.ScimTests.session_cookie

    def setUp(self):
        test_scim.ScimTests.setUp(self)
        with self.sessions() as db:
            db.add(OrganizationalUnit(id=1, name='Bereitschaft', voted=True))
            db.flush()
            db.add_all([OrganizationalUnit(id=2, name='Ausbildung', parent_id=1),
                        OrganizationalUnit(id=3, name='Jugend')])
            db.commit()
        self.member = self.user(emails=[{'value': 'member@example.org', 'primary': True}])
        self.team = self.group([self.member], displayName='Bereitschaftsleitung')
        with self.sessions() as db:
            identity = db.get(UserIdentity, db.get(ScimUser, self.member['id']).identity_id)
            self.member_id = identity.user_id

    def assign(self, *, responsible=True, group_id=None):
        return self.client.put(ROOT + '/1/group-assignments', headers=self.origin,
            json={'group_id': group_id or self.team['id'], 'responsible': responsible})

    def test_assignment_search_scope_and_workflow_roles(self):
        choices = self.client.get(ROOT + '/assignment-groups/available?search=leitung')
        self.assertEqual(choices.status_code, 200, choices.text)
        self.assertEqual([row['id'] for row in choices.json()], [self.team['id']])
        self.assertEqual(self.assign().status_code, 200)
        listing = self.client.get(ROOT + '/1/group-assignments').json()
        self.assertEqual(listing[0]['member_count'], 1)
        self.assertTrue(listing[0]['active'])
        self.assertEqual(listing[0]['members'], [{
            'id': self.member['id'], 'user_id': self.member_id, 'name': 'Synthetic Member',
            'username': self.member['userName'], 'active': True,
        }])
        with self.sessions() as db:
            self.assertEqual(assigned_org_ids(db, self.member_id), [1, 2])
            self.assertEqual(responsible_org_ids(db, self.member_id), {1, 2})
            invoice = SimpleNamespace(budget_id=1, process_version_id=None)
            validator = ActionValidationUtils(db, self.member_id, invoice, None, False)
            validator._budget = SimpleNamespace(org_unit_id=2)
            self.assertTrue(validator.is_responsible_in_budget_org_unit())
            self.assertTrue(validator.is_responsible_in_voted_org_unit())
            self.assertFalse(responsible_in(db, self.member_id, [3]))
            self.assertEqual(db.query(UserOrgUnit).filter_by(user_id=self.member_id).count(), 0)
        response = self.client.get('/api/v1/auth/session', headers={'Cookie': self.session_cookie(self.member)})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['access']['finance_org_ids'], [1, 2])
        self.assertIn('budget.book', response.json()['access']['permissions'])

    def test_scim_removal_revokes_group_scope_without_removing_direct_assignment(self):
        self.assign()
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=self.member_id, org_unit_id=3, responsible=False))
            db.commit()
        result = self.patch('Groups', self.team['id'], [{'op': 'remove', 'path': f'members[value eq "{self.member["id"]}"]'}])
        self.assertEqual(result.status_code, 200, result.text)
        listing = self.client.get(ROOT + '/1/group-assignments').json()[0]
        self.assertEqual(listing['members'], [])
        self.assertEqual(listing['member_count'], 0)
        with self.sessions() as db:
            self.assertEqual(assigned_org_ids(db, self.member_id), [3])
            self.assertEqual(responsible_org_ids(db, self.member_id), set())
        added = self.patch('Groups', self.team['id'], [{'op': 'add', 'path': 'members', 'value': [{'value': self.member['id']}]}])
        self.assertEqual(added.status_code, 200, added.text)
        with self.sessions() as db:
            self.assertEqual(assigned_org_ids(db, self.member_id), [1, 2, 3])

    def test_deactivation_and_group_deletion_revoke_live_access(self):
        self.assign()
        result = self.patch('Users', self.member['id'], [{'op': 'replace', 'path': 'active', 'value': False}])
        self.assertEqual(result.status_code, 200, result.text)
        listing = self.client.get(ROOT + '/1/group-assignments').json()[0]
        self.assertEqual(listing['member_count'], 0)
        self.assertEqual(len(listing['members']), 1)
        self.assertFalse(listing['members'][0]['active'])
        with self.sessions() as db:
            self.assertEqual(assigned_org_ids(db, self.member_id), [])
            self.assertEqual(responsible_users(db, 1), [])
        self.patch('Users', self.member['id'], [{'op': 'replace', 'path': 'active', 'value': True}])
        deleted = self.client.delete(test_scim.ROOT + '/Groups/' + self.team['id'], headers=self.scim_headers)
        self.assertEqual(deleted.status_code, 204)
        listing = self.client.get(ROOT + '/1/group-assignments').json()
        self.assertFalse(listing[0]['active'])
        self.assertEqual(listing[0]['member_count'], 0)
        self.assertEqual(listing[0]['members'], [])
        self.assertEqual(self.assign().status_code, 422)
        with self.sessions() as db:
            self.assertEqual(assigned_org_ids(db, self.member_id), [])

    def test_group_members_keep_suspended_accounts_visible_without_counting_them_as_active(self):
        self.assign()
        second = self.user(name={'givenName': 'Anna', 'familyName': 'Beispiel'})
        self.patch('Groups', self.team['id'], [
            {'op': 'add', 'path': 'members', 'value': [{'value': second['id']}]},
        ])
        with self.sessions() as db:
            db.get(User, self.member_id).is_active = False
            db.commit()
        listing = self.client.get(ROOT + '/1/group-assignments').json()[0]
        self.assertEqual(listing['member_count'], 1)
        self.assertEqual([(m['id'], m['active']) for m in listing['members']], [
            (second['id'], True), (self.member['id'], False),
        ])

    def test_responsibility_toggle_and_duplicate_members_deduplicate_recipients(self):
        self.assign()
        other = self.group([self.member])
        self.assign(group_id=other['id'])
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=self.member_id, org_unit_id=1, responsible=True))
            db.commit()
            invoice = SimpleNamespace(budget=SimpleNamespace(org_unit=db.get(OrganizationalUnit, 2)))
            self.assertEqual([u.id for u in leadership_users(db, invoice)], [self.member_id])
            db.query(UserOrgUnit).delete(); db.commit()
        self.assign(responsible=False)
        self.assign(group_id=other['id'], responsible=False)
        with self.sessions() as db:
            self.assertEqual(assigned_org_ids(db, self.member_id), [1])
            self.assertEqual(responsible_org_ids(db, self.member_id), set())

    def test_provider_switch_disables_group_assignments(self):
        from api.org_units import group_assignments
        self.assign()
        with self.sessions() as db:
            config = db.get(AppConfiguration, 1)
            original = config.active_provider
            config.active_provider = {**original, 'key': 'another-tenant'}
            db.commit()
            self.assertEqual(assigned_org_ids(db, self.member_id), [])
            listing = group_assignments(1, db, [1])[0]
            self.assertFalse(listing['active'])
            self.assertEqual(listing['member_count'], 0)
            self.assertEqual(listing['members'], [])
            config.active_provider = original
            db.commit()
            self.assertEqual(assigned_org_ids(db, self.member_id), [1, 2])

    def test_only_admin_can_assign_and_readers_cannot_list_unrelated_assignments(self):
        self.assign()
        cookie = {'Cookie': self.session_cookie(self.member)}
        self.assertEqual(self.client.put(ROOT + '/1/group-assignments', headers={**cookie, **self.origin},
            json={'group_id': self.team['id'], 'responsible': True}).status_code, 403)
        self.assertEqual(self.client.delete(ROOT + '/1/group-assignments/' + self.team['id'], headers={**cookie, **self.origin}).status_code, 403)
        self.assertEqual(self.client.get(ROOT + '/assignment-groups/available', headers=cookie).status_code, 403)
        self.assertEqual(self.client.get(ROOT + '/1/group-assignments', headers=cookie).status_code, 200)
        self.assertEqual(self.client.get(ROOT + '/3/group-assignments', headers=cookie).status_code, 403)

    def test_assignment_validation_removal_and_audit(self):
        self.assertEqual(self.assign(group_id=str(uuid4())).status_code, 422)
        self.assertEqual(self.assign(group_id='not-a-uuid').status_code, 422)
        self.assign()
        self.assertEqual(self.client.delete(ROOT + '/1', headers=self.origin).status_code, 400)
        result = self.client.delete(ROOT + '/1/group-assignments/' + self.team['id'], headers=self.origin)
        self.assertEqual(result.status_code, 204)
        with self.sessions() as db:
            self.assertEqual(assigned_org_ids(db, self.member_id), [])
            actions = {r.action for r in db.query(SecurityEvent).all()}
            self.assertTrue({'organization.group_assigned', 'organization.group_removed'} <= actions)
