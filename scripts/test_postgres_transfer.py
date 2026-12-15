#!/usr/bin/env python3
"""Requires the retained local MySQL source; only new PG test DBs are written."""
import subprocess
from uuid import uuid4

from test_postgres_integrity import LOCAL, ROOT, sql


def main():
    for mode in ("failure", "success"):
        name = "drk_test_" + uuid4().hex[:16]
        sql(f'CREATE DATABASE "{name}" OWNER drk_local; REVOKE ALL ON DATABASE "{name}" FROM PUBLIC;')
        try:
            subprocess.run([LOCAL, "run", "--rm", "--no-deps", "-T", "-v", f"{ROOT / 'backend'}:/app:ro",
                            "-e", f"INTEGRITY_TEST_DB={name}", "-e", f"INTEGRITY_TEST_MODE={mode}",
                            "backend", "python", "-m", "app.verify_database_transfer"], check=True, cwd=ROOT)
        finally:
            sql(f'DROP DATABASE "{name}" WITH (FORCE);')


if __name__ == "__main__":
    main()
