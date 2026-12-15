"""Interactive Linux installer and conservative updater for sh rechnungen.zip."""
import argparse
import fcntl
import getpass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import sys
import zipfile

from installer import automatic
from installer.github import update as github_update
from installer.bundle import extract_sources, inspect_bundle
from installer.configuration import DNS_PROVIDERS, app_origin, dns_credentials, initialize, json_write, private_write, validate
from installer.runtime import OperationError, Runtime, check_ports, ensure_docker, select_subnet, tls_ready, verify_backup


def ask(label, default=None, *, secret=False, noninteractive=False):
    if noninteractive:
        if default is not None:
            return default
        raise ValueError('Angabe fehlt: ' + label)
    value = (getpass.getpass if secret else input)(label + (f' [{default}]' if default is not None else '') + ': ').strip()
    if not value and default is not None:
        return default
    if not value:
        raise ValueError('Angabe fehlt: ' + label)
    return value


def parser():
    p = argparse.ArgumentParser(description='Rechnungsverwaltung installieren und aktualisieren. Start: sudo sh rechnungen.zip')
    p.add_argument('command', nargs='?', default='auto', choices=['auto', 'install', 'update', 'update-github', 'check-update', 'auto-update', 'start', 'status', 'backup', 'restore', 'recover', 'admin-access', 'llm-install', 'check', 'plan'])
    p.add_argument('action', nargs='?', choices=['on', 'off', 'status'], help='Nur für auto-update, Standard: status')
    p.add_argument('--auto-update', action=argparse.BooleanOptionalAction, default=None,
                   help='Stabile GitHub-Updates täglich um 04:00 Uhr installieren (Standard bei Neuinstallation)')
    p.add_argument('--timezone', help='Update-Zeitzone, z. B. Europe/Berlin oder local für die Serverzeitzone')
    p.add_argument('--scheduled', action='store_true', help=argparse.SUPPRESS)
    p.add_argument('--expected-current', help=argparse.SUPPRESS)
    p.add_argument('--model', choices=['qwen3.5:2b','qwen3.5:4b','qwen3.5:9b'], default='qwen3.5:2b')
    p.add_argument('--directory', type=Path, default=Path('/opt/drk-rechnungen'))
    p.add_argument('--domain', help='Fester öffentlicher DNS- oder DynDNS-Name, ohne https:// oder Port')
    p.add_argument('--email', help="E-Mail für Let's Encrypt")
    p.add_argument('--http-port', type=int, help='HTTP-Port, Standard 80; 0 deaktiviert HTTP (nur DNS-Prüfung)')
    p.add_argument('--https-port', type=int, help='HTTPS-Port, Standard 443')
    p.add_argument('--listen-address', default=None, help='Host-Bindeadresse; Standard 0.0.0.0')
    p.add_argument('--challenge', choices=['http', 'dns'])
    p.add_argument('--http-80-forwarded', action='store_true', help='Bestätigt: öffentlicher Port 80 wird auf den gewählten HTTP-Port weitergeleitet')
    p.add_argument('--dns-provider', choices=list(DNS_PROVIDERS))
    p.add_argument('--dns-env', type=Path, help='Private VAR=WERT-Datei mit DNS-Zugangsdaten')
    p.add_argument('--admin-cidr', action='append', help='Vertrauenswürdige IP/VPN-Netz für Keycloak-Administration, mehrfach möglich')
    p.add_argument('--admin-from-ssh', action='store_true', help='Aktuelle SSH-Client-IP ausdrücklich als Keycloak-Admin-IP übernehmen; bei admin-access wird die bisherige Liste ersetzt')
    p.add_argument('--subnet', help='Freies privates IPv4-/24-Netz für den internen Proxy')
    p.add_argument('--install-docker', action='store_true', help='Fehlendes Docker aus dem offiziellen signierten APT-Repository installieren')
    p.add_argument('--accept-acme-terms', action='store_true', help='Betreiber akzeptiert die aktuellen Bedingungen von Let’s Encrypt (https://letsencrypt.org/repository/)')
    p.add_argument('--non-interactive', action='store_true')
    p.add_argument('--backup', help='Name einer Sicherung unter dem Installationsverzeichnis')
    p.add_argument('--confirm-restore', help='Öffentlicher DNS-Name zur ausdrücklichen Bestätigung der Datenwiederherstellung')
    return p


