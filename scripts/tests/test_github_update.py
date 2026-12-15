"""Offline GitHub release tests. Never download or run an external installer."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from installer.github import GitHubRedirects, download, repository_name, update

REPO = 'example/project'
VERSION = '2026.01.02-' + 'b' * 12
TARGET = dict(release=VERSION + '-' + 'c' * 12, repository=REPO, commit='b' * 40,
              version=VERSION, development=False, source_time=200)


def response(package=b'archive', checksum=None):
    files = {'rechnungen.zip': package, 'rechnungen.zip.sha256':
             checksum or (hashlib.sha256(package).hexdigest() + '  rechnungen.zip\n').encode()}
    info = {'tag_name': 'v' + VERSION, 'draft': False, 'prerelease': False, 'assets': [
        dict(name=name, state='uploaded', size=len(data), digest='sha256:' + hashlib.sha256(data).hexdigest())
        for name, data in files.items()]}

    def fetch(url, limit):
        if url == f'https://api.github.com/repos/{REPO}/releases/latest':
            return json.dumps(info).encode()
        base = f'https://github.com/{REPO}/releases/download/v{VERSION}/'
        assert url.startswith(base)
        return files[url.removeprefix(base)]
    return info, fetch


class UpdateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.current = self.root / 'releases' / 'previous'
        self.installed = dict(TARGET, release='previous', version='old', source_time=100)

    def test_installed_command_uses_github_only_for_update(self):
        wrapper = self.root / 'rechnungen'
        wrapper.write_bytes((ROOT / 'installer/rechnungen.sh').read_bytes())
        executable = self.root / 'python3'
        executable.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        executable.chmod(0o700)
        env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ['PATH'])
        for command, expected in [('update', 'update-github'), ('check-update', 'check-update'), ('status', 'status')]:
            with self.subTest(command=command):
                args = subprocess.check_output(['sh', str(wrapper), command], env=env, text=True).splitlines()
                self.assertEqual(args, ['-I', str(self.root / 'current/rechnungen.zip'),
                                        '--directory', str(self.root), expected])

    def test_update_verifies_package_and_calls_new_installer_once(self):
        with patch('installer.github.fetch', response()[1]), patch('installer.github.inspect_bundle',
                side_effect=[self.installed, TARGET]), patch('installer.github.subprocess.run') as run:
            run.return_value.returncode = 0
            update(self.root, self.current)
            run.assert_called_once()
            args = run.call_args.args[0]
            self.assertEqual(args[:2], [sys.executable, '-I'])
            self.assertEqual(args[3:], ['update', '--directory', str(self.root), '--expected-current',
                                        'previous', '--non-interactive'])
            self.assertFalse(Path(args[2]).exists())

    def test_same_release_check_only_and_downgrade_do_not_run_installer(self):
        with patch('installer.github.subprocess.run') as run, patch('installer.github.inspect_bundle',
                return_value=self.installed), patch('installer.github.download') as get:
            get.return_value = TARGET
            update(self.root, self.current, check_only=True)
            get.return_value = self.installed
            update(self.root, self.current)
            for stamp in (99, 100, None):
                get.return_value = dict(TARGET, source_time=stamp)
                with self.assertRaisesRegex(ValueError, 'Downgrade'):
                    update(self.root, self.current)
            run.assert_not_called()

    def test_nightly_check_avoids_unchanged_zip_and_only_runs_newer_releases(self):
        installed = dict(self.installed, version=VERSION)
        with patch('installer.github.fetch', side_effect=response()[1]) as fetch, \
                patch('installer.github.inspect_bundle', return_value=installed), \
                patch('installer.github.subprocess.run') as run:
            update(self.root, self.current, scheduled=True)
            fetch.assert_called_once()
            run.assert_not_called()
            installed['version'] = 'old'
            with patch('installer.github.inspect_bundle', side_effect=[installed, TARGET]):
                run.return_value.returncode = 0
                update(self.root, self.current, scheduled=True)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-2:], ['--non-interactive', '--scheduled'])
            run.return_value.returncode = 1
            with patch('installer.github.inspect_bundle', side_effect=[installed, TARGET]), \
                    self.assertRaisesRegex(ValueError, 'fehlgeschlagen'):
                update(self.root, self.current, scheduled=True)

    def test_bad_release_metadata_and_digests_fail_before_execution(self):
        for change in ('draft', 'prerelease', 'tag_name', 'size', 'missing', 'duplicate', 'digest', 'checksum'):
            info, fetch = response(checksum=b'wrong' if change == 'checksum' else None)
            if change in ('draft', 'prerelease', 'tag_name'):
                info[change] = True
            elif change == 'missing':
                info['assets'].pop()
            elif change == 'duplicate':
                info['assets'] *= 2
            elif change in ('size', 'digest'):
                info['assets'][0][change] = 999999999
            with self.subTest(change=change), patch('installer.github.fetch', fetch), \
                    patch('installer.github.inspect_bundle') as inspect:
                with self.assertRaises(ValueError):
                    download(REPO, self.root / 'package')
                inspect.assert_not_called()

    def test_rejects_mismatched_or_development_manifest_and_corrupt_archive(self):
        with patch('installer.github.fetch', response()[1]):
            with self.assertRaisesRegex(ValueError, 'Beschädigtes'):
                download(REPO, self.root / 'package')
            for changes in [dict(development=True), dict(repository='other/project'), dict(version='other'),
                            dict(commit='d' * 40), dict(release='unknown')]:
                with patch('installer.github.inspect_bundle', return_value=dict(TARGET, **changes)):
                    with self.assertRaisesRegex(ValueError, 'passt nicht'):
                        download(REPO, self.root / 'package')

    def test_source_and_redirects_are_restricted(self):
        for value in [None, '../repo', 'a/..', 'a/b/c', 'a/b?x=1', 'https://example.org/a']:
            with self.assertRaises(ValueError):
                repository_name(value)
        request = urllib.request.Request('https://github.com/')
        for url in ['http://github.com/x', 'https://github.com.example.org/', 'https://localhost/']:
            with self.assertRaises(ValueError):
                GitHubRedirects().redirect_request(request, None, 302, '', {}, url)

    def test_failed_installer_reports_failure_and_removes_download(self):
        with patch('installer.github.inspect_bundle', return_value=self.installed), \
                patch('installer.github.download', return_value=TARGET), \
                patch('installer.github.subprocess.run', return_value=subprocess.CompletedProcess([], 1)):
            with self.assertRaisesRegex(ValueError, 'fehlgeschlagen'):
                update(self.root, self.current)
        self.assertEqual(list(self.root.iterdir()), [])
