#!/usr/bin/env python3
"""Generate a NEW production realm and deployment files; never overwrite an installation."""
import argparse
import json
import os
from pathlib import Path
import secrets

from keycloak_policy import origin, production_realm, realm_policy


def prepare(output, *, realm, app_origin, login_origin, admin_origin):
    app_origin = origin(app_origin)
    login_origin = origin(login_origin)
    admin_origin = origin(admin_origin)
    if len({app_origin, login_origin, admin_origin}) != 3:
        raise ValueError("Application, public login and private administration need distinct HTTPS origins.")
    client_secret = secrets.token_urlsafe(48)
    data = production_realm(realm, app_origin, client_secret)
    # Fail closed if anything already exists; never rotate keys on rerun.
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    (output / "import").mkdir(mode=0o700)
    (output / "tls").mkdir(mode=0o700)
    (output / "import" / (realm + "-realm.json")).write_text(json.dumps(data, indent=2) + "\n")
    # The private parent protects these files; the container runs as UID 1000.
    os.chmod(output / "import", 0o755)
    os.chmod(output / "import" / (realm + "-realm.json"), 0o644)
    config = {
        "KC_HOSTNAME": login_origin, "KC_HOSTNAME_ADMIN": admin_origin,
        "KC_DB_URL": "jdbc:postgresql://CHANGE-ME:5432/keycloak?sslmode=verify-full&sslrootcert=/opt/keycloak/conf/tls/postgres-ca.crt",
        "KC_DB_USERNAME": "keycloak", "KC_DB_PASSWORD": "CHANGE-ME",
        "KC_BOOTSTRAP_ADMIN_USERNAME": "bootstrap-admin",
        "KC_BOOTSTRAP_ADMIN_PASSWORD": secrets.token_urlsafe(32),
    }
    env_path = output / "keycloak.env"
    env_path.write_text("".join(f"{key}={value}\n" for key, value in config.items()))
    os.chmod(env_path, 0o600)
    client_path = output / "app-client.json"
    client_path.write_text(json.dumps({"issuer": login_origin + "/realms/" + realm,
                                      "client_id": "backend", "client_secret": client_secret}, indent=2) + "\n")
    os.chmod(client_path, 0o600)
    (output / "master-realm-settings.json").write_text(json.dumps(realm_policy(administrative=True, redirect_origin=admin_origin), indent=2) + "\n")
    (output / "README.txt").write_text(
        "Private deployment files. Do not commit or publish.\n"
        "1. Provision a dedicated PostgreSQL database and non-superuser owner; update keycloak.env.\n"
        "2. Place valid server.crt, server.key and postgres-ca.crt in tls/. UID 1000 must read them.\n"
        "3. Protect admin hostname and /admin/ plus /realms/master/ at the reverse proxy (VPN/network allowlist).\n"
        "4. Use infra/keycloak/compose.production.yml; no HTTP or development mode is enabled.\n"
        "5. Create permanent named master administrators with OTP; remove temporary bootstrap admin and its env variables.\n"
        "6. Harden master realm as described in docs/KEYCLOAK.md; then create app users and assign explicit backend roles.\n"
        "7. Configure the app using app-client.json. New realm password logins require OTP enrollment.\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--realm", required=True)
    parser.add_argument("--app-origin", required=True)
    parser.add_argument("--login-origin", required=True)
    parser.add_argument("--admin-origin", required=True)
    args = parser.parse_args()
    try:
        prepare(args.output, realm=args.realm, app_origin=args.app_origin,
                login_origin=args.login_origin, admin_origin=args.admin_origin)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print("New private deployment files prepared. Complete database, TLS and admin setup before starting.")


if __name__ == "__main__":
    main()
