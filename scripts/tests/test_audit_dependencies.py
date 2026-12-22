"""The release exception applies only to the mitigated, unfixed Pillow finding."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.audit_dependencies import check_report


class DependencyAuditTests(unittest.TestCase):
    def setUp(self):
        self.locked = {('pillow', '13.0.0'), ('pikepdf', '10.17.0')}
        self.finding = {'id': 'CVE-2026-137940', 'fix_versions': []}
        self.pillow = {'name': 'pillow', 'version': '13.0.0', 'vulns': [self.finding]}
        self.other = {'name': 'pikepdf', 'version': '10.17.0', 'vulns': []}
        self.report = {'dependencies': [self.pillow, self.other]}

    def test_only_mitigated_finding_or_clean_scan_passes(self):
        self.assertIn('CVE-2026-137940', check_report(self.report, 1, self.locked))
        self.pillow['vulns'] = []
        self.assertIsNone(check_report(self.report, 0, self.locked))

    def test_available_fix_blocks_until_upgrade(self):
        self.finding['fix_versions'] = ['13.0.1']
        with self.assertRaises(ValueError):
            check_report(self.report, 1, self.locked)

    def test_another_finding_on_either_package_blocks(self):
        for dep in self.report['dependencies']:
            with self.subTest(package=dep['name']), self.assertRaises(ValueError):
                dep['vulns'].append({'id': 'OTHER', 'fix_versions': []})
                check_report(self.report, 1, self.locked)
            dep['vulns'].pop()

    def test_exception_is_bound_to_package_and_version(self):
        for package in [('pillow', '12.0.0'), ('another', '13.0.0')]:
            self.pillow['name'], self.pillow['version'] = package
            with self.subTest(package=package), self.assertRaises(ValueError):
                check_report({'dependencies': [self.pillow]}, 1, {package})

    def test_missing_skipped_and_failed_audits_block(self):
        with self.assertRaises(ValueError):
            check_report({'dependencies': [self.pillow]}, 1, self.locked)
        with self.assertRaises(ValueError):
            check_report(self.report, 2, self.locked)
        with self.assertRaises(ValueError):
            check_report(self.report, 0, self.locked)
        self.other['skip_reason'] = 'unavailable'
        with self.assertRaises(ValueError):
            check_report(self.report, 1, self.locked)
