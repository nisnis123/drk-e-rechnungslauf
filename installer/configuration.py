"""Validated operator input, private persistent configuration and network topology."""
import base64
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import uuid

from scripts.keycloak_policy import production_realm, realm_policy

# Fixed release, never an ambient 'latest' tag. File provider: no Docker socket.
TRAEFIK_IMAGE = 'traefik:v3.7.22@sha256:12da7194e45b607214a94bb8101b6e382a9ad9ff3366a6c5c25378480f273dad'
DNS_PROVIDERS = {
    'duckdns': (['DUCKDNS_TOKEN'], []),
    'desec': (['DESEC_TOKEN'], []),
    'cloudflare': (['CF_DNS_API_TOKEN'], ['CF_ZONE_API_TOKEN']),
    'hetzner': (['HETZNER_API_TOKEN'], []),
    'inwx': (['INWX_USERNAME', 'INWX_PASSWORD'], ['INWX_SHARED_SECRET']),
    'ionos': (['IONOS_API_KEY'], []),
    'netcup': (['NETCUP_CUSTOMER_NUMBER', 'NETCUP_API_KEY', 'NETCUP_API_PASSWORD'], []),
    'route53': (['AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY'], ['AWS_SESSION_TOKEN', 'AWS_REGION', 'AWS_HOSTED_ZONE_ID']),
}


def private_write(path, text, *, mode=0o600):
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Symbolischer Link statt Konfigurationsdatei: ' + str(path))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(path.name + '.tmp-' + secrets.token_hex(4))
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, 'w') as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


def json_write(path, data, **kwargs):
    private_write(path, json.dumps(data, ensure_ascii=False, indent=2) + '\n', **kwargs)


def domain_name(value):
    value = value.strip().lower().encode('idna').decode('ascii')
    if len(value) > 253 or '.' not in value or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', p) for p in value.split('.')):
        raise ValueError('Bitte einen vollständigen DNS-Namen ohne Protokoll, Pfad oder Port angeben.')
    try:
        ipaddress.ip_address(value)
    except ValueError:
        pass
    else:
        raise ValueError('Für diese Installation wird ein DNS-Name benötigt, keine IP-Adresse.')
    if value.endswith(('.localhost', '.local', '.test', '.invalid')):
        raise ValueError('Bitte einen eigenen öffentlich registrierten DNS-Namen verwenden.')
    return value


def validate(settings):
    settings = dict(settings)
    settings['domain'] = domain_name(settings['domain'])
    if not re.fullmatch(r'[^\s@<>,;"\x00-\x1f]+@[^\s@<>,;"\x00-\x1f]+\.[^\s@<>,;"\x00-\x1f]+', settings['email']):
        raise ValueError('Eine gültige E-Mail-Adresse für die Zertifikatsverwaltung ist erforderlich.')
    for key in ('http_port', 'https_port'):
        if type(settings[key]) is not int or not (0 if key == 'http_port' else 1) <= settings[key] <= 65535:
            raise ValueError('Ports müssen zwischen 1 und 65535 liegen; HTTP kann mit 0 deaktiviert werden.')
    if settings['http_port'] == settings['https_port']:
        raise ValueError('HTTP und HTTPS benötigen unterschiedliche Ports.')
    if settings['challenge'] not in ('http', 'dns'):
        raise ValueError('Zertifikatsprüfung: http oder dns wählen.')
    if settings['challenge'] == 'http' and (not settings['http_port'] or (settings['http_port'] != 80 and not settings.get('http_80_forwarded'))):
        raise ValueError('HTTP-01 braucht öffentlichen Port 80. DNS-Prüfung wählen oder Port-80-Weiterleitung ausdrücklich bestätigen.')
    if settings['challenge'] == 'dns' and settings.get('dns_provider') not in DNS_PROVIDERS:
        raise ValueError('Unterstützten DNS-Anbieter wählen: ' + ', '.join(DNS_PROVIDERS))
    settings['listen_address'] = str(ipaddress.ip_address(settings.get('listen_address', '0.0.0.0')))
    network = ipaddress.ip_network(settings['subnet'], strict=True)
    if network.version != 4 or network.prefixlen != 24 or not network.is_private or network.is_loopback:
        raise ValueError('Internes Docker-Netz muss ein privates IPv4-/24-Netz sein.')
    settings['subnet'] = str(network)
    if not settings.get('admin_cidrs'):
        raise ValueError('Mindestens eine vertrauenswürdige Admin-IP bzw. ein VPN-Netz für Keycloak angeben.')
    settings['admin_cidrs'] = [str(ipaddress.ip_network(c, strict=False)) for c in settings['admin_cidrs']]
    if any(ipaddress.ip_network(c).prefixlen == 0 for c in settings['admin_cidrs']):
        raise ValueError('Die Keycloak-Administration darf nicht für das gesamte Internet freigegeben werden.')
    return settings


