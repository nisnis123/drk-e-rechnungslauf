"""Release archives must remain attributable, complete and free of nested releases."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from installer.bundle import inspect_bundle
from installer.github import download
from scripts.build_release import build
from scripts.publication import RELEASE_FILES, checked_sources, inspect_sources, source_names


class ReleaseTests(unittest.TestCase):
    def fixture(self, folder):
        root = Path(folder).resolve()
        for name in checked_sources(ROOT):
            destination = root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, destination)
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        subprocess.run(['git', '-C', str(root), 'add', '.'], check=True)
        self.commit(root)
        return root

    def commit(self, root):
        subprocess.run(['git', '-C', str(root), '-c', 'user.name=Release Test',
                        '-c', 'user.email=release@example.org', '-c', 'commit.gpgsign=false',
                        'commit', '-qm', 'Test source'], check=True)

    def test_clean_release_and_rebuild_never_include_previous_packages(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.fixture(folder)
            destination = root / 'dist/release'
            metadata = build(root, destination, repository='owner/project')
            self.assertFalse(metadata['development'])
            self.assertEqual(set(p.name for p in destination.iterdir()), RELEASE_FILES)
            for name, expected in metadata['files'].items():
                content = (destination / name).read_bytes()
                self.assertEqual(len(content), expected['bytes'])
                self.assertEqual(hashlib.sha256(content).hexdigest(), expected['sha256'])
                self.assertEqual((destination / (name + '.sha256')).read_text(),
                                 expected['sha256'] + '  ' + name + '\n')
            inspect_bundle(destination / 'rechnungen.zip')
            with zipfile.ZipFile(destination / 'rechnungen.zip') as archive:
                manifest = json.loads(archive.read('manifest.json'))
                self.assertEqual(manifest['repository'], 'owner/project')
                self.assertGreater(manifest['source_time'], 0)
                self.assertEqual(manifest['commit'], metadata['source_commit'])
                self.assertIn('installer/rechnungen.sh', manifest['files'])
                self.assertIn('installer/github.py', manifest['files'])
                self.assertIn('installer/automatic.py', manifest['files'])
                self.assertFalse(any(n.startswith(('app/backend/tests/', 'app/frontend/tests/', 'app/backend/app/seed_',
                                                   'app/backend/app/verify_', 'app/ocr-service/validation_tests/'))
                                     for n in manifest['files']))
                self.assertIn('app/backend/app/identity_recovery.py', manifest['files'])
                self.assertIn('app/backend/omit_imagemath.py', manifest['files'])
                self.assertIn(b'!backend/omit_imagemath.py', archive.read('app/.dockerignore'))
                for service in ('backend', 'ocr-service'):
                    dockerfile = archive.read(f'app/{service}/Dockerfile')
                    self.assertIn(b'python -I omit_imagemath.py &&', dockerfile)
                self.assertEqual(manifest['version'], metadata['version'])
                self.assertFalse(manifest['development'])
                app_version = json.loads(archive.read('app/frontend/app-version.json'))
                self.assertEqual(app_version, {'version': metadata['version'], 'development': False,
                                               'repository': 'owner/project'})
                self.assertFalse(any(n.startswith('releases/') for n in archive.namelist()))
            with zipfile.ZipFile(destination / 'rechnungen-source.zip') as archive:
                manifest = json.loads(archive.read('SOURCE-MANIFEST.json'))
                self.assertEqual(manifest['version'], metadata['version'])
                self.assertFalse(manifest['development'])
                self.assertEqual(json.loads(archive.read('frontend/app-version.json')), app_version)
                self.assertEqual(manifest['files']['frontend/app-version.json'],
                                 hashlib.sha256(archive.read('frontend/app-version.json')).hexdigest())
                self.assertIn('.github/workflows/release.yml', archive.namelist())
                self.assertFalse(any(n.startswith('releases/') for n in archive.namelist()))
            subprocess.run(['sh', str(destination / 'rechnungen.zip'), 'check'], check=True)
            plan = ['sh', str(destination / 'rechnungen.zip'), 'plan', '--non-interactive',
                    '--domain', 'verein.example.org', '--email', 'admin@example.org', '--admin-cidr', '192.0.2.1/32']
            defaults = json.loads(subprocess.check_output(plan))
            self.assertTrue(defaults['auto_update'])
            self.assertEqual(defaults['update_timezone'], 'local')
            self.assertFalse(json.loads(subprocess.check_output(plan + ['--no-auto-update']))['auto_update'])
            # Use the actual workflow assets, substituting only the network transport.
            tag = 'v' + metadata['version']
            assets = {name: (destination / name).read_bytes() for name in ('rechnungen.zip', 'rechnungen.zip.sha256')}
            latest = {'tag_name': tag, 'draft': False, 'prerelease': False, 'assets': [
                dict(name=name, state='uploaded', size=len(data), digest='sha256:' + hashlib.sha256(data).hexdigest())
                for name, data in assets.items()]}
            urls = {f'https://github.com/owner/project/releases/download/{tag}/{name}': data for name, data in assets.items()}
            urls['https://api.github.com/repos/owner/project/releases/latest'] = json.dumps(latest).encode()
            with patch('installer.github.fetch', side_effect=lambda url, limit: urls[url][:limit + 1]):
                downloaded = download('owner/project', root / 'dist/download.zip')
            self.assertEqual(downloaded, inspect_bundle(destination / 'rechnungen.zip'))
            self.assertFalse(any(n.startswith('dist/') for n in source_names(root)))
            second = build(root, destination)
            self.assertFalse(second['development'])
            self.assertNotEqual(downloaded['release'], inspect_bundle(destination / 'rechnungen.zip')['release'])
            self.assertEqual(second['source_commit'], metadata['source_commit'])
            with zipfile.ZipFile(destination / 'rechnungen-source.zip') as archive:
                self.assertNotIn('repository', json.loads(archive.read('frontend/app-version.json')))
                self.assertFalse(any(n.startswith('releases/') for n in archive.namelist()))

    def test_failed_build_preserves_current_packages_and_dirty_preview_is_marked(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.fixture(folder)
            destination = root / 'dist/release'
            destination.mkdir(parents=True)
            previous = destination / 'release.json'
            previous.write_text('previous package set\n')
            (root / 'README.md').write_text((root / 'README.md').read_text() + '\n# Preview\n')
            with self.assertRaises(ValueError):
                build(root, destination)
            self.assertEqual(previous.read_text(), 'previous package set\n')
            with patch('scripts.build_release.build_source', side_effect=ValueError('source export failed')):
                with self.assertRaises(ValueError):
                    build(root, destination, allow_dirty=True)
            self.assertEqual(previous.read_text(), 'previous package set\n')
            result = build(root, destination, allow_dirty=True, repository='owner/project')
            self.assertTrue(result['development'])
            self.assertIn('noch kein CI-Release', (destination / 'README.md').read_text())
            for package, version_file in [('rechnungen.zip', 'app/frontend/app-version.json'),
                                          ('rechnungen-source.zip', 'frontend/app-version.json')]:
                with zipfile.ZipFile(destination / package) as archive:
                    self.assertEqual(json.loads(archive.read(version_file)),
                                     {'version': result['version'], 'development': True})

    def test_unexpected_release_files_cannot_bypass_publication_checks(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.fixture(folder)
            destination = root / 'dist/release'
            destination.mkdir(parents=True)
            unexpected = destination / 'internal.txt'
            unexpected.write_text('synthetic fixture')
            subprocess.run(['git', '-C', str(root), 'add', '-f', 'dist/release/internal.txt'], check=True)
            self.assertIn('dist/release/internal.txt', source_names(root))
            self.assertTrue(inspect_sources(root))
            with self.assertRaisesRegex(ValueError, 'fremde Dateien'):
                build(root, destination, allow_dirty=True)
            self.assertTrue(unexpected.exists())

    def test_source_changes_during_build_do_not_replace_previous_release(self):
        from scripts.package_source import build as build_source
        with tempfile.TemporaryDirectory() as folder:
            root = self.fixture(folder)
            destination = root / 'dist/release'
            destination.mkdir(parents=True)
            previous = destination / 'release.json'
            previous.write_text('previous package set\n')

            def changing_source(*args, **kwargs):
                (root / 'README.md').write_text('# Changed during build\n')
                return build_source(*args, **kwargs)

            with patch('scripts.build_release.build_source', side_effect=changing_source):
                with self.assertRaisesRegex(ValueError, 'während des Paketbaus geändert'):
                    build(root, destination, allow_dirty=True)
            self.assertEqual(previous.read_text(), 'previous package set\n')
