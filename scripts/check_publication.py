#!/usr/bin/env python3
"""Check the working source tree before producing publication archives."""
import argparse
from pathlib import Path
import sys

if sys.version_info < (3, 11):
    raise SystemExit('Veröffentlichungsprüfung benötigt Python 3.11 oder neuer.')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.publication import inspect_sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', action='store_true', help='Zusätzlich endgültige Lizenzfreigabe verlangen.')
    args = parser.parse_args()
    issues = inspect_sources(ROOT, release=args.release)
    if issues:
        print('\n'.join(issues), file=sys.stderr)
        raise SystemExit(1)
    print('Veröffentlichungsprüfung bestanden: Quellpfade, bekannte private Verweise und Dokumentationslinks.')
    print('Manuelle Inhalts-, Metadaten-, Rechte- und Geheimnisprüfung bleibt erforderlich.')


if __name__ == '__main__':
    main()
