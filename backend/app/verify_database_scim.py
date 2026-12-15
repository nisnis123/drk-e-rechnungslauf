"""Concurrency checks called only in the disposable integration database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

from fastapi.testclient import TestClient


def verify():
    import database
    from app.app import app
    from core.browser_sessions import new_identity, utcnow
    from core.scim_protocol import USER_SCHEMA, GROUP_SCHEMA, PATCH_SCHEMA
    from core.secrets import random_secret, secret_hash
    from models.identity import AppConfiguration, UserIdentity
    from models.provisioning import ScimCredential, ScimMembership
    from models.user import User

    provider = {"kind": "microsoft", "key": "database-synthetic", "revision": str(uuid4()), "label": "Test"}
    raw = "drkscim_" + random_secret()
    with database.SessionLocal() as db:
        db.get(AppConfiguration, 1).active_provider = provider
        db.add(ScimCredential(id=str(uuid4()), token_hash=secret_hash(raw), provider_key=provider["key"],
                             provider_revision=provider["revision"], label="Test", created_at=utcnow(),
                             expires_at=utcnow() + timedelta(hours=1)))
        user = db.get(User, 1)
        for subject in ("exact", "Exact", "exact "):
            new_identity(db, provider, subject, user)
        db.commit()
        for subject in ("exact", "Exact", "exact "):
            rows = db.query(UserIdentity).filter_by(provider_key=provider["key"], subject=subject).all()
            assert len(rows) == 1 and rows[0].subject == subject
    print("PASS: Datenbank unterscheidet OIDC-Subjects einschließlich Großschreibung und nachgestellter Leerzeichen.")
    root = "/api/v1/scim/v2"
    headers = {"Authorization": "Bearer " + raw}
    with TestClient(app, raise_server_exceptions=False) as client:
        subject = str(uuid4())

        def duplicate(index):
            return client.post(root + "/Users", headers=headers, json={
                "schemas": [USER_SCHEMA], "externalId": subject, "userName": f"parallel-{index}@example.org"})
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(duplicate, range(6)))
        assert sorted(response.status_code for response in results) == [201, 409, 409, 409, 409, 409], [
            (response.status_code, response.text) for response in results]
        members = [next(response.json()["id"] for response in results if response.status_code == 201)]
        for index in range(5):
            response = client.post(root + "/Users", headers=headers, json={
                "schemas": [USER_SCHEMA], "externalId": str(uuid4()), "userName": f"member-{index}@example.org",
                "emails": [{"value": "shared@example.org"}]})
            assert response.status_code == 201, response.text
            members.append(response.json()["id"])
        response = client.post(root + "/Groups", headers=headers, json={
            "schemas": [GROUP_SCHEMA], "displayName": "Concurrent membership", "members": []})
        assert response.status_code == 201, response.text
        group = response.json()["id"]

        def add(member):
            return client.patch(root + "/Groups/" + group, headers=headers, json={
                "schemas": [PATCH_SCHEMA], "Operations": [
                    {"op": "add", "path": "members", "value": [{"value": member}]}]})
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(add, members))
        assert all(response.status_code == 200 for response in results), [
            (response.status_code, response.text) for response in results]
        response = client.get(root + "/Groups/" + group, headers=headers)
        assert {member["value"] for member in response.json()["members"]} == set(members), response.text
        assert response.json()["meta"]["version"] == 'W/"7"'
        with database.SessionLocal() as db:
            assert db.query(ScimMembership).filter_by(group_id=group).count() == 6
            from models.group_org_unit import GroupOrgUnit
            from core.org_memberships import responsible_users
            db.add(GroupOrgUnit(group_id=group, org_unit_id=1, responsible=True))
            db.commit()
            assert len(responsible_users(db, 1)) == 7  # Six SCIM members plus the direct test treasurer.
        result = client.patch(root + '/Groups/' + group, headers=headers, json={
            'schemas': [PATCH_SCHEMA], 'Operations': [{'op': 'remove', 'path': f'members[value eq "{members[0]}"]'}]})
        assert result.status_code == 200, result.text
        with database.SessionLocal() as db:
            assert len(responsible_users(db, 1)) == 6
            db.query(GroupOrgUnit).filter_by(group_id=group).delete()
            db.commit()
    print('PASS: PostgreSQL-Gruppenzuständigkeiten berücksichtigen SCIM-Mitglieder und sofortigen Entzug.')
    print("PASS: Parallele SCIM-Anlage eindeutig; sechs gleichzeitige Gruppenänderungen ohne verlorene Mitgliedschaft.")
