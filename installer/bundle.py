"""Bounded ZIP parsing and hash verification before extracting runtime sources."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import zipfile

MAX_SIZE = 200 * 1024 * 1024


def inspect_bundle(path):
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        names = [e.filename for e in entries]
        if len(names) != len(set(names)) or len(names) > 5000 or sum(e.file_size for e in entries) > MAX_SIZE:
            raise ValueError('Unzulässiges oder zu großes Installationspaket.')
        for entry in entries:
            p = PurePosixPath(entry.filename)
            if (str(p) != entry.filename or p.is_absolute() or '..' in p.parts or '\\' in entry.filename
                    or any(ord(c) < 32 for c in entry.filename) or entry.is_dir()
                    or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG) or entry.flag_bits & 1
                    or entry.file_size > 32 * 1024 * 1024):
                raise ValueError('Unsicherer Archivpfad oder Dateityp.')
        if 'manifest.json' not in names or archive.getinfo('manifest.json').file_size > 1024 * 1024:
            raise ValueError('Paketmanifest fehlt.')
        manifest = json.loads(archive.read('manifest.json'))
        if (manifest.get('postgres_major') != 18 or manifest.get('format') != 1 or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,79}', manifest.get('release', ''))
                or not re.fullmatch(r'[0-9a-f]{40}', manifest.get('commit', ''))):
            raise ValueError('Unbekanntes Paketformat.')
        files = manifest.get('files', {})
        if set(files) != set(names) - {'manifest.json'}:
            raise ValueError('Manifest und Paketinhalt unterscheiden sich.')
        for name, checksum in files.items():
            if not re.fullmatch('[0-9a-f]{64}', checksum) or hashlib.sha256(archive.read(name)).hexdigest() != checksum:
                raise ValueError('Beschädigte Paketdatei: ' + name)
        if not {'__main__.py', 'installer/main.py', 'installer/bootstrap.sh', 'app/backend/Dockerfile', 'app/frontend/Dockerfile', 'app/ocr-service/Dockerfile'} <= set(names):
            raise ValueError('Paket ist unvollständig.')
        if manifest.get('repository') is not None and not {'installer/github.py', 'installer/rechnungen.sh'} <= set(names):
            raise ValueError('GitHub-Updatefunktion fehlt im Paket.')
        prefix = archive.read('installer/bootstrap.sh')
        first_offset = min(e.header_offset for e in entries)
        with Path(path).open('rb') as stream:
            if first_offset != len(prefix) or stream.read(first_offset) != prefix:
                raise ValueError('Shell-Starter und Paketmanifest stimmen nicht überein.')
        return manifest


def extract_sources(path, destination):
    manifest = inspect_bundle(path)
    destination = Path(destination)
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    with zipfile.ZipFile(path) as archive:
        for name in sorted(manifest['files']):
            if not name.startswith('app/'):
                continue
            target = destination / name.removeprefix('app/')
            # The bootstrap can run with umask 077. Keep the extraction root
            # private, but make source directories traversable by non-root
            # service users after Docker COPY preserves their permissions.
            parent = destination
            for part in target.relative_to(destination).parts[:-1]:
                parent = parent / part
                if not parent.exists():
                    parent.mkdir()
                    parent.chmod(0o755)
            with archive.open(name) as source, target.open('xb') as output:
                shutil.copyfileobj(source, output)
            target.chmod(0o644)
    return manifest