def ssh_admin_cidr():
    """Use the explicitly requested SSH peer, never the app's DynDNS server address."""
    parts = os.environ.get('SSH_CONNECTION', '').split()
    if len(parts) != 4:
        raise ValueError('Keine SSH-Verbindung erkannt. --admin-cidr mit der eigenen aktuellen IP oder dem VPN-Netz angeben.')
    try:
        address = ipaddress.ip_address(parts[0])
        ipaddress.ip_address(parts[2])
        if any(not 1 <= int(port) <= 65535 for port in (parts[1], parts[3])):
            raise ValueError()
        if address.is_unspecified or address.is_loopback or address.is_multicast or address.is_link_local:
            raise ValueError()
    except ValueError:
        raise ValueError('SSH-Client-Adresse ist nicht als Admin-IP geeignet. --admin-cidr mit der eigenen IP oder dem VPN-Netz angeben.') from None
    return str(ipaddress.ip_network(address))


def admin_networks(args):
    networks = list(args.admin_cidr or [])
    if args.admin_from_ssh:
        networks.append(ssh_admin_cidr())
    return networks


def options(args, subnet):
    domain = args.domain or ask('Fester DNS-/DynDNS-Name der Anwendung (z. B. verein.dyn.example.de)', noninteractive=args.non_interactive)
    if not args.non_interactive:
        print('Eine wechselnde öffentliche IP ist erlaubt. Bei DynDNS hält Ihr Router oder DynDNS-Client diesen Namen aktuell; Keycloak verwendet dauerhaft den Namen.')
    email = args.email or ask('E-Mail-Adresse für Zertifikate', noninteractive=args.non_interactive)
    http_port = args.http_port if args.http_port is not None else int(ask('HTTP-Port (0 = deaktiviert)', '80', noninteractive=args.non_interactive))
    https_port = args.https_port if args.https_port is not None else int(ask('HTTPS-Port', '443', noninteractive=args.non_interactive))
    challenge = args.challenge or ask('Zertifikatsprüfung: http (öffentlicher Port 80) oder dns (freie Ports)', 'http' if http_port == 80 else 'dns', noninteractive=args.non_interactive)
    dns_provider = args.dns_provider
    if challenge == 'dns' and not dns_provider:
        print('DNS-Anbieter: ' + ', '.join(DNS_PROVIDERS))
        dns_provider = ask('DNS-Anbieter', noninteractive=args.non_interactive)
    admin_cidrs = admin_networks(args)
    if not admin_cidrs:
        remote = os.environ.get('SSH_CONNECTION', '').split(' ')[0]
        try:
            remote = str(ipaddress.ip_address(remote))
        except ValueError:
            remote = None
        admin_cidrs = [ask('IP des Admin-Geräts oder VPN-Netz (nicht die DynDNS-Adresse des Servers)', remote, noninteractive=args.non_interactive)]
    return validate({'domain': domain, 'email': email, 'http_port': http_port, 'https_port': https_port,
                     'challenge': challenge, 'dns_provider': dns_provider, 'http_80_forwarded': args.http_80_forwarded,
                     'listen_address': args.listen_address or '0.0.0.0', 'admin_cidrs': admin_cidrs, 'subnet': args.subnet or subnet})


