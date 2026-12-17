#!/usr/bin/env python3
"""Update only the synthetic local client; realm imports do not update existing realms."""
import json
import argparse
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from keycloak_policy import APP_ROLES, SYNC_READ_ROLES, app_client, realm_policy


def sync_read_permissions(call):
    clients = call('/clients?clientId=drk-user-sync')
    if len(clients) != 1:
        raise RuntimeError('Expected exactly one local synchronization client.')
    client_path = '/clients/' + clients[0]['id']
    # Keycloak checks the Admin API audience as well as the user's read roles.
    # Only the local synchronization client needs this built-in scope.
    scope = next((s for s in call('/client-scopes') if s['name'] == 'kc-admin-api'), None)
    if scope is None:
        raise RuntimeError('Der Client-Scope kc-admin-api fehlt. Bitte zuerst das lokale Keycloak-Image aktualisieren.')
    call(client_path + '/default-client-scopes/' + scope['id'], 'PUT')
    service_user = call(client_path + '/service-account-user')
    management = call('/clients?clientId=realm-management')[0]
    roles = [call('/clients/' + management['id'] + '/roles/' + name)
             for name in SYNC_READ_ROLES]
    call(client_path + '/scope-mappings/clients/' + management['id'], 'POST', roles)
    call('/users/' + service_user['id'] + '/role-mappings/clients/' + management['id'], 'POST', roles)
    if clients[0].get('fullScopeAllowed'):
        call(client_path, 'PUT', {'fullScopeAllowed': False})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test-password-grant', action='store_true',
                        help='Enable only temporarily for synthetic smoke tests; rerun without this flag afterwards.')
    parser.add_argument('--sync-permissions-only', action='store_true',
                        help='Set the Admin API audience and three read roles for the local synchronization client.')
    args = parser.parse_args()
    access = json.loads((Path(__file__).resolve().parents[1] / ".local/access.json").read_text())
    origin = "http://localhost:8080"
    payload = urlencode({"grant_type": "password", "client_id": "admin-cli", "username": "local-admin",
                         "password": access["keycloak_admin_password"]}).encode()
    with urlopen(Request(origin + "/realms/master/protocol/openid-connect/token", data=payload), timeout=10) as result:
        token = json.load(result)["access_token"]
    base = origin + "/admin/realms/DRK-local"

    def call(path, method="GET", body=None, realm_base=base):
        request = Request(realm_base + path, method=method,
                          data=json.dumps(body).encode() if body is not None else None,
                          headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        with urlopen(request, timeout=10) as response:
            data = response.read()
            return json.loads(data) if data else None

    if args.sync_permissions_only:
        sync_read_permissions(call)
        print('Local synchronization read permissions updated.')
        return

    # Partial realm PUTs retain users, realm keys, credentials and flow bindings.
    call("", "PUT", realm_policy(local=True))
    master = realm_policy(local=True, administrative=True)
    master["sslRequired"] = "external"
    call("", "PUT", master, origin + "/admin/realms/master")
    clients = call("/clients?clientId=backend")
    if len(clients) != 1:
        raise RuntimeError("Expected exactly one synthetic backend client.")
    client = clients[0]
    desired = app_client("http://localhost:3000", local=True, test_password_grant=args.test_password_grant)
    # Preserve unrelated configured client attributes and mappers.
    client["attributes"] = {**client.get("attributes", {}), **desired.pop("attributes")}
    audience = desired.pop("protocolMappers")[0]
    mappers = client.get("protocolMappers", [])
    previous = next((m for m in mappers if m["name"] == audience["name"]), None)
    if previous:
        previous.update(audience)
    else:
        mappers.append(audience)
    client["protocolMappers"] = mappers
    client.update(desired)
    call("/clients/" + client["id"], "PUT", client)
    roles = {role["name"] for role in call("/clients/" + client["id"] + "/roles")}
    for role in APP_ROLES:
        if role not in roles:
            call("/clients/" + client["id"] + "/roles", "POST", {"name": role})
    app_roles = [role for role in call("/clients/" + client["id"] + "/roles") if role["name"] in APP_ROLES]
    call("/clients/" + client["id"] + "/scope-mappings/clients/" + client["id"], "POST", app_roles)
    # Imports may previously have added offline_access as an optional scope.
    for scope in call("/clients/" + client["id"] + "/optional-client-scopes"):
        call("/clients/" + client["id"] + "/optional-client-scopes/" + scope["id"], "DELETE")
    # Mandatory invoice BCC resolves effective client roles for every treasurer.
    # The sync account needs read access to client roles as well as user data.
    sync_read_permissions(call)
    print("Local Keycloak themes, realm defenses and client scope updated; users and credentials preserved.")
    print("Synthetic password grant: " + ("ENABLED for testing; disable after testing." if args.test_password_grant else "disabled."))


if __name__ == "__main__":
    main()
