"""Scheduling tests run offline and never touch the host's timers."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from installer import automatic
from installer.main import main, parser, update_options
from installer.runtime import OperationError

RELEASE = dict(repository='example/project', development=False, release='installed')


class AutomaticUpdateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve() / 'verein'
        self.config = self.root / 'config/settings.json'
        self.config.parent.mkdir(parents=True)
        self.config.write_text('{"domain":"example.org"}')
        release = self.root / 'releases/installed'
        release.mkdir(parents=True)
        (self.root / 'current').symlink_to('releases/installed')
        self.unit_dir = self.root.parent / 'units'
        self.enterContext(patch.object(automatic, 'UNIT_DIR', self.unit_dir))
        self.host = self.enterContext(patch.object(automatic, 'require_host'))
        self.ctl = self.enterContext(patch.object(automatic, 'systemctl', return_value=True))
        self.timer = automatic.unit_name(self.root) + '.timer'

    def cli(self, *args):
        output = io.StringIO()
        with patch.object(sys, 'argv', ['rechnungen.zip', '--directory', str(self.root), *args]), \
                patch.object(sys, 'platform', 'linux'), patch('installer.main.os.getuid', return_value=0), \
                patch('installer.main.safe_root', return_value=self.root), \
                patch('installer.main.inspect_bundle', return_value=RELEASE), \
                patch('installer.main.ensure_docker', side_effect=AssertionError('unexpected Docker access')), \
                contextlib.redirect_stdout(output):
            main()
        return output.getvalue()

    def test_setup_defaults_interactive_and_unattended(self):
        def setup(*flags, manifest=RELEASE):
            return update_options(parser().parse_args(['install', *flags]), manifest)

        with patch('builtins.input', side_effect=['', 'Europe/Berlin']):
            self.assertEqual(setup(), {'auto_update': True, 'update_timezone': 'Europe/Berlin'})
        with patch('builtins.input', return_value='nein') as prompt:
            self.assertFalse(setup()['auto_update'])
            prompt.assert_called_once()
        with patch('builtins.input', side_effect=AssertionError('unexpected prompt')):
            self.assertEqual(setup('--non-interactive'), {'auto_update': True, 'update_timezone': 'local'})
            self.assertFalse(setup('--no-auto-update')['auto_update'])
            self.assertFalse(setup(manifest={})['auto_update'])
            self.assertFalse(setup(manifest=dict(RELEASE, development=True))['auto_update'])
            with self.assertRaises(ValueError):
                setup('--auto-update', manifest={})

    def test_old_installations_stay_manual_until_enabled(self):
        old = json.loads(self.config.read_text())
        automatic.sync(self.root, old, RELEASE, restart=True)
        self.assertIn('deaktiviert', self.cli('auto-update'))
        self.assertEqual(old, json.loads(self.config.read_text()))
        self.host.assert_not_called()
        self.ctl.assert_not_called()
        self.assertIn('04:00', self.cli('auto-update', 'on', '--timezone', 'Europe/Berlin'))
        self.assertIn('OnCalendar=*-*-* 04:00:00 Europe/Berlin\n', (self.unit_dir / self.timer).read_text())
        self.ctl.assert_has_calls([call('daemon-reload'), call('enable', self.timer), call('restart', self.timer)])
        saved = json.loads(self.config.read_text())
        self.assertIs(saved['auto_update'], True)
        self.assertEqual(saved['domain'], old['domain'])
        self.ctl.reset_mock()
        automatic.sync(self.root, saved, RELEASE)
        self.ctl.assert_not_called()
        self.assertIn('deaktiviert', self.cli('auto-update', 'off'))
        self.ctl.assert_called_once_with('disable', '--now', self.timer)
        self.assertIs(json.loads(self.config.read_text())['auto_update'], False)
        self.assertIn('Europe/Berlin', self.cli('auto-update', 'on'))
        self.cli('auto-update', 'on', '--timezone', 'local')
        self.assertIn('OnCalendar=*-*-* 04:00:00\n', (self.unit_dir / self.timer).read_text())

    def test_missing_units_are_recreated_only_for_enabled_release_installs(self):
        settings = {'auto_update': True, 'update_timezone': 'Europe/Berlin'}
        automatic.sync(self.root, settings, RELEASE)
        self.assertIn('04:00:00 Europe/Berlin', (self.unit_dir / self.timer).read_text())
        self.ctl.reset_mock()
        automatic.sync(self.root, settings, dict(RELEASE, development=True))
        self.ctl.assert_called_once_with('disable', '--now', self.timer)
        self.assertIs(json.loads(self.config.read_text())['auto_update'], False)

    def test_requested_but_inactive_timer_reports_error(self):
        self.ctl.return_value = False
        with self.assertRaisesRegex(OperationError, 'nicht aktiv'), contextlib.redirect_stdout(io.StringIO()):
            automatic.status(self.root, {'auto_update': True}, details=True)

    def test_units_use_fixed_time_safe_launcher_and_unique_names(self):
        units = automatic.units(self.root, 'UTC')
        other = automatic.units(self.root.parent / 'other', 'UTC')
        self.assertTrue(set(units).isdisjoint(other))
        self.assertIn('Persistent=false', units[self.timer])
        self.assertIn('OnCalendar=*-*-* 04:00:00 UTC\n', units[self.timer])
        service = units[automatic.unit_name(self.root) + '.service']
        self.assertIn(f'ExecStart={self.root}/rechnungen update --scheduled --non-interactive\n', service)
        self.assertIn(f'ConditionPathExists=!{self.root}/maintenance.json', service)
        self.assertNotIn('docker.sock', service)

    def test_invalid_timezones_never_reach_systemd(self):
        for value in ('', 'Invalid/Nowhere', '../etc/passwd', 'UTC\n[Service]', 'local %i', '/etc/timezone'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                automatic.configure(self.root, {}, True, value)
        self.ctl.assert_not_called()
        self.assertFalse(self.unit_dir.exists())

    def test_failed_timer_change_cannot_authorize_an_update(self):
        self.cli('auto-update', 'on')
        self.ctl.side_effect = OperationError('offline')
        with self.assertRaises(OperationError):
            automatic.configure(self.root, json.loads(self.config.read_text()), True, 'UTC')
        self.assertIs(json.loads(self.config.read_text())['auto_update'], False)

    def test_disable_blocks_download_and_pending_installer_but_not_manual_updates(self):
        self.cli('auto-update', 'on')
        with patch('installer.main.github_update') as github:
            self.cli('update-github', '--scheduled', '--non-interactive')
            self.assertTrue(github.call_args.kwargs['scheduled'])
            github.reset_mock()
            self.cli('auto-update', 'off')
            self.assertIn('Kein Download', self.cli('update-github', '--scheduled'))
            self.assertIn('Keine Installation', self.cli('update', '--scheduled', '--expected-current', 'installed'))
            github.assert_not_called()
            self.cli('update-github')
            self.assertFalse(github.call_args.kwargs['scheduled'])

    def test_maintenance_blocks_automatic_updates(self):
        self.cli('auto-update', 'on')
        (self.root / 'maintenance.json').write_text('{}')
        with patch('installer.main.github_update') as github, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.cli('update-github', '--scheduled')
            github.assert_not_called()
            self.cli('auto-update', 'off')
            with self.assertRaises(SystemExit):
                self.cli('auto-update', 'on')

    @unittest.skipUnless(shutil.which('systemd-analyze'), 'Linux systemd tools required')
    def test_berlin_calendar_tracks_both_clock_changes(self):
        timer = automatic.units(self.root, 'Europe/Berlin')[self.timer]
        calendar = timer.split('OnCalendar=')[1].splitlines()[0]
        for date, hours in [('2027-03-27', ('03', '02')), ('2027-10-30', ('02', '03'))]:
            out = subprocess.check_output(['systemd-analyze', 'calendar', '--iterations=2',
                                           '--base-time=' + date + ' 00:00:00 UTC', calendar],
                                          env=dict(os.environ, TZ='UTC', LC_ALL='C'), text=True)
            self.assertIn(date + ' ' + hours[0] + ':00:00 UTC', out)
            self.assertIn(date[:-2] + str(int(date[-2:]) + 1) + ' ' + hours[1] + ':00:00 UTC', out)
