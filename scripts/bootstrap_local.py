#!/usr/bin/env python3
"""Create isolated local credentials and a realm containing only synthetic users."""
import json
import os
import re
from pathlib import Path
import secrets
import base64
import argparse
from keycloak_policy import APP_ROLES, SYNC_READ_ROLES, app_client, realm_policy

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / '.local'
LOCAL.mkdir(mode=0o700, exist_ok=True)
parser = argparse.ArgumentParser()
parser.add_argument('--database', choices=['mysql', 'postgresql'],
                    help='Only switch an existing installation after verified data migration.')
parser.add_argument('--test-password-grant', action='store_true',
                    help='Explicitly enable the legacy password grant for synthetic smoke tests only.')
args = parser.parse_args()
# Never silently switch an existing installation to an empty database.
existing_env = (LOCAL / 'backend.env').read_text() if (LOCAL / 'backend.env').exists() else ''
database_kind = args.database or ('mysql' if 'DATABASE_URL=mysql+' in existing_env else 'postgresql')
# Keep a separate checkout on its own Docker volumes across repeated setup.
compose_file = LOCAL / 'compose.env'
project = {}
if compose_file.exists():
    for line in compose_file.read_text().splitlines():
        if line.startswith('COMPOSE_PROJECT_NAME='):
            name = line.partition('=')[2]
            if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', name):
                parser.error('Ungültiger Projektname in .local/compose.env')
            project['COMPOSE_PROJECT_NAME'] = name
os.chmod(LOCAL, 0o700)
access_file = LOCAL / 'access.json'
if access_file.exists():
    access = json.loads(access_file.read_text())
else:
    access = {key: secrets.token_urlsafe(24) for key in
              ['db_password', 'db_root_password', 'keycloak_admin_password', 'sync_secret']}
    access['users'] = {
        name: {'id': f'00000000-0000-4000-8000-{i:012d}', 'password': secrets.token_urlsafe(18)}
        for i, name in enumerate(['admin', 'treasurer', 'secretary', 'member', 'outsider'], 1)
    }
access.setdefault('config_encryption_key', base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
access.setdefault('setup_token', secrets.token_urlsafe(32))
access.setdefault('postgres_admin_password', secrets.token_urlsafe(32))
access_file.write_text(json.dumps(access, indent=2) + '\n')
os.chmod(access_file, 0o600)

env = {
    'MYSQL_DATABASE': 'drk_local', 'MYSQL_USER': 'drk_local',
    'MYSQL_PASSWORD': access['db_password'], 'MYSQL_ROOT_PASSWORD': access['db_root_password'],
    'POSTGRES_ADMIN_PASSWORD': access['postgres_admin_password'],
    'POSTGRES_APP_PASSWORD': access['db_password'],
    'DATABASE_URL': (f"postgresql+psycopg://drk_local:{access['db_password']}@postgres:5432/drk_local"
                     if database_kind == 'postgresql' else
                     f"mysql+pymysql://drk_local:{access['db_password']}@db:3306/drk_local"),
    'KEYCLOAK_URL': 'http://keycloak:8080', 'KEYCLOAK_PUBLIC_URL': 'http://localhost:8080',
    'KEYCLOAK_ISSUER': 'http://localhost:8080/realms/DRK-local',
    'KEYCLOAK_REALM': 'DRK-local', 'KEYCLOAK_CLIENT_ID': 'backend',
    'APP_PUBLIC_URL': 'http://localhost:3000', 'LOCAL_DEMO_MODE': 'true',
    'ENABLE_LEGACY_BEARER': 'true', 'CONFIG_ENCRYPTION_KEY': access['config_encryption_key'],
    'SETUP_TOKEN': access['setup_token'],
    'KEYCLOAK_ADMIN_CLIENT_ID': 'drk-user-sync', 'KEYCLOAK_CLIENT_SECRET': access['sync_secret'],
    'KC_BOOTSTRAP_ADMIN_USERNAME': 'local-admin',
    'KC_BOOTSTRAP_ADMIN_PASSWORD': access['keycloak_admin_password'],
    'BACKEND_CORS_ORIGINS': '["http://localhost:3000"]',
    'SMTP_HOST': 'mailpit', 'SMTP_PORT': '1025', 'SMTP_STARTTLS': 'false',
    'SMTP_USER': '', 'SMTP_PASS': '', 'SENDER_EMAIL': 'rechnungen@example.org',
    'MAIL_ENABLED': 'true',
    'OCR_SERVICE_URL': 'http://ocr:5000',
}
compose_file.write_text(''.join(f'{key}={value}\n' for key, value in (project | env).items()))
os.chmod(compose_file, 0o600)
backend_env = {key: value for key, value in env.items()
               if not key.startswith(('MYSQL_', 'POSTGRES_', 'KC_'))}
(LOCAL / 'backend.env').write_text(''.join(f'{key}={value}\n' for key, value in backend_env.items()))
os.chmod(LOCAL / 'backend.env', 0o600)

realm = {
    'realm': 'DRK-local', 'enabled': True, **realm_policy(local=True),
    'roles': {'client': {'backend': [{'name': r} for r in APP_ROLES]}},
    'clientScopeMappings': {
        'backend': [{'client': 'backend', 'roles': list(APP_ROLES)}],
        'realm-management': [{'client': 'drk-user-sync', 'roles': list(SYNC_READ_ROLES)}],
    },
    'clients': [
        app_client('http://localhost:3000', local=True, test_password_grant=args.test_password_grant),
        {'clientId': 'drk-user-sync', 'enabled': True, 'protocol': 'openid-connect',
         'publicClient': False, 'secret': access['sync_secret'],
         'standardFlowEnabled': False, 'directAccessGrantsEnabled': False,
         'serviceAccountsEnabled': True, 'fullScopeAllowed': False,
         'defaultClientScopes': ['basic', 'roles', 'kc-admin-api'], 'optionalClientScopes': []},
    ],
    'users': [
        {'id': data['id'], 'username': name, 'enabled': True, 'emailVerified': True,
         'email': f'{name}@example.org', 'firstName': 'Lokal', 'lastName': name.title(),
         'credentials': [{'type': 'password', 'value': data['password'], 'temporary': False}],
         'clientRoles': {'backend': [name] if name in ['admin', 'treasurer', 'secretary'] else []}}
        for name, data in access['users'].items()
    ] + [{'username': 'service-account-drk-user-sync', 'enabled': True,
          'serviceAccountClientId': 'drk-user-sync',
          'clientRoles': {'realm-management': list(SYNC_READ_ROLES)}}],
}
(LOCAL / 'realm').mkdir(exist_ok=True)
(LOCAL / 'realm/DRK-local-realm.json').write_text(json.dumps(realm, indent=2) + '\n')
# The parent .local directory is private; the container's non-root user must read this mount.
os.chmod(LOCAL / 'realm/DRK-local-realm.json', 0o644)
print('Local configuration ready. Credentials: .local/access.json (not versioned).')
