"""Host-side schedule for the installed updater. No Docker socket in the app."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from installer.configuration import json_write, private_write
from installer.github import repository_name
from installer.runtime import OperationError

UNIT_DIR = Path('/etc/systemd/system')


def zone_name(name):
    if name == 'local':
        return name
    # Only a zone identifier can enter OnCalendar, never a free-form expression.
    if not isinstance(name, str) or not re.fullmatch(r'UTC|[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)+', name):
        raise ValueError('Zeitzone als local, UTC oder z. B. Europe/Berlin angeben.')
    try:
        ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError('Unbekannte Zeitzone. Mit timedatectl list-timezones prüfen.') from None
    return name


def supported(manifest):
    if manifest.get('development') is not False or not manifest.get('repository'):
        return False
    repository_name(manifest['repository'])
    return True


def require_host():
    if not Path('/run/systemd/system').is_dir() or not shutil.which('systemctl'):
        raise OperationError('Automatische Updates benötigen systemd. Für manuelle Updates mit --no-auto-update installieren.')


def unit_name(root):
    # Independent installations must never modify one another's timers.
    return 'drk-rechnungen-' + hashlib.sha256(str(root).encode()).hexdigest()[:10] + '-update'


def units(root, zone):
    name = unit_name(root)
    schedule = '*-*-* 04:00:00'
    if zone_name(zone) != 'local':
        schedule += ' ' + zone
    return {
        name + '.service': f"""[Unit]
Description=Rechnungsverwaltung aktualisieren
After=network-online.target docker.service
Wants=network-online.target
ConditionPathExists={root}/rechnungen
ConditionPathExists=!{root}/maintenance.json

[Service]
Type=oneshot
# The unprivileged proxy reads the explicitly public 0644 configuration files.
UMask=0022
ExecStart={root}/rechnungen update --scheduled --non-interactive
""",
        name + '.timer': f"""[Unit]
Description=Rechnungsverwaltung täglich um 04:00 Uhr aktualisieren

[Timer]
OnCalendar={schedule}
AccuracySec=1s
Persistent=false

[Install]
WantedBy=timers.target
"""}


def systemctl(*args, probe=False):
    result = subprocess.run(['systemctl', '--no-pager', *args], check=False)
    if result.returncode and not probe:
        raise OperationError('systemctl ' + ' '.join(args) + ' fehlgeschlagen. Zeitplan mit auto-update status prüfen.')
    return result.returncode == 0


def configure(root, settings, enabled, timezone=None):
    """Caller owns the installer lock. Fail closed even if systemctl fails."""
    timer = unit_name(root) + '.timer'
    path = root / 'config/settings.json'
    if not enabled:
        # Even a pending download rechecks this flag under the lock before applying.
        settings['auto_update'] = False
        json_write(path, settings)
        if (UNIT_DIR / timer).exists():
            require_host()
            systemctl('disable', '--now', timer)
        return
    zone = zone_name(settings.get('update_timezone', 'local') if timezone is None else timezone)
    require_host()
    # Do not let a half-configured timer run after a failed change of zone.
    if settings.get('auto_update') is True:
        settings['auto_update'] = False
        json_write(path, settings)
    for filename, content in units(root, zone).items():
        private_write(UNIT_DIR / filename, content, mode=0o644)
    systemctl('daemon-reload')
    systemctl('enable', timer)
    # enable --now alone would not reload the schedule of a running timer.
    systemctl('restart', timer)
    settings.update(auto_update=True, update_timezone=zone)
    json_write(path, settings)


def sync(root, settings, manifest, *, restart=False):
    """Refresh changed unit definitions without restarting a running update."""
    if settings.get('auto_update') is not True:
        return
    if not supported(manifest):
        configure(root, settings, False)
        return
    definitions = units(root, settings.get('update_timezone', 'local'))
    if restart or any(not (UNIT_DIR / name).is_file() or (UNIT_DIR / name).read_text() != content
                      for name, content in definitions.items()):
        configure(root, settings, True)


def status(root, settings, *, details=False):
    name = unit_name(root)
    timer = name + '.timer'
    if settings.get('auto_update') is not True:
        print('Automatische Updates: deaktiviert. Aktivieren mit sudo ' + str(root / 'rechnungen') + ' auto-update on')
        return
    zone = settings.get('update_timezone', 'local')
    print('Automatische Updates: täglich um 04:00 Uhr (' + ('Serverzeitzone' if zone == 'local' else zone) + ').', flush=True)
    if details:
        require_host()
        print('Protokoll: sudo journalctl -u ' + name + '.service', flush=True)
        if not (systemctl('is-enabled', '--quiet', timer, probe=True)
                and systemctl('is-active', '--quiet', timer, probe=True)):
            raise OperationError('Der Zeitplan ist nicht aktiv. Mit auto-update on erneut einrichten.')
        systemctl('list-timers', '--all', timer)
        systemctl('show', name + '.service', '--property=Result')
