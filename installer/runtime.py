"""Host operations with explicit maintenance, checked backups and bounded recovery."""
from datetime import datetime, timezone
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.request

from installer.configuration import app_origin, compose_config, json_write, private_write, proxy_config

RUNNING = ['proxy', 'frontend', 'mail-worker', 'inbox-worker', 'backend', 'keycloak', 'ai', 'ollama']
CORE = ['postgres', 'keycloak', 'ocr', 'backend', 'frontend']


class OperationError(RuntimeError):
    pass


class Runtime:
    def __init__(self, root, settings):
        self.root = Path(root)
        self.settings = settings
        self.log = self.root / 'logs' / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3) + '.log')
        self.log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.log.touch(mode=0o600, exist_ok=False)

    def run(self, args, *, capture=False, input=None, input_file=None, output=None, check=True):
        # Commands never contain credential values. Environment remains in private env files.
        with self.log.open('ab') as log:
            log.write(('> ' + ' '.join(map(str, args)) + '\n').encode())
            result = subprocess.run(list(map(str, args)), input=input, stdin=input_file, stdout=subprocess.PIPE if capture else output or log,
                                    stderr=log, check=False)
        if check and result.returncode:
            raise OperationError(f'Befehl fehlgeschlagen (Code {result.returncode}). Geschütztes Protokoll: {self.log}')
        return result.stdout if capture else result.returncode

    def compose(self, release, *args, **kwargs):
        return self.run(['docker', 'compose', '--project-name', self.settings['project'], '--file', Path(release) / 'compose.json', *args], **kwargs)

    def prepare(self, release, release_id):
        release = Path(release)
        static, routes = proxy_config(self.settings)
        json_write(release / 'proxy/traefik.yml', static, mode=0o644)
        json_write(release / 'proxy/routes.yml', routes, mode=0o644)
        (release / 'proxy').chmod(0o755)
        json_write(release / 'compose.json', compose_config(self.root, release, self.settings, release_id))
        self.compose(release, 'config', '--quiet')

    def build(self, release):
        print('Container werden gebaut. Beim ersten Start kann dies länger dauern. Protokoll:', self.log, flush=True)
        self.compose(release, 'build', '--pull', 'postgres', 'keycloak', 'backend', 'frontend', 'ocr')
        self.compose(release, 'pull', 'proxy')
        if self.settings.get('llm_enabled'):
            self.compose(release, '--profile', 'llm', 'build', '--pull', 'ollama')

    def quiesce(self, release):
        self.compose(release, 'stop', '--timeout', '120', *RUNNING, *self.scheduled_services(release))

    def scheduled_services(self, release):
        # Old releases predate this worker; rollback/upgrade must still work.
        services = json.loads((Path(release) / 'compose.json').read_text())['services']
        return [name for name in ('retention-worker', 'notification-worker') if name in services]

    def start_database(self, release):
        self.compose(release, 'up', '-d', '--no-deps', '--no-build', '--wait', '--wait-timeout', '120', 'postgres')

    def start_core(self, release):
        self.compose(release, 'up', '-d', '--no-build', '--wait', '--wait-timeout', '360', *CORE, *(['ollama', 'ai'] if self.settings.get('llm_enabled') else []))

    def expose(self, release):
        self.compose(release, 'up', '-d', '--no-build', '--wait', '--wait-timeout', '90', 'proxy')
        self.compose(release, 'up', '-d', '--no-build', 'mail-worker', 'inbox-worker', *self.scheduled_services(release))

    def backup(self, release):
        """Caller has stopped all writers and the proxy, leaving PostgreSQL running."""
        name = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3)
        destination = self.root / 'backups' / name
        destination.mkdir(mode=0o700, parents=True)
        for folder in ('secrets', 'config', 'acme'):
            source = self.root / folder
            if any(p.is_symlink() for p in source.rglob('*')):
                raise OperationError('Keine symbolischen Links in Sicherungsdaten zulässig.')
            shutil.copytree(source, destination / folder)
        shutil.copyfile(self.root / 'ZUGANG.txt', destination / 'ZUGANG.txt')
        for database in ('rechnungen', 'keycloak'):
            path = destination / (database + '.dump')
            with path.open('xb') as stream:
                self.compose(release, 'exec', '-T', 'postgres', 'pg_dump', '-U', 'postgres', '--format=custom', '--no-owner', '--no-acl', database, output=stream)
            # Actually restore into a disposable database before trusting the copy.
            check_db = 'verify_' + secrets.token_hex(8)
            self.compose(release, 'exec', '-T', 'postgres', 'createdb', '-U', 'postgres', check_db)
            try:
                with path.open('rb') as source:
                    self.compose(release, 'exec', '-T', 'postgres', 'pg_restore', '-U', 'postgres', '--exit-on-error', '--no-owner', '--no-acl', '--dbname', check_db, input_file=source)
            finally:
                self.compose(release, 'exec', '-T', 'postgres', 'dropdb', '-U', 'postgres', '--if-exists', check_db)
        json_write(destination / 'snapshot.json', {'format': 1, 'release': Path(release).name, 'domain': self.settings['domain'], 'project': self.settings['project'], 'postgres_major': 18})
        checksums = {}
        for path in destination.rglob('*'):
            if path.is_file():
                path.chmod(0o600)
                checksums[str(path.relative_to(destination))] = file_hash(path)
        json_write(destination / 'SHA256SUMS.json', checksums)
        print('Sicherung einschließlich Probe-Wiederherstellung erfolgreich:', destination, flush=True)
        return destination

    def restore_databases(self, release, backup):
        verify_backup(backup)
        for database in ('rechnungen', 'keycloak'):
            self.compose(release, 'exec', '-T', 'postgres', 'dropdb', '-U', 'postgres', '--force', '--if-exists', database)
            self.compose(release, 'exec', '-T', 'postgres', 'createdb', '-U', 'postgres', '--owner', database, database)
            self.compose(release, 'exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-v', 'ON_ERROR_STOP=1', '-d', database,
                         '-c', f'REVOKE ALL ON DATABASE {database} FROM PUBLIC; REVOKE CREATE ON SCHEMA public FROM PUBLIC; ALTER SCHEMA public OWNER TO {database};')
            with (Path(backup) / (database + '.dump')).open('rb') as source:
                self.compose(release, 'exec', '-T', 'postgres', 'pg_restore', '-U', 'postgres', '--role', database, '--exit-on-error', '--no-owner', '--no-acl', '--dbname', database, input_file=source)

    def install_model(self, release, model):
        if model not in ('qwen3.5:2b', 'qwen3.5:4b', 'qwen3.5:9b'):
            raise OperationError('Ungeprüftes Modell.')
        self.compose(release, '--profile', 'llm', 'build', '--pull', 'ollama')
        self.compose(release, 'stop', 'ai', 'ollama')
        try:
            self.compose(release, 'up', '-d', '--no-build', '--wait', '--wait-timeout', '90', 'ollama-install')
            self.compose(release, 'exec', '-T', 'ollama-install', 'ollama', 'pull', model)
            self.compose(release, 'exec', '-T', 'ollama-install', 'sh', '-c', 'chmod -R a+rX /models')
        finally:
            self.compose(release, 'stop', 'ollama-install')
        self.settings.update(llm_enabled=True, llm_memory={'qwen3.5:2b':'4g','qwen3.5:4b':'6g','qwen3.5:9b':'12g'}[model])
        json_write(self.root / 'config/settings.json', self.settings)
        self.prepare(release, Path(release).name)
        self.compose(release, 'up', '-d', '--no-build', '--wait', '--wait-timeout', '120', 'ollama', 'ai')
        print('Modell installiert. Unter Administration → Lokale KI testen und gezielt aktivieren.')

    def harden_master(self, release):
        # Initial bootstrap only. No password or token appears in host argv/logs.
        self.compose(release, 'exec', '-T', 'keycloak', 'bash', '-ec',
            'umask 077; trap "rm -f /tmp/rechnungen-kcadm.config" EXIT; '
            '/opt/keycloak/bin/kcadm.sh config credentials --server http://localhost:8080/auth --realm master '
            '--user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$KC_BOOTSTRAP_ADMIN_PASSWORD" --config /tmp/rechnungen-kcadm.config; '
            '/opt/keycloak/bin/kcadm.sh update realms/master -f /tmp/master-policy.json --config /tmp/rechnungen-kcadm.config')

    def activate(self, release):
        temporary = self.root / ('current-' + secrets.token_hex(4))
        temporary.symlink_to('releases/' + Path(release).name, target_is_directory=True)
        temporary.replace(self.root / 'current')
        json_write(self.root / 'state.json', {'release': Path(release).name, 'postgres_major': 18, 'format': 1})

    def apply(self, release, previous=None):
        """Rollback is allowed only while the public proxy and all workers are stopped."""
        checkpoint = None
        pending = self.root / 'maintenance.json'
        if previous:
            json_write(pending, {'previous': Path(previous).name, 'target': Path(release).name, 'backup': None})
            try:
                self.quiesce(previous)
                checkpoint = self.backup(previous)
                json_write(pending, {'previous': Path(previous).name, 'target': Path(release).name, 'backup': checkpoint.name})
            except BaseException:
                # No migrations have started. Restore availability without touching data.
                self.start_core(previous)
                self.expose(previous)
                pending.unlink(missing_ok=True)
                raise
        try:
            self.start_core(release)
            if not previous:
                self.harden_master(release)
        except BaseException:
            self.quiesce(release)
            if previous and checkpoint:
                print('Interne Prüfung fehlgeschlagen. Vorherige Version und gesicherte Daten werden wiederhergestellt.', flush=True)
                self.start_database(previous)
                self.restore_databases(previous, checkpoint)
                self.start_core(previous)
                self.activate(previous)
                pending.unlink(missing_ok=True)
                self.expose(previous)
            raise
        # Commit BEFORE opening the gate. From here on automatic restore would
        # risk deleting newly accepted writes and is deliberately prohibited.
        self.activate(release)
        pending.unlink(missing_ok=True)
        self.expose(release)


