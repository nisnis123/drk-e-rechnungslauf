#!/usr/bin/env python3
"""Build installer and source archives together, ready for upload as GitHub release assets."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

if sys.version_info < (3, 11):
    raise SystemExit('Paketbau benötigt Python 3.11 oder neuer.')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.package_rechnungen import build as build_installer
from scripts.package_source import build as build_source
from scripts.publication import RELEASE_FILES, checked_sources


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def source_fingerprint(root):
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in checked_sources(root)}


def build(root, output, *, version=None, allow_dirty=False, repository=None):
    root, output = Path(root).resolve(), Path(output).absolute()
    if output.is_symlink() or any(parent.is_symlink() for parent in output.parents):
        raise ValueError('Das Ausgabeziel darf kein symbolischer Link sein.')
    if output.exists():
        if not output.is_dir() or any(
            p.name not in RELEASE_FILES or p.is_symlink() or not p.is_file()
            for p in output.iterdir()
        ):
            raise ValueError('Ausgabeordner enthält fremde Dateien; keine Dateien ersetzt.')
    commit = git(root, 'rev-parse', 'HEAD')
    source_date = git(root, 'show', '-s', '--format=%cs', 'HEAD')
    version = version or source_date.replace('-', '.') + '-' + commit[:12] + ('-dev' if allow_dirty else '')
    fingerprint = source_fingerprint(root)

    # Build outside the checkout: the first archive must not dirty the source tree
    # before the second archive checks it.
    with tempfile.TemporaryDirectory(prefix='rechnungen-release-') as folder:
        staged = Path(folder)
        build_installer(root, staged / 'rechnungen.zip', version, allow_dirty=allow_dirty, repository=repository)
        build_source(root, staged / 'rechnungen-source.zip', version, allow_dirty=allow_dirty, repository=repository)
        if source_fingerprint(root) != fingerprint or git(root, 'rev-parse', 'HEAD') != commit:
            raise ValueError('Quellstand während des Paketbaus geändert; Paketbau erneut ausführen.')
        packages = ('rechnungen.zip', 'rechnungen-source.zip')
        metadata = {
            'format': 1, 'version': version, 'source_commit': commit,
            'source_date': source_date, 'repository': repository, 'development': bool(allow_dirty),
            'files': {
                name: {'sha256': hashlib.sha256((staged / name).read_bytes()).hexdigest(),
                       'bytes': (staged / name).stat().st_size}
                for name in packages
            },
        }
        (staged / 'release.json').write_text(json.dumps(metadata, indent=2, sort_keys=True) + '\n')
        status = ('**Lokales Entwicklungspaket, noch kein CI-Release.** Die Commit-ID bezeichnet die '
                  'Basis des Pakets. Der Arbeitsstand kann zusätzliche Änderungen enthalten.'
                  if allow_dirty else 'Aus einem vollständig in Git gespeicherten Quellstand erstellt.')
        (staged / 'README.md').write_text(
            f'# Aktueller Paketstand\n\n{status}\n\n'
            f'- Version: `{version}`\n- Quellcommit: `{commit}`\n\n'
            '- [Installationspaket](rechnungen.zip) · [SHA-256](rechnungen.zip.sha256)\n'
            '- [Quellarchiv](rechnungen-source.zip) · [SHA-256](rechnungen-source.zip.sha256)\n'
            '- [Versionsdaten und Prüfsummen](release.json)\n\n'
            'Die Dateien werden gemeinsam durch `scripts/build_release.py` erzeugt. '
            'Lade vor der Installation das Installationspaket und seine Prüfsummendatei '
            'aus derselben Version herunter und prüfe die Prüfsumme. Wird das Paket '
            'während des Downloads aktualisiert, lade beide Dateien erneut herunter.\n'
        )
        output.mkdir(parents=True, exist_ok=True)
        for name in sorted(RELEASE_FILES):
            (output / name).write_bytes((staged / name).read_bytes())
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist/release')
    parser.add_argument('--repository', help='GitHub-Quelle für Updates und Quellcode im Format Inhaber/Repo.')
    parser.add_argument('--version', help='Standard: Datum und Kurz-ID des Quellcommits.')
    parser.add_argument('--allow-dirty', action='store_true', help='Nur lokale Entwicklungspakete erzeugen.')
    args = parser.parse_args()
    try:
        metadata = build(ROOT, args.output, version=args.version, allow_dirty=args.allow_dirty, repository=args.repository)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(f"Paketstand {metadata['version']}: {args.output}")


if __name__ == '__main__':
    main()