def app_origin(s):
    return 'https://' + s['domain'] + (':' + str(s['https_port']) if s['https_port'] != 443 else '')


def dns_credentials(provider, text):
    required, optional = DNS_PROVIDERS[provider]
    data = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, sep, value = line.partition('=')
        if not sep or key not in required + optional or key in data or not value or len(value) > 8192 or any(ord(c) < 32 for c in value):
            raise ValueError('DNS-Datei: nur die dokumentierten VAR=WERT-Zeilen dieses Anbieters verwenden, ohne export oder doppelte Namen.')
        data[key] = value
    if not all(data.get(k) for k in required):
        raise ValueError('DNS-Zugangsdaten unvollständig. Benötigt: ' + ', '.join(required))
    return data


def env_write(path, values):
    # Compose's env_file format:raw avoids interpolation of $ or quotes in DNS secrets.
    if any('\n' in str(v) or '\r' in str(v) for v in values.values()):
        raise ValueError('Mehrzeilige Umgebungswerte sind unzulässig.')
    private_write(path, ''.join(f'{k}={v}\n' for k, v in values.items()))


def initialize(root, settings, dns=None):
    """Only for a new installation. Re-running never rotates encryption/DB keys."""
    root = Path(root)
    if (root / 'config/settings.json').exists() or (root / 'secrets').exists():
        raise ValueError('Installation besitzt bereits Einstellungen; keine Geheimnisse überschrieben.')
    settings = validate(settings)
    settings['project'] = 'drk-rechnungen-' + hashlib.sha256(str(root).encode()).hexdigest()[:10]
    settings['realm'] = 'rechnungen'
    settings['format'] = 1
    origin = app_origin(settings)
    passwords = {k: secrets.token_urlsafe(36) for k in ('database', 'application', 'keycloak_database', 'keycloak_admin', 'client', 'first_user', 'setup')}
    key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    env_write(root / 'secrets/postgres.env', {
        'POSTGRES_DB': 'rechnungen', 'POSTGRES_USER': 'postgres', 'POSTGRES_PASSWORD': passwords['database'],
        'APP_DB_NAME': 'rechnungen', 'APP_DB_USER': 'rechnungen', 'APP_DB_PASSWORD': passwords['application'],
        'KEYCLOAK_DB_PASSWORD': passwords['keycloak_database'], 'POSTGRES_INITDB_ARGS': '--auth-host=scram-sha-256 --data-checksums', 'TZ': 'UTC',
    })
    env_write(root / 'secrets/backend.env', {
        'DATABASE_URL': f"postgresql+psycopg://rechnungen:{passwords['application']}@postgres:5432/rechnungen",
        'APP_PUBLIC_URL': origin, 'CONFIG_ENCRYPTION_KEY': key, 'SETUP_TOKEN': passwords['setup'],
        'LOCAL_DEMO_MODE': 'false', 'ENABLE_LEGACY_BEARER': 'false',
        # Internal DNS resolves the public name to the TLS proxy. Real certificate
        # verification remains enabled; no HTTP or additional trusted CA exception.
        'OIDC_ALLOW_PRIVATE_KEYCLOAK': 'true', 'KEYCLOAK_URL': origin + '/auth',
        'KEYCLOAK_PUBLIC_URL': origin + '/auth', 'KEYCLOAK_ISSUER': origin + '/auth/realms/rechnungen',
        'KEYCLOAK_REALM': 'rechnungen', 'KEYCLOAK_CLIENT_ID': 'backend',
        'BACKEND_CORS_ORIGINS': json.dumps([origin]), 'MAIL_ENABLED': 'false',
        'OCR_SERVICE_URL': 'http://ocr:5000',
        'AI_SERVICE_URL': 'http://ai:5001', 'UPLOAD_DIR': '/tmp/uploads',
    })
    env_write(root / 'secrets/keycloak.env', {
        'KC_DB_URL': 'jdbc:postgresql://postgres:5432/keycloak', 'KC_DB_USERNAME': 'keycloak',
        'KC_DB_PASSWORD': passwords['keycloak_database'], 'KC_BOOTSTRAP_ADMIN_USERNAME': 'bootstrap-admin',
        'KC_BOOTSTRAP_ADMIN_PASSWORD': passwords['keycloak_admin'],
    })
    env_write(root / 'secrets/dns.env', dns or {})
    realm = production_realm('rechnungen', origin, passwords['client'])
    realm['users'] = [{
        'id': str(uuid.uuid4()), 'username': 'verein-admin', 'enabled': True,
        'firstName': 'Vereins', 'lastName': 'Administration',
        'credentials': [{'type': 'password', 'value': passwords['first_user'], 'temporary': True}],
        'requiredActions': ['UPDATE_PASSWORD', 'CONFIGURE_TOTP'], 'clientRoles': {'backend': ['admin']},
    }]
    json_write(root / 'secrets/realm/rechnungen-realm.json', realm, mode=0o644)
    os.chmod(root / 'secrets/realm', 0o755)
    # Public administration is HTTPS + IP-restricted; private CLI bootstrap remains local.
    json_write(root / 'secrets/master-policy.json', {**realm_policy(administrative=True, redirect_origin=origin), 'sslRequired': 'external'}, mode=0o644)
    json_write(root / 'config/settings.json', settings)
    private_write(root / 'ZUGANG.txt', (
        'VERTRAULICH – Einmalige Einrichtung; nicht veröffentlichen.\n\n'
        f'Anwendung: {origin}/einrichtung\nEinrichtungsschlüssel: {passwords["setup"]}\n'
        f'Keycloak-Aussteller: {origin}/auth/realms/rechnungen\nClient-ID: backend\nClient-Geheimnis: {passwords["client"]}\n'
        f'Erstes App-Konto: verein-admin\nEinmalpasswort: {passwords["first_user"]}\n'
        'Bei erster Anmeldung Passwort ändern und Authenticator (TOTP) einrichten.\n'
        f'Geschützte Keycloak-Verwaltung: {origin}/auth/admin/\n'
        f'Temporäres Server-Administratorkonto: bootstrap-admin\nPasswort: {passwords["keycloak_admin"]}\n'
        'Nur aus dem konfigurierten Admin-Netz zugänglich. Persönlichen Master-Admin mit MFA anlegen und Bootstrap-Konto danach entfernen.\n'
        'In der App: Verbindung vorbereiten, Testanmeldung durchführen und Anbieter aktivieren.\n'
        'Alternativ Microsoft Entra mit der Anleitung im Einrichtungsdialog konfigurieren.\n'
    ))
    return settings