def update_options(args, manifest):
    enabled = args.auto_update
    if not automatic.supported(manifest):
        if enabled:
            raise ValueError('Automatische Updates benötigen ein stabiles Release mit GitHub-Quelle.')
        enabled = False
    if enabled is None:
        answer = ask('Stabile GitHub-Updates täglich um 04:00 Uhr automatisch installieren? '
                     'Die App ist dabei kurz nicht erreichbar. (ja/nein)', 'ja', noninteractive=args.non_interactive)
        if answer.lower() not in ('ja', 'j', 'nein', 'n'):
            raise ValueError('Bitte ja oder nein für automatische Updates angeben.')
        enabled = answer.lower() in ('ja', 'j')
    zone = args.timezone
    if enabled and zone is None:
        zone = ask('Zeitzone für Updates (local = Serverzeitzone, z. B. Europe/Berlin für deutsche Ortszeit)',
                   'local', noninteractive=args.non_interactive)
    return {'auto_update': enabled, 'update_timezone': automatic.zone_name(zone if zone is not None else 'local')}


def collect_dns(args, settings):
    if settings['challenge'] != 'dns':
        return {}
    provider = settings['dns_provider']
    if args.dns_env:
        if args.dns_env.is_symlink() or args.dns_env.stat().st_size > 65536:
            raise ValueError('DNS-Datei muss eine kleine reguläre Datei sein.')
        if args.dns_env.stat().st_mode & 0o077:
            raise ValueError('DNS-Datei ist nicht privat. Zuerst chmod 600 auf diese Datei anwenden.')
        return dns_credentials(provider, args.dns_env.read_text())
    values = {}
    print('DNS-Zugangsdaten bleiben ausschließlich im privaten Proxy-Environment. Möglichst nur DNS-Rechte für diese Zone vergeben.')
    print('Anleitung: https://go-acme.github.io/lego/dns/' + provider + '/')
    for key in DNS_PROVIDERS[provider][0]:
        values[key] = ask(key, secret=True, noninteractive=args.non_interactive)
    return dns_credentials(provider, ''.join(k + '=' + v + '\n' for k, v in values.items()))


def safe_root(path):
    if not path.is_absolute() or not re.fullmatch(r'/[A-Za-z0-9_./-]+', str(path)) or '..' in path.parts or str(path) in ('/', '/opt', '/etc', '/var', '/usr', '/home', '/root'):
        raise ValueError('Eigenes absolutes Installationsverzeichnis ohne Leerzeichen wählen, z. B. /opt/drk-rechnungen.')
    if any(p.is_symlink() for p in [path, *path.parents]):
        raise ValueError('Installationspfad darf keine symbolischen Links enthalten.')
    for parent in path.parents:
        if parent.exists() and (parent.stat().st_uid != os.getuid() or (parent.stat().st_mode & 0o022 and not parent.stat().st_mode & 0o1000)):
            raise ValueError('Übergeordnete Installationsverzeichnisse müssen root gehören und vor Änderungen durch andere Benutzer geschützt sein.')
    if path.exists() and (path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022):
        raise ValueError('Installationsverzeichnis muss root gehören und darf nicht für andere Benutzer schreibbar sein.')
    return path


def current_release(root):
    link = root / 'current'
    if not link.exists():
        return None
    resolved = link.resolve(strict=True)
    if resolved.parent != (root / 'releases').resolve() or not re.fullmatch('[a-z0-9][a-z0-9._-]{0,79}', resolved.name):
        raise OperationError('Ungültiger aktueller Release-Pfad.')
    return resolved


def report_https(settings, *, attempts=1):
    ok = tls_ready(settings, attempts=attempts, local=True)
    print('Lokales HTTPS mit gültigem Zertifikat für ' + settings['domain'] + ': ' + ('erfolgreich geprüft' if ok else 'NICHT erfolgreich geprüft'))
    if not ok:
        return False
    if tls_ready(settings, attempts=1):
        print('Zugriff über den DNS-Namen vom Server: erfolgreich. Zusätzlich von außen, z. B. über Mobilfunk, prüfen.')
    else:
        print('HINWEIS: Zugriff über den DNS-Namen vom Server nicht bestätigt. Mögliche Ursachen: DNS noch nicht aktualisiert, '
              'fehlendes NAT-Loopback, Portweiterleitung oder AAAA-Eintrag. Die lokale HTTPS-Prüfung ersetzt keinen externen Test. '
              'Bitte über Mobilfunk prüfen; im Vereinsnetz bei Bedarf Split-DNS einrichten.')
    return True


