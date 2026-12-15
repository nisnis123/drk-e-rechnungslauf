#!/usr/bin/env python3
"""Initialize a new isolated PG volume, restore a dump and verify role/byte sums."""
import argparse
import os
from pathlib import Path
import secrets
import subprocess
import time
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--image", default="drk-invoices-local-postgres")
    args = parser.parse_args()
    if not args.backup.is_file() or args.backup.read_bytes()[:5] != b"PGDMP":
        raise SystemExit("PostgreSQL-Sicherung im Custom-Format erforderlich.")
    name = "drk-pg-restore-check-" + uuid4().hex[:16]
    environment = {**os.environ, "POSTGRES_PASSWORD": secrets.token_urlsafe(32),
                   "APP_DB_PASSWORD": secrets.token_urlsafe(32)}

    def docker(*arguments, data=None, check=True):
        return subprocess.run(["docker", *arguments], input=data, env=environment,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=check)

    try:
        docker("run", "--rm", "-d", "--name", name, "--network", "none", "--user", "postgres", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges:true", "-e", "POSTGRES_PASSWORD",
               "-e", "APP_DB_PASSWORD", "-e", "POSTGRES_DB=drk_local", args.image)
        deadline = time.monotonic() + 90
        while True:
            ready = docker("exec", name, "pg_isready", "-U", "postgres", "-d", "drk_local", check=False)
            process = docker("exec", name, "cat", "/proc/1/comm", check=False)
            if ready.returncode == 0 and process.stdout.strip() == b"postgres":
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("Neue PostgreSQL-Installation wurde nicht bereit.")
            time.sleep(1)
        docker("exec", "-i", name, "pg_restore", "--exit-on-error", "--no-owner", "--role=drk_local",
               "-U", "postgres", "-d", "drk_local", data=args.backup.read_bytes())
        result = docker("exec", "-i", name, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                        "-U", "drk_local", "-d", "drk_local", data=(
            "SELECT version(); SELECT version_num FROM alembic_version;"
            "SELECT count(*), sum(octet_length(file_blob)), sum(octet_length(xml_blob)) FROM invoices;"
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication FROM pg_roles WHERE rolname=current_user;"
        ).encode())
        assert result.stdout.decode().strip().endswith("f|f|f|f"), "Anwendungsrolle hat erhöhte Rechte."
        print("PASS: Neue Installation und Restore im isolierten Kandidaten-Image, eingeschränkte Anwendungsrolle.")
        print(result.stdout.decode().strip())
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Prüfung fehlgeschlagen, Docker-Exitcode {exc.returncode}.") from None
    finally:
        docker("rm", "-fv", name, check=False)


if __name__ == "__main__":
    main()