def proxy_config(s):
    origin = app_origin(s)
    https_port = s['https_port']
    entrypoints = {'websecure': {'address': f':{https_port}', 'transport': {'respondingTimeouts': {'readTimeout': '60s', 'writeTimeout': '360s', 'idleTimeout': '90s'}}}}
    if s['http_port']:
        entrypoints['web'] = {'address': f':{s["http_port"]}'}
    acme = {'email': s['email'], 'storage': '/data/acme.json', 'keyType': 'EC256',
            'caServer': 'https://acme-v02.api.letsencrypt.org/directory'}
    if s['challenge'] == 'http':
        acme['httpChallenge'] = {'entryPoint': 'web'}
    else:
        acme['dnsChallenge'] = {'provider': s['dns_provider']}
    static = {'entryPoints': entrypoints, 'providers': {'file': {'filename': '/etc/traefik/routes.yml', 'watch': True}},
              'certificatesResolvers': {'letsencrypt': {'acme': acme}},
              'global': {'checkNewVersion': False, 'sendAnonymousUsage': False}, 'log': {'level': 'WARN'},
              'ping': {'entryPoint': 'health'}}
    static['entryPoints']['health'] = {'address': '127.0.0.1:9000'}
    common = {'entryPoints': ['websecure'], 'tls': {'certResolver': 'letsencrypt'}, 'middlewares': ['security']}
    domain = 'Host(`' + s['domain'] + '`)'
    routers = {
        'app': {**common, 'rule': domain + ' && !PathPrefix(`/auth`)', 'service': 'frontend',
                'middlewares': ['security', 'app-frames'], 'priority': 1},
        'api': {**common, 'rule': domain + ' && PathPrefix(`/api/v1/`)', 'service': 'backend', 'priority': 10},
        'login': {**common, 'rule': domain + ' && (PathPrefix(`/auth/realms/rechnungen/`) || PathPrefix(`/auth/resources/`) || PathPrefix(`/auth/robots.txt`))', 'service': 'keycloak', 'priority': 20},
        'identity-admin': {**common, 'rule': domain + ' && (PathPrefix(`/auth/admin`) || PathPrefix(`/auth/realms/master/`))',
                           'service': 'keycloak', 'middlewares': ['admin-network', 'security'], 'priority': 30},
    }
    middlewares = {
        'security': {'headers': {'contentTypeNosniff': True, 'referrerPolicy': 'no-referrer', 'stsSeconds': 31536000}},
        # Keep Keycloak's same-origin frames and the API's attachment sandbox intact.
        'app-frames': {'headers': {'contentSecurityPolicy': "frame-ancestors 'none'", 'frameDeny': True}},
        # Deliberately read the direct peer, never a user-supplied X-Forwarded-For.
        'admin-network': {'ipAllowList': {'sourceRange': s['admin_cidrs']}},
    }
    # HSTS preserves non-standard ports; with 8080→8443 it would force TLS
    # onto the HTTP listener on later visits instead of following the redirect.
    if s['https_port'] != 443 or s['http_port'] not in (0, 80):
        middlewares['security']['headers'].pop('stsSeconds')
        middlewares['security']['headers']['customResponseHeaders'] = {'Strict-Transport-Security': ''}
    if s['http_port']:
        middlewares['https-only'] = {'redirectRegex': {'regex': r'^http://[^/]+(.*)', 'replacement': origin + '${1}', 'permanent': True}}
        routers['redirect'] = {'entryPoints': ['web'], 'rule': domain, 'service': 'noop@internal', 'middlewares': ['https-only'], 'priority': 1}
    dynamic = {'http': {'routers': routers, 'middlewares': middlewares,
                       'services': {name: {'loadBalancer': {'servers': [{'url': url}]}} for name, url in {
                           'frontend': 'http://frontend:3000', 'backend': 'http://backend:8000', 'keycloak': 'http://keycloak:8080'}.items()}},
               'tls': {'options': {'default': {'minVersion': 'VersionTLS12', 'sniStrict': True}}}}
    return static, dynamic


