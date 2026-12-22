"""Audit both service locks, including the mitigated Pillow finding."""
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LOCKS = (ROOT / 'backend/requirements.lock.txt', ROOT / 'ocr-service/ocrmypdf/requirements.lock.txt')


def locked_packages():
    packages = set()
    for path in LOCKS:
        for line in path.read_text().splitlines():
            name, version = line.split('==')
            packages.add((re.sub(r'[-_.]+', '-', name.lower()), version))
    return packages


def check_report(report, returncode, expected):
    dependencies = report['dependencies']
    if not expected or {(d['name'], d['version']) for d in dependencies} != expected:
        raise ValueError('Der Prüfbericht deckt die Lockdateien nicht vollständig ab.')
    found = []
    for dep in dependencies:
        if 'skip_reason' in dep or not isinstance(dep['vulns'], list):
            raise ValueError(f"Ungeprüfte Abhängigkeit {dep['name']}")
        for vuln in dep['vulns']:
            found.append((dep['name'], dep['version'], vuln['id'], vuln['fix_versions']))

    if returncode == 0 and not found:
        return None
    # Both Dockerfiles and both CI environments remove the affected extension.
    # A published fix, a second finding or any scanner failure blocks release.
    if returncode == 1 and found == [('pillow', '13.0.0', 'CVE-2026-137940', [])]:
        return 'Pillow 13.0.0 (CVE-2026-137940) ohne Paketfix. Beide Images entfernen ImageMath.'
    details = '\n'.join(f'{name} {version} {advisory} Fix {fixes}' for name, version, advisory, fixes in found)
    raise ValueError(f'Abhängigkeitsprüfung fehlgeschlagen (Exitcode {returncode}).\n{details}')


def main():
    result = subprocess.run([
        sys.executable, '-m', 'pip_audit', '--strict', '--disable-pip', '--no-deps',
        '--format', 'json', '--desc', 'off', '-r', LOCKS[0], '-r', LOCKS[1],
    ], stdout=subprocess.PIPE)
    warning = check_report(json.loads(result.stdout), result.returncode, locked_packages())
    if warning:
        print(f'::warning::{warning}')


if __name__ == '__main__':
    main()
