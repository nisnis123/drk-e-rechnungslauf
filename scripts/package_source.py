#!/usr/bin/env python3
"""Export reviewable source files without history, local data or author metadata."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import zipfile

if sys.version_info < (3, 11):
    raise SystemExit('Paketbau benötigt Python 3.11 oder neuer.')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.publication import checked_sources, frontend_metadata


def build(root, output, version=None, *, allow_dirty=False, repository=None):
    root, output = Path(root), Path(output)
    if version is not None and not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,49}', version):
        raise ValueError('Ungültige Version.')
    dirty = subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain']).strip()
    if dirty and not allow_dirty:
        raise ValueError('Erst Änderungen committen; --allow-dirty nur für Entwicklung.')
    names = checked_sources(root, release=version is None or not allow_dirty)
    data = {name: (root / name).read_bytes() for name in names}
    # A fresh repository starts with sources only, without even the old short commit ID.
    if version is not None:
        data['frontend/app-version.json'] = frontend_metadata(
            version, development=allow_dirty, repository=repository)
        manifest = {'format': 1, 'version': version, 'development': bool(allow_dirty),
                    'files': {name: hashlib.sha256(content).hexdigest() for name, content in data.items()}}
        data['SOURCE-MANIFEST.json'] = (json.dumps(manifest, indent=2, sort_keys=True) + '\n').encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream, zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in sorted(data.items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            executable = (root / name).is_file() and bool((root / name).stat().st_mode & 0o111)
            info.external_attr = (0o100755 if executable else 0o100644) << 16
            archive.writestr(info, content)
    checksum = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(output.suffix + '.sha256').write_text(checksum + '  ' + output.name + '\n')
    print(f'{output}\nSHA-256: {checksum}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--version')
    mode.add_argument('--snapshot', action='store_true', help='Nur Quelldateien für ein neues Git-Repository exportieren.')
    parser.add_argument('--output', type=Path, default=ROOT / 'dist/rechnungen-source.zip')
    parser.add_argument('--allow-dirty', action='store_true')
    args = parser.parse_args()
    try:
        build(ROOT, args.output, args.version, allow_dirty=args.allow_dirty)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
