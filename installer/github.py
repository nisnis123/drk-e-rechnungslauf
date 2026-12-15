"""Fetch the latest stable installer from the repository of the installed package."""
import hashlib
import http.client
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from installer.bundle import inspect_bundle

MAX_DOWNLOAD = 100 * 1024 * 1024
HOSTS = {'api.github.com', 'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}


def repository_name(value):
    if (not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}', value)
            or value.split('/')[1] in ('.', '..')):
        raise ValueError('Keine gültige GitHub-Quelle hinterlegt. Einmalig mit dem offiziellen Release-Paket aktualisieren.')
    return value


class GitHubRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        if target.scheme != 'https' or target.netloc not in HOSTS:
            raise ValueError('Unerwartete Weiterleitung beim GitHub-Download.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    request = urllib.request.Request(url, headers={'User-Agent': 'Rechnungen-Updater', 'Accept-Encoding': 'identity'})
    try:
        with urllib.request.build_opener(GitHubRedirects()).open(request, timeout=45) as response:
            if response.status != 200:
                raise ValueError('Unvollständige GitHub-Antwort.')
            data = response.read(limit + 1)
    except urllib.error.HTTPError as error:
        raise ValueError(f'GitHub meldet HTTP {error.code}. Öffentliches Release, Erreichbarkeit und API-Limit prüfen.') from None
    except (OSError, http.client.HTTPException):
        raise ValueError('GitHub-Download fehlgeschlagen. Netzwerk und Zertifikate prüfen.') from None
    if len(data) > limit:
        raise ValueError('GitHub-Download überschreitet die erlaubte Größe.')
    return data


def download(repository, destination, *, installed_version=None):
    repository_name(repository)
    info = json.loads(fetch(f'https://api.github.com/repos/{repository}/releases/latest', 1024 * 1024))
    if (not isinstance(info, dict) or info.get('draft') is not False or info.get('prerelease') is not False
            or not isinstance(info.get('assets'), list)
            or not re.fullmatch(r'v[0-9]{4}\.[0-9]{2}\.[0-9]{2}-[a-f0-9]{12}', str(info.get('tag_name')))):
        raise ValueError('Kein unterstütztes stabiles GitHub-Release gefunden.')
    tag = info['tag_name']
    if tag[1:] == installed_version:
        # Scheduled checks need no ZIP download on days without a release.
        return None
    base = f'https://github.com/{repository}/releases/download/{tag}/'

    def asset(name, limit):
        matches = [a for a in info['assets'] if isinstance(a, dict) and a.get('name') == name]
        if len(matches) != 1 or matches[0].get('state') != 'uploaded':
            raise ValueError('Release-Datei fehlt oder ist nicht eindeutig: ' + name)
        entry = matches[0]
        size = entry.get('size')
        if type(size) is not int or not 0 < size <= limit:
            raise ValueError('Ungültige Dateigröße: ' + name)
        content = fetch(base + name, size)
        if len(content) != size or entry.get('digest') != 'sha256:' + hashlib.sha256(content).hexdigest():
            raise ValueError('GitHub-Prüfsumme oder Größe stimmt nicht: ' + name)
        return content

    checksum = asset('rechnungen.zip.sha256', 256)
    content = asset('rechnungen.zip', MAX_DOWNLOAD)
    if checksum != (hashlib.sha256(content).hexdigest() + '  rechnungen.zip\n').encode():
        raise ValueError('SHA-256-Prüfsumme des Installationspakets stimmt nicht.')
    destination.write_bytes(content)
    try:
        manifest = inspect_bundle(destination)
    except (zipfile.BadZipFile, KeyError, TypeError, AttributeError, NotImplementedError):
        raise ValueError('Beschädigtes GitHub-Installationspaket.') from None
    if (manifest.get('development') is not False or manifest.get('repository') != repository
            or manifest.get('version') != tag[1:] or manifest['commit'][:12] != tag[-12:]
            or not re.fullmatch(re.escape(tag[1:]) + '-[a-f0-9]{12}', manifest['release'])):
        raise ValueError('Paket passt nicht zu GitHub-Quelle, Release oder Quellcommit.')
    return manifest


def update(root, current, *, check_only=False, scheduled=False):
    installed = inspect_bundle(current / 'rechnungen.zip')
    if installed['release'] != current.name:
        raise ValueError('Aktive Version und Paket stimmen nicht überein.')
    if scheduled and installed.get('development') is not False:
        raise ValueError('Automatische Updates sind bei Entwicklungspaketen deaktiviert.')
    repository = repository_name(installed.get('repository'))
    print(f'Prüfe GitHub-Release von {repository} …', flush=True)
    with tempfile.TemporaryDirectory(dir=root, prefix='.update-') as folder:
        package = Path(folder) / 'rechnungen.zip'
        target = download(repository, package, installed_version=installed['version'] if scheduled else None)
        if target is None or target['release'] == installed['release']:
            print('Bereits aktuell:', installed['version'])
            return
        before, after = installed.get('source_time'), target.get('source_time')
        if type(before) is not int or type(after) is not int or after <= before:
            raise ValueError('Kein neuerer Quellcommit. Automatisches Downgrade abgelehnt.')
        print(f"Geprüftes Update: {installed['version']} → {target['version']}", flush=True)
        if check_only:
            return
        # The new installer owns the lock and checks the active release again under it.
        command = [sys.executable, '-I', str(package), 'update', '--directory', str(root),
                   '--expected-current', current.name, '--non-interactive']
        if scheduled:
            command.append('--scheduled')
        result = subprocess.run(command)
        if result.returncode:
            raise ValueError('Update fehlgeschlagen. Status prüfen und bei unterbrochener Wartung recover verwenden.')
