"""Network preflight regressions; no real Docker changes or certificate requests."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from installer.main import main
from installer.runtime import OperationError, select_subnet


class PreflightReached(Exception):
    """Stop the entry point before any configuration or containers are created."""


class InstallerNetworkTests(unittest.TestCase):
    def test_networks_without_ipam_accept_missing_null_and_empty_config(self):
        for network in [{}, {'IPAM': None}, {'IPAM': {}}, {'IPAM': {'Config': None}},
                        {'IPAM': {'Config': []}}, {'IPAM': {'Config': [{}]}}]:
            with self.subTest(network=network), \
                 patch('installer.runtime.subprocess.check_output', side_effect=[b'host\n', json.dumps([network]).encode()]), \
                 patch('installer.runtime.shutil.which', return_value=None), \
                 patch('installer.runtime.secrets.randbelow', side_effect=[0, 1]):
                self.assertEqual(select_subnet(), '10.200.1.0/24')

    def test_null_ipam_does_not_hide_other_docker_or_host_route_conflicts(self):
        networks = [
            {'Name': 'host', 'IPAM': {'Driver': 'default', 'Config': None}},
            {'Name': 'none', 'IPAM': None},
            {'Name': 'bridge', 'IPAM': {'Config': [{'Subnet': '10.200.1.0/24'}, {'Subnet': 'fd00::/64'}]}},
        ]
        routes = [{'dst': 'default'}, {'dst': '10.200.2.0/24'}, {'dst': '192.0.2.17'}]
        with patch('installer.runtime.subprocess.check_output', side_effect=[b'host none bridge', json.dumps(networks).encode(), json.dumps(routes).encode()]), \
             patch('installer.runtime.shutil.which', return_value='/usr/sbin/ip'), \
             patch('installer.runtime.secrets.randbelow', side_effect=[0, 1, 0, 2, 0, 3]):
            self.assertEqual(select_subnet(), '10.200.3.0/24')

    def test_no_docker_networks_still_checks_host_routes(self):
        with patch('installer.runtime.subprocess.check_output', side_effect=[b'', b'[{"dst":"10.200.0.0/16"}]']) as command, \
             patch('installer.runtime.shutil.which', return_value='/usr/sbin/ip'), \
             patch('installer.runtime.secrets.randbelow', side_effect=[0, 1, 1, 1]):
            self.assertEqual(select_subnet(), '10.201.1.0/24')
        self.assertEqual(command.call_count, 2)
        self.assertEqual(command.call_args.args[0], ['ip', '-j', 'route'])

    def test_no_free_subnet_fails_without_selecting_conflicting_network(self):
        with patch('installer.runtime.subprocess.check_output', side_effect=[b'bridge', b'[{"IPAM":{"Config":[{"Subnet":"10.0.0.0/8"}]}}]']), \
             patch('installer.runtime.shutil.which', return_value=None), \
             patch('installer.runtime.secrets.randbelow', return_value=0), \
             self.assertRaisesRegex(OperationError, 'Kein freies'):
            select_subnet()

    def test_invalid_nonempty_subnet_is_not_silently_ignored(self):
        with patch('installer.runtime.subprocess.check_output', side_effect=[b'bridge', b'[{"IPAM":{"Config":[{"Subnet":"invalid"}]}}]']), \
             patch('installer.runtime.shutil.which', return_value=None), self.assertRaises(ValueError):
            select_subnet()

    def preflight(self, directory, command, extra=()):
        args = ['rechnungen.zip', *command, '--directory', str(directory),
                '--domain', 'rechnungen.example.org', '--email', 'admin@example.org',
                '--http-port', '80', '--https-port', '443', '--challenge', 'http',
                '--admin-cidr', '172.16.2.0/24', '--non-interactive', '--accept-acme-terms', *extra]
        with patch.object(sys, 'argv', args), patch.object(sys, 'platform', 'linux'), \
             patch('installer.main.os.getuid', return_value=0), \
             patch('installer.main.safe_root', side_effect=lambda p: p), \
             patch('installer.main.inspect_bundle', return_value={}), \
             patch('installer.main.ensure_docker'), \
             patch('installer.main.initialize') as initialize, \
             patch('installer.main.check_ports', side_effect=PreflightReached) as ports, \
             contextlib.redirect_stdout(io.StringIO()), self.assertRaises(PreflightReached):
            main()
        initialize.assert_not_called()
        return ports.call_args.args[0]

    def test_auto_and_explicit_install_reach_port_check_with_null_docker_config(self):
        # Both commands from the bug report, including the lock left by the first run.
        with tempfile.TemporaryDirectory() as folder:
            for command in [[], ['install']]:
                with self.subTest(command=command), \
                     patch('installer.runtime.subprocess.check_output', side_effect=[b'host none', b'[{"IPAM":{"Config":null}},{"IPAM":{"Config":[]}}]']), \
                     patch('installer.runtime.shutil.which', return_value=None), \
                     patch('installer.runtime.secrets.randbelow', side_effect=[0, 1]):
                    result = self.preflight(Path(folder), command)
                    self.assertEqual(result['subnet'], '10.200.1.0/24')
                    self.assertEqual(result['admin_cidrs'], ['172.16.2.0/24'])
                    self.assertEqual([p.name for p in Path(folder).iterdir()], ['.installer.lock'])

    def test_explicit_subnet_does_not_run_automatic_selection(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch('installer.main.select_subnet', side_effect=AssertionError('Explicit subnet must bypass automatic selection')) as select:
            result = self.preflight(Path(folder), ['install'], ['--subnet', '10.245.17.0/24'])
            select.assert_not_called()
            self.assertEqual(result['subnet'], '10.245.17.0/24')


if __name__ == '__main__':
    unittest.main()
