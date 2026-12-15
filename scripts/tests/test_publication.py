"""Release boundaries: reject tracked secrets and preserve usable source exports."""
import hashlib
import json
from pathlib import Path
import posixpath
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.publication import DOC_LINK, REQUIRED, inspect_sources, source_names
from scripts.package_source import build
from scripts.package_rechnungen import files


class PublicationTests(unittest.TestCase):
    def fixture(self, folder):
        root = Path(folder).resolve()
        for name in REQUIRED:
            p = root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('Public fixture\n')
        return root

    def test_rejects_private_paths_even_when_tracked(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.fixture(folder)
            for name in ['backend/.env', 'docs/audit/report.json', 'backend/uploads/invoice.pdf',
                         'backend/local.db', '.local/access.json', '.git/config', 'frontend/public/pdf/invoice.pdf']:
                p = root / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('private fixture')
                self.assertTrue(inspect_sources(root, list(REQUIRED) + [name]), name)

    def test_rejects_local_paths_keys_symlinks_and_broken_documentation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.fixture(folder)
            path = root / 'README.md'
            for value in ['/' + 'home/tester/private-project/',
                          '-----BEGIN ' + 'PRIVATE KEY-----', '[missing](missing.md)', '<img src="absent.svg" alt="">']:
                path.write_text(value)
                self.assertTrue(inspect_sources(root, list(REQUIRED)))
            path.unlink()
            path.symlink_to(root / 'LICENSE.md')
            self.assertTrue(inspect_sources(root, list(REQUIRED)))

    def test_license_draft_blocks_release_but_can_be_reviewed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.fixture(folder)
            (root / 'LICENSE.md').write_text('**Entwurf 1.0**\n')
            self.assertEqual(inspect_sources(root, list(REQUIRED)), [])
            self.assertTrue(inspect_sources(root, list(REQUIRED), release=True))

    def test_archive_has_sources_docs_checksums_and_no_git_or_ignored_files(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as output:
            root = self.fixture(folder)
            (root / '.gitignore').write_text('.local/\n.env\ndist/\n')
            (root / '.local').mkdir()
            (root / '.local/access.json').write_text('private')
            (root / '.env').write_text('private')
            (root / 'scripts').mkdir()
            script = root / 'scripts/example.sh'
            script.write_text('#!/bin/sh\nexit 0\n')
            script.chmod(0o755)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            destination = Path(output) / 'source.zip'
            build(root, destination, 'test', allow_dirty=True)
            with zipfile.ZipFile(destination) as archive:
                self.assertNotIn('.env', archive.namelist())
                self.assertFalse(any(n.startswith(('.git/', '.local/')) for n in archive.namelist()))
                manifest = json.loads(archive.read('SOURCE-MANIFEST.json'))
                self.assertTrue(manifest['development'])
                self.assertTrue(REQUIRED <= set(manifest['files']))
                self.assertTrue(archive.getinfo('scripts/example.sh').external_attr >> 16 & 0o111)
                for name, digest in manifest['files'].items():
                    self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest)
            self.assertIn(hashlib.sha256(destination.read_bytes()).hexdigest(), destination.with_suffix('.zip.sha256').read_text())

    def test_installer_includes_license_and_linked_operator_documentation(self):
        result = files(ROOT)
        for name in REQUIRED:
            self.assertIn(name, result)
            self.assertIn('app/' + name, result)
        self.assertIn('app/backend/app/routes.py', result)
        self.assertNotIn('app/frontend/pages/ocr-result.vue', result)
        self.assertFalse(any('.local/' in n or n.startswith('docs/audit/') for n in result))

    def test_installer_manuals_link_to_existing_files_at_both_locations(self):
        package = files(ROOT)
        self.assertIn(b'src="app/frontend/public/branding/rechnung.svg"', package['README.md'])
        self.assertEqual(package['app/README.md'], (ROOT / 'README.md').read_bytes())
        for name, data in package.items():
            if not name.endswith('.md'):
                continue
            for target in DOC_LINK.findall(data.decode()):
                path = target.partition('#')[0]
                if path and not path.startswith(('https://', 'http://', 'mailto:')):
                    destination = posixpath.normpath(posixpath.join(posixpath.dirname(name), path))
                    self.assertIn(destination, package, (name, target))

    def test_deleted_tracked_files_are_not_exported(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.fixture(folder)
            with patch('scripts.publication.subprocess.check_output', return_value=b'README.md\0removed.md\0'):
                self.assertEqual(source_names(root), ['README.md'])

    def test_export_blocks_credentials_unknown_binaries_and_ignored_link_targets(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.fixture(folder)
            name = 'docs/sample.md'
            path = root / name
            (root / 'docs/private.txt').write_text('not exported')
            for payload in [b'\0hidden', b'\xff', b'github_pat_' + b'x' * 40,
                            b'postgresql://test:' + b'x' * 16 + b'@host',
                            b'-----BEGIN ' + b'ENCRYPTED PRIVATE KEY-----',
                            b'[local](private.txt)', b'[heading](../README.md#removed)']:
                path.write_bytes(payload)
                self.assertTrue(inspect_sources(root, REQUIRED | {name}))
            for name in ['docs/archive.zip', 'backend/Secrets/service.json', 'backend/dev.sql',
                         'docs/BELEG.PDF', 'frontend/public/new.png', 'releases/current/rechnungen.zip',
                         'docs/ZUGANG.txt', 'docs/realm-realm.json', 'docs/test.eml', 'frontend/app-version.json']:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('fixture')
                self.assertTrue(inspect_sources(root, REQUIRED | {name}), name)

    def test_snapshot_contains_only_sources_and_preserves_no_old_version(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as output:
            root = self.fixture(folder)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            destination = Path(output) / 'snapshot.zip'
            build(root, destination, allow_dirty=True)
            with zipfile.ZipFile(destination) as archive:
                self.assertEqual(set(archive.namelist()), REQUIRED)
                self.assertTrue(all(not info.extra and not info.comment for info in archive.infolist()))

    def test_ocr_dockerfile_sources_are_in_build_context_and_installer(self):
        import fnmatch
        rules = [s[1:] for s in (ROOT / '.dockerignore').read_text().splitlines() if s.startswith('!')]
        package = files(ROOT)
        for line in (ROOT / 'ocr-service/Dockerfile').read_text().splitlines():
            if line.startswith('COPY ') and '--from=' not in line:
                for name in line.split()[1:-1]:
                    self.assertTrue(any(fnmatch.fnmatchcase(name, rule) for rule in rules), name)
                    self.assertIn('app/' + name, package)
