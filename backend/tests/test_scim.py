"""SCIM protocol and authorization contracts in an isolated database."""
import json
import unittest
from datetime import timedelta
from uuid import uuid4

from fastapi import Response

import test_identity
from core import oidc
from core.browser_sessions import create_session, utcnow
from core.scim_protocol import GROUP_SCHEMA, PATCH_SCHEMA, USER_SCHEMA
from core.secrets import secret_hash
from models.identity import AppConfiguration, UserIdentity
from models.provisioning import ScimCredential, ScimGroup, ScimMembership, ScimUser
from models.user import User

ROOT = "/api/v1/scim/v2"
ADMIN = "/api/v1/admin/provisioning"


class ScimTests(unittest.TestCase):
    local_session = test_identity.IdentityTests.local_session

    @classmethod
    def setUpClass(cls):
        test_identity.IdentityTests.setUpClass.__func__(cls)

    def setUp(self):
        test_identity.IdentityTests.setUp(self)
        self.provider = oidc.provider_from_input(oidc.ProviderInput(
            kind="microsoft", label="Synthetic tenant", tenant_id=str(uuid4()), client_id=str(uuid4()),
            client_secret="synthetic-secret"))
        with self.sessions() as db:
            db.get(AppConfiguration, 1).active_provider = self.provider
            db.commit()
        self.admin_id = self.local_session(roles=["admin"], subject=str(uuid4()))
        self.credential = self.admin_request("post", "/credentials", label="Synthetic provisioning").json()
        self.scim_headers = {"Authorization": "Bearer " + self.credential["token"]}

    def admin_request(self, method, path, **body):
        revision = self.client.get(ADMIN).json()["revision"]
        return self.client.request(method, ADMIN + path, headers=self.origin, json={"revision": revision, **body})

    def user(self, **values):
        body = {"schemas": [USER_SCHEMA], "externalId": str(uuid4()),
                "userName": "member-" + uuid4().hex + "@example.org", "active": True,
                "name": {"givenName": "Synthetic", "familyName": "Member"}, **values}
        result = self.client.post(ROOT + "/Users", headers=self.scim_headers, json=body)
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()

    def group(self, members=None, **values):
        result = self.client.post(ROOT + "/Groups", headers=self.scim_headers, json={
            "schemas": [GROUP_SCHEMA], "displayName": "Group-" + uuid4().hex, "externalId": str(uuid4()),
            "members": [{"value": item["id"]} for item in members or []], **values})
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()

    def patch(self, kind, resource_id, operations, **headers):
        return self.client.patch(ROOT + f"/{kind}/{resource_id}", headers={**self.scim_headers, **headers},
                                 json={"schemas": [PATCH_SCHEMA], "Operations": operations})

    def session_cookie(self, resource):
        with self.sessions() as db:
            identity = db.get(UserIdentity, db.get(ScimUser, resource["id"]).identity_id)
            response = Response()
            create_session(db, identity, self.provider, {"roles": []},
                           {"refresh_token": "synthetic-refresh", "expires_in": 300}, response)
            db.commit()
            return response.headers["set-cookie"].split(";", 1)[0]

    def test_auth_is_dedicated_expiring_and_provider_bound(self):
        for authorization in [None, "Bearer invalid", "Bearer eyJ.synthetic.jwt", "Bearer " + "A" * 500]:
            headers = {"Authorization": authorization} if authorization else {}
            response = self.client.get(ROOT + "/Users", headers=headers)
            self.assertEqual(response.status_code, 401)
            self.assertTrue(response.headers["content-type"].startswith("application/scim+json"))
        with self.sessions() as db:
            credential = db.get(ScimCredential, self.credential["credential"]["id"])
            self.assertEqual(credential.token_hash, secret_hash(self.credential["token"]))
            credential.expires_at = utcnow() - timedelta(seconds=1)
            db.commit()
        self.assertEqual(self.client.get(ROOT + "/Users", headers=self.scim_headers).status_code, 401)

    def test_discovery_and_empty_pagination(self):
        for path in ["/ServiceProviderConfig", "/Schemas", "/Schemas/" + USER_SCHEMA,
                     "/ResourceTypes", "/ResourceTypes/User", "/ResourceTypes/Group"]:
            response = self.client.get(ROOT + path, headers=self.scim_headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(response.headers["content-type"].startswith("application/scim+json"))
        result = self.client.get(ROOT + "/Users", params={"filter": 'userName eq "missing@example.org"'},
                                 headers=self.scim_headers).json()
        self.assertEqual(result["totalResults"], 0)
        self.assertEqual(result["Resources"], [])

    def test_filters_pagination_projection_and_injection(self):
        first = self.user(userName="Anna@example.org", active=False)
        self.user()
        for filter_value in ['userName eq "ANNA@example.org"', 'active eq false',
                             f'(externalId eq "{first["externalId"]}" and active eq false) or userName eq "missing"']:
            result = self.client.get(ROOT + "/Users", params={"filter": filter_value},
                                     headers=self.scim_headers)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual([r["id"] for r in result.json()["Resources"]], [first["id"]])
        for bad in ['userName co "Anna"', 'userName eq "x" OR 1=1', 'password eq "x"', 'active eq "false"',
                    'userName eq "unterminated', "(" * 12 + 'active eq true' + ")" * 12]:
            response = self.client.get(ROOT + "/Users", params={"filter": bad}, headers=self.scim_headers)
            self.assertEqual(response.status_code, 400, response.text)
        result = self.client.get(ROOT + "/Users", params={"startIndex": -10, "count": 0},
                                 headers=self.scim_headers).json()
        self.assertEqual((result["startIndex"], result["totalResults"], result["itemsPerPage"]), (1, 2, 0))
        response = self.client.get(ROOT + "/Users/" + first["id"], params={"attributes": "userName,name.givenName"},
                                   headers=self.scim_headers).json()
        self.assertEqual(set(response), {"id", "schemas", "userName", "name"})
        self.assertEqual(response["name"], {"givenName": "Synthetic"})

    def test_external_object_id_not_email_controls_identity(self):
        first = self.user(emails=[{"value": "shared@example.org"}])
        second = self.user(emails=[{"value": "shared@example.org"}])
        with self.sessions() as db:
            a = db.get(ScimUser, first["id"])
            b = db.get(ScimUser, second["id"])
            self.assertNotEqual(a.identity_id, b.identity_id)
            self.assertNotEqual(db.get(UserIdentity, a.identity_id).user_id,
                                db.get(UserIdentity, b.identity_id).user_id)
        duplicate = self.client.post(ROOT + "/Users", headers=self.scim_headers, json=first)
        self.assertEqual(duplicate.status_code, 409)
        invalid = self.client.post(ROOT + "/Users", headers=self.scim_headers, json={
            "schemas": [USER_SCHEMA], "externalId": "mail-nickname", "userName": "x"})
        self.assertEqual(invalid.status_code, 400)

    def test_bootstrap_identity_is_adopted_only_by_object_id(self):
        with self.sessions() as db:
            identity = db.query(UserIdentity).filter_by(user_id=self.admin_id).one()
            subject, identity_id = identity.subject, identity.id
        resource = self.user(externalId=subject, userName="renamed-admin@example.org")
        with self.sessions() as db:
            self.assertEqual(db.get(ScimUser, resource["id"]).identity_id, identity_id)
            self.assertEqual(db.get(UserIdentity, identity_id).local_roles, ["admin"])

    def test_patch_formats_email_paths_etags_and_atomic_rollback(self):
        user = self.user()
        response = self.patch("Users", user["id"], [
            {"op": "Replace", "value": {"active": "False", "name.givenName": "New"}},
            {"op": "add", "path": 'emails[type eq "work"].value', "value": "new@example.org"}],
            **{"If-Match": user["meta"]["version"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["active"])
        self.assertEqual(response.json()["name"]["givenName"], "New")
        self.assertEqual(response.json()["emails"][0]["value"], "new@example.org")
        stale = self.patch("Users", user["id"], [{"op": "replace", "path": "active", "value": True}],
                           **{"If-Match": user["meta"]["version"]})
        self.assertEqual(stale.status_code, 412)
        failure = self.patch("Users", user["id"], [
            {"op": "replace", "path": "active", "value": True},
            {"op": "replace", "path": "userName", "value": None}])
        self.assertEqual(failure.status_code, 400)
        actual = self.client.get(ROOT + "/Users/" + user["id"], headers=self.scim_headers).json()
        self.assertFalse(actual["active"])
        self.assertEqual(actual["meta"]["version"], response.json()["meta"]["version"])
        valid_null_name = self.patch("Users", user["id"], [
            {"op": "replace", "path": "name", "value": None},
            {"op": "replace", "path": "name.givenName", "value": "Reset"}])
        self.assertEqual(valid_null_name.status_code, 200, valid_null_name.text)
        invalid_emails = self.patch("Users", user["id"], [
            {"op": "replace", "path": "emails", "value": 123},
            {"op": "add", "path": 'emails[type eq "work"].value', "value": "a@example.org"}])
        self.assertEqual(invalid_emails.status_code, 400)
        invalid_type = self.patch("Users", user["id"], [
            {"op": "replace", "path": 'emails[type eq "work"].type', "value": 123},
            {"op": "replace", "path": 'emails[type eq "work"].value', "value": "a@example.org"}])
        self.assertEqual(invalid_type.status_code, 400)

    def test_privilege_injection_and_immutable_external_id_fail(self):
        user = self.user(roles=[])
        for path, value in [("roles", ["admin"]), ("local_roles", ["admin"]),
                            ("externalId", str(uuid4())), ("password", "sensitive-value")]:
            response = self.patch("Users", user["id"], [{"op": "replace", "path": path, "value": value}])
            self.assertEqual(response.status_code, 400)
            self.assertNotIn("sensitive-value", response.text)
        group = self.group()
        response = self.patch("Groups", group["id"], [{"op": "replace", "path": "mapped_roles", "value": ["admin"]}])
        self.assertEqual(response.status_code, 400)

    def test_groups_legacy_and_current_membership_patch_are_atomic(self):
        first, second = self.user(), self.user()
        group = self.group([first])
        add = self.patch("Groups", group["id"], [{"op": "Add", "path": "members", "value": [{"value": second["id"]}]}])
        self.assertEqual(add.status_code, 200, add.text)
        self.assertEqual(len(add.json()["members"]), 2)
        failure = self.patch("Groups", group["id"], [
            {"op": "remove", "path": "members", "value": [{"value": first["id"]}]},
            {"op": "add", "path": "members", "value": [{"value": str(uuid4())}]}])
        self.assertEqual(failure.status_code, 400)
        with self.sessions() as db:
            self.assertEqual(db.query(ScimMembership).filter_by(group_id=group["id"]).count(), 2)
        remove = self.patch("Groups", group["id"], [
            {"op": "Remove", "path": "members", "value": [{"value": first["id"]}]},
            {"op": "remove", "path": f'members[value eq "{second["id"]}"]'}])
        self.assertEqual(remove.status_code, 200, remove.text)
        self.assertEqual(remove.json()["members"], [])

    def test_group_roles_change_immediately_without_refreshing_sso(self):
        user = self.user()
        group = self.group([user])
        cookie = self.session_cookie(user)
        before = self.client.get("/api/v1/auth/session", headers={"Cookie": cookie}).json()
        self.assertNotIn("budget.manage", before["access"]["permissions"])
        assigned = self.admin_request("put", "/groups/" + group["id"] + "/roles",
                                     version=1, roles=["treasurer"])
        self.assertEqual(assigned.status_code, 200, assigned.text)
        for version, roles in [(2, ['treasurer']), (3, ['secretary', 'treasurer'])]:
            repeated = self.admin_request('put', '/groups/' + group['id'] + '/roles', version=version, roles=roles)
            self.assertEqual(repeated.status_code, 200, repeated.text)
        from models.process import ScimGroupRole
        with self.sessions() as db:
            self.assertEqual({r.role_id for r in db.query(ScimGroupRole).filter_by(group_id=group['id'])}, {2, 3})
        after = self.client.get("/api/v1/auth/session", headers={"Cookie": cookie}).json()
        self.assertIn("budget.manage", after["access"]["permissions"])
        self.patch("Groups", group["id"], [{"op": "remove", "path": f'members[value eq "{user["id"]}"]'}])
        revoked = self.client.get("/api/v1/auth/session", headers={"Cookie": cookie}).json()
        self.assertNotIn("budget.manage", revoked["access"]["permissions"])

    def test_admin_group_members_show_names_fallbacks_and_account_status(self):
        named = self.user(userName='anna@example.org', name={'givenName': 'Anna', 'familyName': 'Beispiel'})
        inactive = self.user(userName='ben@example.org', name={}, displayName='Ben Beispiel', active=False)
        suspended = self.user(userName='carla@example.org', name={})
        team = self.group([suspended, inactive, named], displayName='A Team')
        empty = self.group(displayName='B Empty')
        with self.sessions() as db:
            identity = db.get(UserIdentity, db.get(ScimUser, suspended['id']).identity_id)
            db.get(User, identity.user_id).is_active = False
            db.commit()

        response = self.client.get(ADMIN + '/groups', params={'limit': 1})
        self.assertEqual(response.status_code, 200, response.text)
        listing = response.json()
        self.assertEqual(listing['total'], 2)
        self.assertEqual(len(listing['items']), 1)
        group = listing['items'][0]
        self.assertEqual(group['id'], team['id'])
        self.assertEqual(group['member_count'], 3)
        self.assertEqual([(m['id'], m['name'], m['username'], m['active']) for m in group['members']], [
            (named['id'], 'Anna Beispiel', 'anna@example.org', True),
            (inactive['id'], 'Ben Beispiel', 'ben@example.org', False),
            (suspended['id'], 'carla@example.org', 'carla@example.org', False),
        ])
        next_page = self.client.get(ADMIN + '/groups', params={'skip': 1, 'limit': 1}).json()['items']
        self.assertEqual(next_page[0]['id'], empty['id'])
        self.assertEqual(next_page[0]['members'], [])
        self.assertEqual(next_page[0]['member_count'], 0)
        self.assertEqual(self.client.get(ADMIN + '/groups', headers={
            'Cookie': self.session_cookie(named)}).status_code, 403)

    def test_admin_group_member_list_tracks_scim_updates_and_excludes_other_providers(self):
        member = self.user()
        other = self.user()
        team = self.group([member, other])
        with self.sessions() as db:
            db.get(ScimUser, other['id']).provider_key = 'another-tenant'
            db.commit()
        renamed = self.patch('Users', member['id'], [
            {'op': 'replace', 'path': 'name', 'value': {'givenName': 'Updated', 'familyName': 'Name'}},
            {'op': 'replace', 'path': 'userName', 'value': 'updated@example.org'},
        ])
        self.assertEqual(renamed.status_code, 200, renamed.text)
        listing = self.client.get(ADMIN + '/groups').json()['items'][0]
        self.assertEqual(listing['member_count'], 1)
        self.assertEqual([(m['id'], m['name'], m['username']) for m in listing['members']], [
            (member['id'], 'Updated Name', 'updated@example.org')])
        self.assertEqual(self.client.delete(ROOT + '/Users/' + member['id'],
                                          headers=self.scim_headers).status_code, 204)
        listing = self.client.get(ADMIN + '/groups').json()['items'][0]
        self.assertEqual(listing['id'], team['id'])
        self.assertEqual(listing['members'], [])
        self.assertEqual(listing['member_count'], 0)

    def test_deactivation_revokes_sessions_and_cannot_lift_local_suspension(self):
        user = self.user()
        cookie = self.session_cookie(user)
        response = self.patch("Users", user["id"], [{"op": "replace", "path": "active", "value": False}])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/session", headers={"Cookie": cookie}).status_code, 401)
        with self.sessions() as db:
            identity = db.get(UserIdentity, db.get(ScimUser, user["id"]).identity_id)
            local = db.get(User, identity.user_id)
            local.is_active = False
            db.commit()
        self.patch("Users", user["id"], [{"op": "replace", "path": "active", "value": True}])
        cookie = self.session_cookie(user)
        self.assertEqual(self.client.get("/api/v1/auth/session", headers={"Cookie": cookie}).status_code, 403)

    def test_delete_preserves_local_user_and_recreate_uses_new_scim_id(self):
        user = self.user()
        group = self.group([user])
        with self.sessions() as db:
            identity_id = db.get(ScimUser, user["id"]).identity_id
            user_id = db.get(UserIdentity, identity_id).user_id
        self.assertEqual(self.client.delete(ROOT + "/Users/" + user["id"], headers=self.scim_headers).status_code, 204)
        self.assertEqual(self.client.get(ROOT + "/Users/" + user["id"], headers=self.scim_headers).status_code, 404)
        replacement = self.user(externalId=user["externalId"], userName=user["userName"])
        self.assertNotEqual(replacement["id"], user["id"])
        with self.sessions() as db:
            self.assertIsNotNone(db.get(User, user_id))
            self.assertEqual(db.get(ScimUser, replacement["id"]).identity_id, identity_id)
            self.assertEqual(db.query(ScimMembership).filter_by(group_id=group["id"]).count(), 0)
        self.assertEqual(self.client.delete(ROOT + "/Groups/" + group["id"], headers=self.scim_headers).status_code, 204)
        new_group = self.group(displayName=group["displayName"], externalId=group["externalId"])
        self.assertNotEqual(group["id"], new_group["id"])
        with self.sessions() as db:
            self.assertEqual(db.get(ScimGroup, new_group["id"]).mapped_roles, [])

    def test_credentials_rotate_revoke_and_stop_at_provider_cutover(self):
        second = self.admin_request("post", "/credentials", label="Rotation").json()
        info = self.client.get(ADMIN).json()
        self.assertNotIn("token_hash", json.dumps(info))
        self.assertNotIn(second["token"], json.dumps(info))
        self.assertEqual(self.admin_request("delete", "/credentials/" + self.credential["credential"]["id"]).status_code, 200)
        self.assertEqual(self.client.get(ROOT + "/Users", headers=self.scim_headers).status_code, 401)
        headers = {"Authorization": "Bearer " + second["token"]}
        self.assertEqual(self.client.get(ROOT + "/Users", headers=headers).status_code, 200)
        with self.sessions() as db:
            config = db.get(AppConfiguration, 1)
            config.active_provider = {**self.provider, "revision": str(uuid4())}
            db.commit()
        self.assertEqual(self.client.get(ROOT + "/Users", headers=headers).status_code, 401)

    def test_admin_origin_roles_confirmation_binding_and_suspension(self):
        user = self.user()
        with self.sessions() as db:
            identity = db.get(UserIdentity, db.get(ScimUser, user["id"]).identity_id)
            identity_id, user_id = identity.id, identity.user_id
        denial = self.admin_request("put", "/identities/" + identity_id + "/roles", roles=["admin"])
        self.assertEqual(denial.status_code, 422)
        accepted = self.admin_request("put", "/identities/" + identity_id + "/roles", roles=["org_reader"])
        self.assertEqual(accepted.status_code, 200)
        wrong_origin = self.client.post(ADMIN + "/credentials", headers={"Origin": "https://evil.example"},
                                       json={"revision": accepted.json()["revision"], "label": "x"})
        self.assertEqual(wrong_origin.status_code, 403)
        cookie = self.session_cookie(user)
        self.assertEqual(self.client.get(ADMIN, headers={"Cookie": cookie}).status_code, 403)
        duplicate = self.admin_request("post", f"/users/{self.admin_id}/binding", subject=user["externalId"])
        self.assertEqual(duplicate.status_code, 409)
        suspension = self.admin_request("put", f"/users/{user_id}/suspension", suspended=True)
        self.assertEqual(suspension.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/session", headers={"Cookie": cookie}).status_code, 401)
        self.assertEqual(self.admin_request("put", f"/users/{self.admin_id}/suspension", suspended=True).status_code, 409)
        events = self.client.get(ADMIN + "/events").json()
        self.assertGreater(events["total"], 0)
        self.assertNotIn(self.credential["token"], json.dumps(events))

    def test_invalid_and_oversized_json_has_scim_errors_without_echo(self):
        for body in [b'{"schemas":[],"schemas":[]}', b'{"x":NaN}', b'[]', b'{"bad":',
                     b'x' * (1024 * 1024 + 1)]:
            response = self.client.post(ROOT + "/Users", content=body,
                                       headers={**self.scim_headers, "Content-Type": "application/scim+json"})
            self.assertIn(response.status_code, [400, 413], response.text)
            self.assertTrue(response.headers["content-type"].startswith("application/scim+json"))
        response = self.client.post(ROOT + "/Users", content=b'{}', headers=self.scim_headers)
        self.assertEqual(response.status_code, 415)

    def test_put_replaces_optional_fields_and_duplicate_username_rolls_back(self):
        user = self.user(emails=[{"value": "x@example.org", "primary": True}])
        other = self.user()
        replaced = self.client.put(ROOT + "/Users/" + user["id"], headers=self.scim_headers,
                                   json={"schemas": [USER_SCHEMA], "userName": user["userName"]})
        self.assertEqual(replaced.status_code, 200, replaced.text)
        self.assertEqual(replaced.json()["emails"], [])
        duplicate = self.patch("Users", user["id"], [{"op": "replace", "path": "userName", "value": other["userName"]}])
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        actual = self.client.get(ROOT + "/Users/" + user["id"], headers=self.scim_headers).json()
        self.assertEqual(actual["userName"], user["userName"])