def finish(runtime, release):
    print('Dienste gestartet. Lokales HTTPS und Zertifikat werden geprüft (DNS/Erstausstellung kann einige Minuten dauern).', flush=True)
    if not report_https(runtime.settings, attempts=24):
        raise OperationError('Dienste laufen, aber lokales HTTPS mit gültigem Zertifikat ist noch nicht erfolgreich geprüft. DNS/AAAA, Portweiterleitung und ACME prüfen. '
                             'Es wurde kein unsicherer Zertifikats-Fallback aktiviert. Nach Korrektur: rechnungen status bzw. start. Protokoll: ' + str(runtime.log))
    print('\nInstallation lokal betriebsbereit. Öffentliche Adresse: ' + app_origin(runtime.settings))
    print('Ersteinrichtung: ' + app_origin(runtime.settings) + '/einrichtung')
    print('Vertrauliche Zugangsdaten: ' + str(runtime.root / 'ZUGANG.txt'))
    print('Betriebsbefehle: ' + str(runtime.root / 'rechnungen') + ' status | backup | start')
    automatic.status(runtime.root, runtime.settings)
    print('Zertifikate werden automatisch erneuert. GitHub-Update: sudo ' + str(runtime.root / 'rechnungen') + ' update')


def restore(runtime, name, *, confirmed=False, recovery=False):
    if not name or not re.fullmatch(r'[A-Za-z0-9_-]+', name):
        raise ValueError('--backup muss den Namen einer vorhandenen Sicherung enthalten.')
    backup = runtime.root / 'backups' / name
    metadata = verify_backup(backup)
    if metadata['domain'] != runtime.settings['domain'] or metadata['project'] != runtime.settings['project']:
        raise OperationError('Sicherung gehört zu einer anderen Installation.')
    release = runtime.root / 'releases' / metadata['release']
    if release.parent != runtime.root / 'releases' or not (release / 'compose.json').is_file():
        raise OperationError('Zur Sicherung gehörendes Release fehlt.')
    if not confirmed:
        raise OperationError('Wiederherstellung muss ausdrücklich bestätigt werden.')
    previous = current_release(runtime.root)
    if previous: runtime.quiesce(previous)
    # Preserve the pre-restore data as another verified backup before replacement.
    if previous and not recovery: runtime.backup(previous)
    json_write(runtime.root / 'maintenance.json', {'kind':'restore', 'previous':previous.name if previous else release.name, 'target':release.name, 'backup':name})
    runtime.start_database(previous or release)
    runtime.restore_databases(previous or release, backup)
    for folder in ('secrets', 'config', 'acme'):
        for source in (backup / folder).rglob('*'):
            target = runtime.root / folder / source.relative_to(backup / folder)
            if source.is_dir():
                target.mkdir(mode=0o700, exist_ok=True, parents=True)
            else:
                private_write(target, source.read_text(), mode=0o644 if folder == 'secrets' and (source.parent.name == 'realm' or source.name == 'master-policy.json') else 0o600)
    private_write(runtime.root / 'ZUGANG.txt', (backup / 'ZUGANG.txt').read_text())
    (runtime.root / 'secrets/realm').chmod(0o755)
    os.chown(runtime.root / 'acme', 65532, 65532)
    os.chown(runtime.root / 'acme/acme.json', 65532, 65532)
    runtime.settings = json.loads((runtime.root / 'config/settings.json').read_text())
    runtime.prepare(release, release.name)
    runtime.start_core(release)
    runtime.activate(release)
    (runtime.root / 'maintenance.json').unlink(missing_ok=True)
    runtime.expose(release)
    return release


