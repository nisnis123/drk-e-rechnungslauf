#!/usr/bin/env python3
"""Exercise fresh schema/concurrency and optionally restore a PostgreSQL dump.

Only randomly allocated drk_test_* databases are modified/deleted.
"""
import argparse
from pathlib import Path
import subprocess
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
LOCAL = str(ROOT / "scripts/local.sh")


def sql(statement):
    subprocess.run([LOCAL, "exec", "-T", "postgres", "psql", "-X", "-v", "ON_ERROR_STOP=1",
                    "-U", "postgres", "-d", "postgres"], input=statement.encode(), check=True, cwd=ROOT)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--manifest", type=Path, help="Compare every restored table with a transfer manifest.")
    args = parser.parse_args()
    if args.backup and not args.backup.is_file():
        raise SystemExit("Backup-Datei fehlt.")
    for mode in (["restore", "fresh", "bootstrap"] if args.backup else ["fresh", "bootstrap"]):
        name = "drk_test_" + uuid4().hex[:16]
        sql(f'CREATE DATABASE "{name}" OWNER drk_local; REVOKE ALL ON DATABASE "{name}" FROM PUBLIC;')
        try:
            if mode == "restore":
                with args.backup.open("rb") as dump:
                    subprocess.run([LOCAL, "exec", "-T", "postgres", "pg_restore", "--exit-on-error",
                                    "--no-owner", "--role=drk_local", "-U", "postgres", "-d", name],
                                   stdin=dump, check=True, cwd=ROOT)
            extra = (["-v", f"{args.manifest.resolve()}:/comparison.json:ro",
                      "-e", "INTEGRITY_COMPARE_MANIFEST=/comparison.json"] if args.manifest else [])
            subprocess.run([
                LOCAL, "run", "--rm", "--no-deps", "-T", "-v", f"{ROOT / 'backend'}:/app:ro",
                *extra,
                "-e", f"INTEGRITY_TEST_DB={name}", "-e", f"INTEGRITY_TEST_MODE={mode}",
                "-e", "INTEGRITY_TEST_BACKEND=postgresql",
                "backend", "python", "-m", "app.verify_database_integrity",
            ], check=True, cwd=ROOT)
        finally:
            sql(f'DROP DATABASE "{name}" WITH (FORCE);')


if __name__ == "__main__":
    main()
