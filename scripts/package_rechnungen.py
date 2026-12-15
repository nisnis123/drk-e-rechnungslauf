#!/usr/bin/env python3
"""Create a shell-executable source ZIP without ambient files or local credentials."""
import argparse
import hashlib
import json
from pathlib import Path
import posixpath
import re
import subprocess
import sys
import zipfile

if sys.version_info < (3, 11):
    raise SystemExit('Paketbau benötigt Python 3.11 oder neuer.')

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from installer.bundle import inspect_bundle
from installer.github import repository_name
from scripts.publication import DOC_LINK, checked_sources, frontend_metadata


def installer_document(name, content, package):
    """Top-level manuals link to assets in app/. The installed copies keep their original paths."""
    directory = posixpath.dirname(name)

    def relocate(match):
        target = match['target']
        path, _, fragment = target.partition('#')
        if not path or path.startswith(('https://', 'http://', 'mailto:')):
            return match.group()
        resolved = posixpath.normpath(posixpath.join(directory, path))
        if resolved in package or 'app/' + resolved not in package:
            return match.group()
        link = posixpath.relpath('app/' + resolved, directory or '.')
        return match.group()[:-len(target)] + link + ('#' + fragment if fragment else '')

    return DOC_LINK.sub(relocate, content.decode('utf-8')).encode('utf-8')


def files(root):
    tracked = checked_sources(root)
    result = {}
    prefixes = ('backend/', 'frontend/', 'ocr-service/', 'infra/keycloak/', 'infra/postgres/', 'infra/ollama/')
    for name in sorted(filter(None, tracked)):
        p = Path(name)
        if name.startswith(('backend/tests/', 'frontend/tests/', 'ocr-service/tests/', 'ocr-service/validation_tests/',
                            'backend/app/seed_', 'backend/app/verify_', 'backend/app/evaluate_', 'backend/app/transfer_')):
            continue
        if name in ('infra/keycloak/compose.production.yml', 'frontend/scripts/vendor-node-resolve.mjs',
                    'ocr-service/validation/fixtures.json'):
            continue
        if name.startswith('installer/') and p.suffix in ('.py', '.sh'):
            target = name
        elif name == 'scripts/keycloak_policy.py':
            target = name
        elif name in ('.dockerignore',) or name.startswith(prefixes):
            if any(part in ('node_modules', '.local', '.git', '__pycache__', 'testdata', 'uploads', 'output', '.output', '.nuxt') for part in p.parts):
                continue
            if p.name.startswith('.env') or p.suffix in ('.env', '.db', '.sqlite', '.sqlite3') or name.startswith('frontend/public/pdf/'):
                continue
            target = 'app/' + name
        elif name in ('README.md', 'LICENSE.md', 'CONTRIBUTING.md', 'SECURITY.md', 'THIRD-PARTY-NOTICES.md') or name.startswith('docs/'):
            target = name
        else:
            continue
        source = root / name
        if source.is_symlink() or any(parent.is_symlink() for parent in source.parents) or not source.is_file():
            raise ValueError('Nur reguläre Quelldateien erlaubt: ' + name)
        result[target] = source.read_bytes()
        if target.startswith('docs/') or target in ('README.md', 'LICENSE.md', 'CONTRIBUTING.md', 'SECURITY.md', 'THIRD-PARTY-NOTICES.md'):
            result['app/' + target] = result[target]
    result['INSTALLATION.md'] = b'# Installation\n\nSiehe [Installationshandbuch](docs/INSTALLATION.md) und [Schnellstart](docs/SCHNELLSTART.md).\n'
    result['__main__.py'] = b'from installer.main import main\nmain()\n'
    result['scripts/__init__.py'] = b''
    for name in result:
        if name.endswith('.md') and not name.startswith('app/'):
            result[name] = installer_document(name, result[name], result)
    return result


def build(root, output, version, *, allow_dirty=False, repository=None):
    root, output = Path(root), Path(output)
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,49}', version):
        raise ValueError('Version nur aus Kleinbuchstaben, Zahlen, Punkt, Bindestrich und Unterstrich.')
    dirty = subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain']).strip()
    if dirty and not allow_dirty:
        raise ValueError('Erst Änderungen committen. --allow-dirty ist ausschließlich für lokale Entwicklungstests.')
    checked_sources(root, release=not allow_dirty)
    data = files(root)
    data['app/frontend/app-version.json'] = frontend_metadata(
        version, development=allow_dirty, repository=repository)
    fingerprint = hashlib.sha256()
    if repository is not None:
        fingerprint.update(repository_name(repository).encode() + b'\0')
    for name, content in sorted(data.items()):
        fingerprint.update(name.encode() + hashlib.sha256(content).digest())
    commit = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD']).decode().strip()
    source_time = int(subprocess.check_output(['git', '-C', str(root), 'show', '-s', '--format=%ct', 'HEAD']))
    release = version + '-' + fingerprint.hexdigest()[:12]
    manifest = {'format': 1, 'postgres_major': 18, 'release': release, 'version': version, 'commit': commit,
                'development': bool(allow_dirty), 'repository': repository, 'source_time': source_time,
                'files': {name: hashlib.sha256(content).hexdigest() for name, content in data.items()}}
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise ValueError('Ausgabedatei existiert bereits; anderen Pfad wählen.')
    with output.open('xb') as stream:
        stream.write((root / 'installer/bootstrap.sh').read_bytes())
        with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name, content in sorted({**data, 'manifest.json': json.dumps(manifest, sort_keys=True, indent=2).encode()}.items()):
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, content)
    inspect_bundle(output)
    checksum = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(output.suffix + '.sha256').write_text(checksum + '  ' + output.name + '\n')
    print(f'{output}\nVersion: {release}\nSHA-256: {checksum}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, default=ROOT/'dist/rechnungen.zip')
    p.add_argument('--version', required=True)
    p.add_argument('--allow-dirty', action='store_true')
    args = p.parse_args()
    try:
        build(ROOT, args.output, args.version, allow_dirty=args.allow_dirty)
    except (ValueError, OSError) as error:
        p.error(str(error))


if __name__ == '__main__':
    main()
