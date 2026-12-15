"""Recipient enumeration includes local/SCIM/provider roles without login sessions."""
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import HTTPException
import test_scim
from core.role_recipients import treasury_bcc, keycloak_treasurers
from models.identity import AppConfiguration, UserIdentity
from models.provisioning import ScimGroup, ScimUser
from models.user import User


class RoleRecipientsTests(TestCase):
    setUpClass = classmethod(test_scim.ScimTests.setUpClass.__func__)
    setUp = test_scim.ScimTests.setUp
    local_session = test_scim.ScimTests.local_session
    admin_request = test_scim.ScimTests.admin_request
    user = test_scim.ScimTests.user
    group = test_scim.ScimTests.group

    def test_local_and_multiple_scim_roles_are_combined_and_revocations_apply(self):
        local = self.user(emails=[{'value': 'local@example.org', 'primary': True}])
        grouped = self.user(emails=[{'value': 'group@example.org', 'primary': True}])
        groups = [self.group([local, grouped]), self.group([grouped])]
        with self.sessions() as db:
            identity = db.get(UserIdentity, db.get(ScimUser, local['id']).identity_id)
            identity.local_roles = ['treasurer']
            for group in groups:
                db.get(ScimGroup, group['id']).mapped_roles = ['treasurer']
            db.commit()
            self.assertEqual(set(treasury_bcc(db)), {'local@example.org', 'group@example.org'})
            self.assertEqual(len(treasury_bcc(db)), 2)
            for group in groups:
                db.get(ScimGroup, group['id']).mapped_roles = []
            db.commit()
            self.assertEqual(treasury_bcc(db), ['local@example.org'])
            identity.local_roles = []
            db.commit()
            with self.assertRaises(HTTPException) as error:
                treasury_bcc(db)
            self.assertEqual(error.exception.status_code, 422)

    def test_disabled_users_identities_and_other_provider_are_excluded(self):
        keep = self.user(emails=[{'value': 'keep@example.org', 'primary': True}])
        disabled = self.user(emails=[{'value': 'disabled@example.org', 'primary': True}])
        inactive = self.user(emails=[{'value': 'inactive@example.org', 'primary': True}])
        foreign = self.user(emails=[{'value': 'foreign@example.org', 'primary': True}])
        with self.sessions() as db:
            for item in [keep, disabled, inactive, foreign]:
                identity = db.get(UserIdentity, db.get(ScimUser, item['id']).identity_id)
                identity.local_roles = ['treasurer']
                if item == disabled:
                    db.get(User, identity.user_id).is_active = False
                if item == inactive:
                    identity.active = False
                if item == foreign:
                    identity.provider_key = 'old-provider'
            db.commit()
            self.assertEqual(treasury_bcc(db), ['keep@example.org'])

    def test_keycloak_uses_effective_client_roles_for_all_enabled_users(self):
        client = Mock()
        client.get_client_id.return_value = 'client-uuid'
        client.get_users.return_value = [
            {'id': 'treasury', 'enabled': True, 'email': 'treasury@example.org'},
            {'id': 'ordinary', 'enabled': True},
            {'id': 'disabled', 'enabled': False},
            {'id': 'service', 'enabled': True, 'serviceAccountClientId': 'sync'},
        ]
        client.get_composite_client_roles_of_user.side_effect = [[{'name': 'treasurer'}], []]
        with patch('keycloak_service.get_keycloak_admin_client', return_value=client):
            self.assertEqual(keycloak_treasurers(None, {'client_id': 'invoices'}), client.get_users.return_value[:1])
        self.assertEqual(client.get_composite_client_roles_of_user.call_args_list, [
            (('treasury', 'client-uuid'),), (('ordinary', 'client-uuid'),)])

    def test_keycloak_failure_cannot_return_partial_recipient_list(self):
        client = Mock()
        client.get_users.return_value = [{'id': 'one', 'enabled': True}, {'id': 'two', 'enabled': True}]
        client.get_composite_client_roles_of_user.side_effect = [[{'name': 'treasurer'}], RuntimeError('remote failure')]
        with patch('keycloak_service.get_keycloak_admin_client', return_value=client):
            with self.assertRaises(HTTPException) as error:
                keycloak_treasurers(None, {'client_id': 'invoices'})
        self.assertEqual(error.exception.status_code, 503)

    def test_missing_keycloak_client_read_permission_has_actionable_error(self):
        from keycloak.exceptions import KeycloakGetError
        client = Mock()
        client.get_client_id.side_effect = KeycloakGetError(response_code=403)
        with patch('keycloak_service.get_keycloak_admin_client', return_value=client):
            with self.assertRaises(HTTPException) as error:
                keycloak_treasurers(None, {'client_id': 'invoices'})
        self.assertIn('view-clients', error.exception.detail)

    def test_sender_and_treasury_copy_share_one_envelope_recipient(self):
        from workflows.mail import Mail
        mail = Mail('Synthetic')
        mail.add_address('to', 'recipient@example.org')
        mail.add_address('bcc', ['Treasurer@example.org', 'treasurer@example.org'])
        recipients, message = mail.build('sender@example.org')
        self.assertEqual(recipients, ['recipient@example.org', 'Treasurer@example.org'])
        self.assertNotIn(b'Treasurer@example.org', message)

    def test_keycloak_roles_combine_with_local_roles_but_respect_local_suspension(self):
        item = self.user(emails=[{'value': 'local@example.org', 'primary': True}])
        with self.sessions() as db:
            identity = db.get(UserIdentity, db.get(ScimUser, item['id']).identity_id)
            identity.local_roles = ['treasurer']
            config = db.get(AppConfiguration, 1)
            config.active_provider = {**config.active_provider, 'kind': 'keycloak'}
            db.commit()
            with patch('core.role_recipients.keycloak_treasurers', return_value=[
                {'id': identity.subject, 'email': 'remote@example.org'},
                {'id': 'never-logged-in', 'email': 'new@example.org'},
            ]):
                self.assertEqual(set(treasury_bcc(db)), {'local@example.org', 'new@example.org'})
                db.get(User, identity.user_id).is_active = False
                db.commit()
                self.assertEqual(treasury_bcc(db), ['new@example.org'])