def recover(runtime):
    pending = runtime.root / 'maintenance.json'
    if not pending.exists():
        raise OperationError('Keine unterbrochene Wartung vorhanden.')
    data = json.loads(pending.read_text())
    if data.get('kind') == 'restore':
        return restore(runtime, data['backup'], confirmed=True, recovery=True)
    previous = runtime.root / 'releases' / data['previous']
    target = runtime.root / 'releases' / data['target']
    for path in (previous, target):
        if not re.fullmatch('[a-z0-9][a-z0-9._-]{0,79}', path.name) or path.parent != runtime.root / 'releases':
            raise OperationError('Ungültiger Wiederanlaufpfad.')
    runtime.quiesce(target)
    if data['backup']:
        if not re.fullmatch('[A-Za-z0-9_-]+', data['backup']): raise OperationError('Ungültige Sicherung.')
        runtime.start_database(previous)
        runtime.restore_databases(previous, runtime.root / 'backups' / data['backup'])
    runtime.start_core(previous)
    runtime.activate(previous)
    pending.unlink()
    runtime.expose(previous)
    return previous


def main():
    args = parser().parse_args()
    try:
        if args.action and args.command != 'auto-update':
            raise ValueError('on, off und status sind nur mit auto-update zulässig.')
        if args.auto_update is not None and args.command not in ('plan', 'install', 'auto'):
            raise ValueError('Für bestehende Installationen auto-update on oder auto-update off verwenden.')
        if args.timezone is not None and args.command not in ('plan', 'install', 'auto') and args.action != 'on':
            raise ValueError('Zeitzone bei der Installation oder mit auto-update on --timezone angeben.')
        if args.scheduled and args.command not in ('update-github', 'update'):
            raise ValueError('Ungültiger geplanter Aufruf.')
        archive = Path(sys.argv[0]).resolve()
        manifest = inspect_bundle(archive)
        if args.command == 'check':
            print('Paketprüfung erfolgreich:', manifest['release'])
            print('Quellstand:', manifest['commit'], '· Dateien:', len(manifest['files']))
            with archive.open('rb') as stream:
                print('SHA-256:', hashlib.file_digest(stream, 'sha256').hexdigest())
            return
        if args.command == 'plan':
            settings = options(args, '10.250.250.0/24')
            print(json.dumps({'application': app_origin(settings), 'ports': [p for p in (settings['http_port'], settings['https_port']) if p],
                              'certificate_challenge': settings['challenge'], 'keycloak_admin_networks': settings['admin_cidrs'],
                              'internal_services_published': False, **update_options(args, manifest)}, indent=2))
            return
        if sys.platform != 'linux' or os.getuid() != 0:
            raise OperationError('Installation/Updates auf dem Linux-Webserver als root starten: sudo sh rechnungen.zip. check/plan funktionieren auch ohne root.')
        root = safe_root(args.directory)
        if root.exists() and not (root / 'config/settings.json').exists() and any(p.name != '.installer.lock' for p in root.iterdir()):
            raise OperationError('Ziel enthält fremde oder unvollständige Dateien. Eigenes leeres Installationsverzeichnis wählen.')
        if args.command in ('update-github', 'check-update'):
            current = current_release(root)
            if not current or not (root / 'config/settings.json').is_file():
                raise OperationError('Noch keine aktive Installation vorhanden.')
            if (root / 'maintenance.json').exists():
                raise OperationError('Unterbrochene Wartung erkannt. Zuerst recover ausführen.')
            if args.scheduled:
                settings = json.loads((root / 'config/settings.json').read_text())
                if settings.get('auto_update') is not True:
                    print('Automatische Updates deaktiviert. Kein Download.')
                    return
            github_update(root, current, check_only=args.command == 'check-update', scheduled=args.scheduled)
            return
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        root.chmod(0o700)
        with (root / '.installer.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise OperationError('Eine andere Installation/Sicherung läuft bereits.') from None
            exists = (root / 'config/settings.json').exists()
            command = ('update' if exists else 'install') if args.command == 'auto' else args.command
            if command == 'install' and exists:
                raise OperationError('Installation existiert. update oder start verwenden; Zugangsdaten bleiben erhalten.')
            if command != 'install' and not exists:
                raise OperationError('Noch nicht installiert. Zuerst install ausführen.')
            if command == 'auto-update':
                settings = json.loads((root / 'config/settings.json').read_text())
                if args.action == 'on':
                    current = current_release(root)
                    if not current or (root / 'maintenance.json').exists():
                        raise OperationError('Automatische Updates benötigen eine betriebsbereite Installation.')
                    if not automatic.supported(inspect_bundle(current / 'rechnungen.zip')):
                        raise OperationError('Automatische Updates benötigen ein stabiles Release mit GitHub-Quelle.')
                    automatic.configure(root, settings, True, args.timezone)
                elif args.action == 'off':
                    automatic.configure(root, settings, False)
                automatic.status(root, settings, details=True)
                return
            if exists and (args.auto_update is not None or args.timezone is not None):
                raise ValueError('Bestehenden Zeitplan mit auto-update on oder auto-update off ändern.')
            if exists:
                settings = json.loads((root / 'config/settings.json').read_text())
                # The operator may have disabled the timer during the download.
                if args.scheduled and settings.get('auto_update') is not True:
                    print('Automatische Updates inzwischen deaktiviert. Keine Installation.')
                    return
            install_docker = args.install_docker
            if not shutil.which('docker') and not install_docker and not args.non_interactive:
                install_docker = ask('Docker aus offiziellem Repository installieren? ja/nein', 'ja') == 'ja'
            ensure_docker(install_docker)
            if command == 'install':
                settings = options(args, args.subnet or select_subnet())
                settings.update(update_options(args, manifest))
                if settings['auto_update']:
                    automatic.require_host()
                print('Öffentlicher Zugang:', app_origin(settings), '| Nur Proxy-Ports:', settings['http_port'] or 'kein HTTP', settings['https_port'])
                if not args.accept_acme_terms:
                    if args.non_interactive or ask('Bedingungen von Let’s Encrypt akzeptieren? https://letsencrypt.org/repository/ – ja/nein', 'nein') != 'ja':
                        raise OperationError('Zertifikatsausstellung benötigt die Zustimmung des Betreibers zu den Let’s-Encrypt-Bedingungen.')
                check_ports(settings)
                dns = collect_dns(args, settings)
                settings = initialize(root, settings, dns)
                (root / 'acme').mkdir(mode=0o700)
                private_write(root / 'acme/acme.json', '{}\n')
                os.chown(root / 'acme', 65532, 65532)
                os.chown(root / 'acme/acme.json', 65532, 65532)
            else:
                validate(settings)
                if command != 'admin-access' and (args.admin_from_ssh or any(v is not None for v in (args.domain, args.email, args.http_port, args.https_port, args.dns_provider, args.dns_env, args.challenge, args.listen_address, args.subnet, args.admin_cidr))):
                    raise OperationError('Updates ändern keine Domain, Ports oder Zugangsdaten. Bestehende Einstellungen werden erhalten.')
            runtime = Runtime(root, settings)
            current = current_release(root)
            if args.expected_current and (not current or current.name != args.expected_current):
                raise OperationError('Aktive Version während des Downloads geändert. Update erneut prüfen.')
            if (root / 'maintenance.json').exists() and command not in ('recover', 'status'):
                raise OperationError('Unterbrochene Wartung erkannt. Zuerst recover ausführen; öffentliche Dienste bleiben gestoppt.')
            if command == 'status':
                if (root / 'maintenance.json').exists():
                    raise OperationError('Unterbrochene Wartung: recover ausführen, keine Dienste manuell veröffentlichen.')
                if current:
                    automatic.status(root, settings)
                    print('Aktives Release:', current.name)
                    runtime.compose(current, 'ps', '--all', output=sys.stdout)
                    ok = report_https(settings)
                    if not ok: raise OperationError('HTTPS nicht betriebsbereit.')
                else:
                    raise OperationError('Installation noch nicht abgeschlossen; Paket erneut starten.')
                return
            if command in ('backup', 'start', 'admin-access', 'llm-install') and current is None:
                raise OperationError('Noch kein betriebsbereites Release vorhanden; Paket erneut starten.')
            if command == 'backup':
                runtime.quiesce(current)
                try: runtime.backup(current)
                finally:
                    runtime.start_core(current)
                    runtime.expose(current)
                return
            if command == 'llm-install':
                print('Die lokale KI ist experimentell. Prüfen Sie Vorschläge und Budgetzuordnungen am Original.')
                runtime.install_model(current, args.model)
                return
            if command == 'admin-access':
                networks = admin_networks(args)
                if not networks: raise ValueError('--admin-cidr oder --admin-from-ssh angeben.')
                settings = validate({**settings, 'admin_cidrs': networks})
                json_write(root / 'config/settings.json', settings)
                runtime.settings = settings
                runtime.prepare(current, current.name)
                print('Admin-Netze ersetzt durch: ' + ', '.join(settings['admin_cidrs']))
                print('Die Proxy-Dateikonfiguration wird automatisch neu geladen. Bei erneutem IP-Wechsel diesen Befehl wiederholen oder ein festes VPN-Netz verwenden.')
                return
            if command == 'restore':
                confirmed = args.confirm_restore == settings['domain']
                if not confirmed and not args.non_interactive:
                    confirmed = ask('ACHTUNG: Daten werden durch Sicherung ersetzt. Zur Bestätigung DNS-Namen eingeben') == settings['domain']
                current = restore(runtime, args.backup, confirmed=confirmed)
            elif command == 'recover':
                current = recover(runtime)
            elif command == 'start':
                runtime.start_core(current)
                runtime.expose(current)
            else:
                if current and current.name == manifest['release']:
                    print('Dieses Release ist bereits installiert; vorhandene Dienste werden geprüft/gestartet.')
                    runtime.start_core(current)
                    runtime.expose(current)
                else:
                    if shutil.disk_usage(root).free < 8 * 1024**3:
                        raise OperationError('Mindestens 8 GiB freier Platz im Installationsverzeichnis erforderlich; für einen Erst-Build 30 GiB oder mehr einplanen.')
                    release = root / 'releases' / manifest['release']
                    if not release.exists():
                        release.mkdir(parents=True, mode=0o700)
                        extract_sources(archive, release / 'src')
                        shutil.copyfile(archive, release / 'rechnungen.zip')
                    elif not (release / 'rechnungen.zip').exists() or inspect_bundle(release / 'rechnungen.zip') != manifest:
                        raise OperationError('Unvollständiges oder abweichendes Release-Verzeichnis. Verzeichnis prüfen, nicht automatisch überschreiben.')
                    runtime.prepare(release, manifest['release'])
                    runtime.build(release)
                    runtime.apply(release, current)
                    current = release
            with zipfile.ZipFile(archive) as package:
                private_write(root / 'rechnungen', package.read('installer/rechnungen.sh').decode(), mode=0o700)
            if command in ('restore', 'recover'):
                # A restored snapshot must not re-enable a timer or immediately
                # reinstall a release the operator deliberately rolled back.
                if settings.get('auto_update') or runtime.settings.get('auto_update'):
                    automatic.configure(root, runtime.settings, False)
            else:
                automatic.sync(root, runtime.settings, manifest, restart=command in ('install', 'start'))
            finish(runtime, current)
    except (ValueError, OSError, OperationError, zipfile.BadZipFile) as error:
        print('\nFEHLER: ' + str(error), file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        print('\nAbgebrochen. Vor erneutem Update auf eine unterbrochene Wartung prüfen (status/recover).', file=sys.stderr)
        raise SystemExit(130) from None


if __name__ == '__main__':
    main()