def compose_config(root, release, s, release_id):
    root, release = Path(root), Path(release)
    src = release / 'src'
    proxy_ip = str(ipaddress.ip_network(s['subnet']).network_address + 2)
    common = {'restart': 'unless-stopped', 'cap_drop': ['ALL'], 'security_opt': ['no-new-privileges:true'],
              'logging': {'driver': 'json-file', 'options': {'max-size': '10m', 'max-file': '3'}}}
    locked = {**common, 'init': True, 'read_only': True, 'tmpfs': ['/tmp:size=128m,mode=1777'], 'pids_limit': 128}
    def env(name): return [{'path': str(root / 'secrets' / (name + '.env')), 'format': 'raw'}]
    def image(name): return s['project'] + '-' + name + ':' + release_id
    def health(command, period='5s'):
        return {'test': command, 'interval': period, 'timeout': '5s', 'retries': 30, 'start_period': '30s'}
    def python_health(url): return health(['CMD', 'python', '-c', f"import urllib.request; urllib.request.urlopen('{url}', timeout=3)"])
    services = {
        'proxy': {**locked, 'image': TRAEFIK_IMAGE, 'user': '65532:65532', 'init': False,
            'sysctls': {'net.ipv4.ip_unprivileged_port_start': '0'}, 'command': ['--configFile=/etc/traefik/traefik.yml'],
            'env_file': env('dns'), 'mem_limit': '256m', 'cpus': 1,
            'ports': [f'{"[" + s["listen_address"] + "]" if ":" in s["listen_address"] else s["listen_address"]}:{port}:{port}' for port in (s['http_port'], s['https_port']) if port],
            'volumes': [f'{release}/proxy:/etc/traefik:ro', f'{root}/acme:/data'],
            'networks': {'web': {'ipv4_address': proxy_ip, 'aliases': [s['domain']]}, 'egress': {}},
            'healthcheck': health(['CMD', 'traefik', 'healthcheck', '--ping', '--ping.entrypoint=health', '--entrypoints.health.address=127.0.0.1:9000'])},
        'postgres': {**common, 'user': 'postgres', 'build': str(src / 'infra/postgres'), 'image': image('postgres'),
            'env_file': env('postgres'), 'command': ['postgres', '-c', 'timezone=UTC', '-c', 'password_encryption=scram-sha-256'],
            'volumes': ['postgres_data:/var/lib/postgresql'], 'networks': ['database'],
            'shm_size': '128m', 'mem_limit': '1g', 'cpus': 2, 'pids_limit': 128,
            'healthcheck': health(['CMD', 'pg_isready', '-U', 'postgres', '-d', 'rechnungen'])},
        'keycloak': {**common, 'build': {'context': str(src), 'dockerfile': 'infra/keycloak/Dockerfile'}, 'image': image('keycloak'),
            'command': ['start', '--import-realm'], 'env_file': env('keycloak'),
            'environment': {'KC_DB': 'postgres', 'KC_HTTP_ENABLED': 'true', 'KC_HTTP_RELATIVE_PATH': '/auth',
                'KC_HOSTNAME': app_origin(s) + '/auth', 'KC_HOSTNAME_STRICT': 'true', 'KC_HOSTNAME_BACKCHANNEL_DYNAMIC': 'false',
                'KC_PROXY_HEADERS': 'xforwarded', 'KC_PROXY_TRUSTED_ADDRESSES': proxy_ip,
                'KC_HEALTH_ENABLED': 'true', 'KC_HTTP_MANAGEMENT_SCHEME': 'http', 'KC_HTTP_MANAGEMENT_HOST': '127.0.0.1',
                'KC_HTTP_MANAGEMENT_RELATIVE_PATH': '/', 'KC_HTTP_MAX_QUEUED_REQUESTS': '100', 'KC_HTTP_POOL_MAX_THREADS': '30',
                'KC_DB_POOL_MAX_SIZE': '15', 'KC_SERVER_ASYNC_BOOTSTRAP': 'false', 'KC_CACHE': 'local'},
            'volumes': [f'{root}/secrets/realm:/opt/keycloak/data/import:ro', f'{root}/secrets/master-policy.json:/tmp/master-policy.json:ro', 'keycloak_runtime:/opt/keycloak/data'],
            'networks': ['web', 'database', 'egress'], 'mem_limit': '1g', 'cpus': 2, 'pids_limit': 256,
            'depends_on': {'postgres': {'condition': 'service_healthy'}},
            'healthcheck': health(['CMD', 'bash', '-ec', "exec 3<>/dev/tcp/127.0.0.1/9000; printf 'GET /health/ready HTTP/1.0\\r\\nHost: localhost\\r\\n\\r\\n' >&3; head -1 <&3 | grep -q ' 200 '"], '10s')},
        'backend': {**locked, 'build': str(src / 'backend'), 'image': image('backend'), 'env_file': env('backend'),
            'environment': {'FORWARDED_ALLOW_IPS': proxy_ip, 'APP_RELEASE': release_id}, 'networks': ['web', 'database', 'documents', 'egress'],
            'mem_limit': '1g', 'cpus': 2,
            'depends_on': {'postgres': {'condition': 'service_healthy'}, 'keycloak': {'condition': 'service_healthy'}},
            'healthcheck': python_health('http://localhost:8000/ready')},
        'frontend': {**locked, 'build': str(src / 'frontend'), 'image': image('frontend'),
            'environment': {'NUXT_API_INTERNAL_URL': 'http://backend:8000'},
            'networks': ['web'], 'mem_limit': '512m', 'cpus': 1, 'pids_limit': 64,
            'depends_on': {'backend': {'condition': 'service_healthy'}},
            'healthcheck': health(['CMD', 'node', '-e', "fetch('http://localhost:3000/login').then(r=>{if(!r.ok)process.exit(1)}).catch(()=>process.exit(1))"])},
        'ocr': {**locked, 'build': {'context': str(src), 'dockerfile': 'ocr-service/Dockerfile'}, 'image': image('ocr'),
            'networks': ['documents'], 'tmpfs': ['/tmp:size=256m,mode=1777'], 'mem_limit': '1g', 'cpus': 2, 'pids_limit': 64,
            'healthcheck': python_health('http://localhost:5000/')},
    }
    for name, module, networks in [('mail-worker', 'mail_worker', ['database', 'egress']), ('notification-worker', 'notification_worker', ['database', 'egress']), ('inbox-worker', 'inbox_worker', ['database', 'documents', 'egress']), ('retention-worker', 'retention_worker', ['database'])]:
        services[name] = {**locked, 'image': image('backend'), 'env_file': env('backend'), 'command': ['python', '-m', 'app.' + module],
                          'environment': {'APP_RELEASE': release_id},
                          'networks': networks, 'mem_limit': '768m', 'cpus': 1, 'pids_limit': 64,
                          'depends_on': {'backend': {'condition': 'service_healthy'}}}
    for name in ('mail-worker', 'notification-worker'):
        services[name]['volumes'] = ['/etc/localtime:/etc/localtime:ro']
    services['ai'] = {**locked, 'image': image('ocr'), 'profiles': ['llm'],
        'command': ['uvicorn', 'ocrmypdf.ai_main:app', '--host', '0.0.0.0', '--port', '5001', '--no-access-log'],
        'networks': ['documents'], 'environment': {'OLLAMA_HOST': 'ollama'}, 'mem_limit': '256m', 'cpus': 1,
        'healthcheck': python_health('http://localhost:5001/'),
        'depends_on': {'ollama': {'condition': 'service_healthy'}}}
    services['ollama'] = {**locked, 'build': str(src / 'infra/ollama'), 'image': image('ollama'), 'profiles': ['llm'],
        'user': '10001:10001', 'networks': ['documents'], 'volumes': ['ollama_data:/models:ro'],
        'environment': {'OLLAMA_NO_CLOUD': '1', 'OLLAMA_HOST': '0.0.0.0:11434', 'OLLAMA_MODELS': '/models',
                        'OLLAMA_MAX_LOADED_MODELS': '1', 'OLLAMA_NUM_PARALLEL': '1', 'OLLAMA_MAX_QUEUE': '1', 'OLLAMA_KEEP_ALIVE': '5m', 'HOME': '/tmp'},
        'mem_limit': s.get('llm_memory', '4g'), 'cpus': 4, 'healthcheck': health(['CMD', 'ollama', 'list'], '10s')}
    services['ollama-install'] = {**common, 'restart': 'no', 'image': image('ollama'), 'profiles': ['llm-install'],
        'networks': ['egress'], 'volumes': ['ollama_data:/models'], 'mem_limit': '512m', 'pids_limit': 64,
        'environment': {'OLLAMA_NO_CLOUD': '1', 'OLLAMA_MODELS': '/models'},
        'healthcheck': health(['CMD', 'ollama', 'list'])}
    return {'services': services, 'volumes': {'postgres_data': {}, 'keycloak_runtime': {}, 'ollama_data': {}},
            'networks': {'web': {'internal': True, 'ipam': {'config': [{'subnet': s['subnet'], 'ip_range': str(ipaddress.ip_network(s['subnet']).network_address + 128) + '/25'}]}},
                         'database': {'internal': True}, 'documents': {'internal': True}, 'egress': {}}}