def file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify_backup(path):
    path = Path(path)
    if path.is_symlink() or not path.is_dir():
        raise OperationError('Ungültige Sicherung.')
    manifest = json.loads((path / 'SHA256SUMS.json').read_text())
    actual = {str(p.relative_to(path)) for p in path.rglob('*') if p.is_file() and p != path / 'SHA256SUMS.json'}
    if set(manifest) != actual or any(p.is_symlink() for p in path.rglob('*')):
        raise OperationError('Sicherung enthält fehlende, zusätzliche oder verlinkte Dateien.')
    for name, checksum in manifest.items():
        if not re.fullmatch('[0-9a-f]{64}', checksum) or file_hash(path / name) != checksum:
            raise OperationError('Sicherung beschädigt: ' + name)
    metadata = json.loads((path / 'snapshot.json').read_text())
    if metadata.get('format') != 1 or metadata.get('postgres_major') != 18:
        raise OperationError('Sicherungsformat oder PostgreSQL-Hauptversion wird nicht unterstützt.')
    return metadata


class LocalHTTPSConnection(http.client.HTTPSConnection):
    """Reach our bound proxy without hairpin NAT, retaining public Host/SNI/trust."""
    def __init__(self, settings):
        super().__init__(settings['domain'], settings['https_port'], timeout=10, context=ssl.create_default_context())
        address = settings.get('listen_address', '0.0.0.0')
        self.connect_address = {'0.0.0.0': '127.0.0.1', '::': '::1'}.get(address, address)

    def connect(self):
        connection = socket.create_connection((self.connect_address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(connection, server_hostname=self.host)
        except BaseException:
            connection.close()
            raise


def tls_probe(settings, *, local=False):
    """A bounded response and verified TLS; local mode changes only the TCP target."""
    if local:
        connection = LocalHTTPSConnection(settings)
        try:
            connection.request('GET', '/api/v1/auth/status')
            response = connection.getresponse()
            payload = response.read(65537)
            status = response.status
        finally:
            connection.close()
    else:
        url = app_origin(settings) + '/api/v1/auth/status'
        # Fresh resolution on every attempt; never persist the current WAN address.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=10) as response:
            payload, status = response.read(65537), response.status
    if len(payload) > 65536 or status != 200:
        return False
    value = json.loads(payload)
    return isinstance(value, dict) and isinstance(value.get('configured'), bool)


def tls_ready(settings, *, attempts=24, local=False):
    """Verify trust, hostname and HTTPS application response, never suppress TLS errors."""
    for attempt in range(attempts):
        try:
            if tls_probe(settings, local=local):
                return True
        except (OSError, ValueError, http.client.HTTPException):
            pass
        if attempt + 1 < attempts:
            time.sleep(5)
    return False


def check_ports(settings):
    address = settings['listen_address']
    for port in (settings['http_port'], settings['https_port']):
        if not port:
            continue
        with socket.socket(socket.AF_INET6 if ':' in address else socket.AF_INET) as sock:
            try:
                sock.bind((address, port))
            except OSError as error:
                raise OperationError(f'Port {port} an {address} ist belegt oder nicht bindbar. Bestehenden Webserver berücksichtigen oder andere Ports wählen.') from error


def select_subnet():
    used = []
    ids = subprocess.check_output(['docker', 'network', 'ls', '-q']).decode().split()
    if ids:
        for item in json.loads(subprocess.check_output(['docker', 'network', 'inspect', *ids])):
            # Networks without an address pool (e.g. host/none) can report null.
            # Keep inspecting the remaining networks for actual subnet conflicts.
            ipam = item.get('IPAM') or {}
            for config in ipam.get('Config') or []:
                if config.get('Subnet'):
                    used.append(ipaddress.ip_network(config['Subnet']))
    if shutil.which('ip'):
        for route in json.loads(subprocess.check_output(['ip', '-j', 'route'])):
            if route.get('dst') not in (None, 'default'):
                used.append(ipaddress.ip_network(route['dst'], strict=False))
    for _ in range(512):
        candidate = ipaddress.ip_network(f'10.{secrets.randbelow(55)+200}.{secrets.randbelow(256)}.0/24')
        if not any(candidate.overlaps(n) for n in used):
            return str(candidate)
    raise OperationError('Kein freies internes /24-Netz gefunden. --subnet mit freiem privatem Netz angeben.')


def ensure_docker(install=False):
    if not shutil.which('docker'):
        if not install:
            raise OperationError('Docker fehlt. Installer mit --install-docker starten oder Docker Engine und Compose v2 selbst bereitstellen.')
        install_docker()
    try:
        version = subprocess.check_output(['docker', 'compose', 'version', '--short'], stderr=subprocess.DEVNULL).decode().strip().lstrip('v')
        numbers = tuple(int(v) for v in version.split('-')[0].split('.')[:3])
        if numbers < (2, 30, 0):
            raise OperationError('Docker Compose ab 2.30 benötigt (sichere unveränderte env-Dateien). Bitte Compose aktualisieren.')
        subprocess.run(['docker', 'info'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        context = json.loads(subprocess.check_output(['docker', 'context', 'inspect']))[0]
        if not context['Endpoints']['docker']['Host'].startswith('unix://') or os.environ.get('DOCKER_HOST', '').startswith(('tcp:', 'ssh:')):
            raise OperationError('Installer benötigt einen lokalen Docker-Daemon mit Unix-Socket.')
    except subprocess.CalledProcessError as error:
        raise OperationError('Docker Engine/Compose ist nicht verfügbar. Dienst und Berechtigungen prüfen.') from error


def install_docker():
    """Official signed APT repository, no downloaded shell execution or package removal."""
    values = {}
    for line in Path('/etc/os-release').read_text().splitlines():
        key, sep, value = line.partition('=')
        if sep: values[key] = value.strip('"')
    distro, version = values.get('ID'), values.get('VERSION_CODENAME')
    if (distro, version) not in {('debian','bookworm'),('debian','trixie'),('ubuntu','noble'),('ubuntu','resolute')}:
        raise OperationError('Automatische Docker-Installation unterstützt Debian 12/13 und Ubuntu 24.04/26.04. Auf anderen Systemen Docker selbst bereitstellen.')
    def run(args, **kwargs): subprocess.run(args, check=True, **kwargs)
    for name in ('docker.io', 'docker-compose', 'podman-docker', 'containerd', 'runc'):
        result = subprocess.run(['dpkg-query', '-W', '-f=${Status}', name], capture_output=True)
        if b'install ok installed' in result.stdout:
            raise OperationError('Vorhandene Container-Pakete werden nicht automatisch ersetzt: ' + name)
    env = {**os.environ, 'DEBIAN_FRONTEND': 'noninteractive', 'NEEDRESTART_MODE': 'l'}
    apt = ['apt-get', '-o', 'DPkg::Lock::Timeout=120']
    run(apt + ['update'], env=env)
    run(apt + ['install', '-y', '--no-remove', '--no-install-recommends', 'ca-certificates', 'curl', 'gnupg'], env=env)
    key_path = Path('/etc/apt/keyrings/rechnungen-docker.asc')
    key_path.parent.mkdir(mode=0o755, exist_ok=True)
    with urllib.request.urlopen(f'https://download.docker.com/linux/{distro}/gpg', timeout=30) as response:
        key = response.read(65537)
    if len(key) > 65536:
        raise OperationError('Ungültiger Docker-Repository-Schlüssel.')
    result = subprocess.check_output(['gpg', '--batch', '--show-keys', '--with-colons'], input=key)
    fingerprints = [line.split(b':')[9] for line in result.splitlines() if line.startswith(b'fpr:')]
    if b'9DC858229FC7DD38854AE2D88D81803C0EBFCD88' not in fingerprints:
        raise OperationError('Docker-Repository-Schlüssel stimmt nicht mit dem geprüften Schlüssel überein.')
    private_write(key_path, key.decode(), mode=0o644)
    arch = subprocess.check_output(['dpkg', '--print-architecture']).decode().strip()
    if arch not in ('amd64', 'arm64'):
        raise OperationError('Unterstützt werden amd64 und arm64.')
    private_write('/etc/apt/sources.list.d/rechnungen-docker.sources',
        f'Types: deb\nURIs: https://download.docker.com/linux/{distro}\nSuites: {version}\nComponents: stable\nArchitectures: {arch}\nSigned-By: {key_path}\n', mode=0o644)
    run(apt + ['update'], env=env)
    run(apt + ['install', '-y', '--no-remove', 'docker-ce', 'docker-ce-cli', 'containerd.io', 'docker-buildx-plugin', 'docker-compose-plugin'], env=env)
    run(['systemctl', 'enable', '--now', 'docker'])
