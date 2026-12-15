#!/usr/bin/env python3
"""Restore a logical backup into an isolated, disposable candidate MySQL image.

No published ports, no network and no existing volumes. Passwords are generated
for this process and passed via the subprocess environment, never CLI arguments.
"""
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
    parser.add_argument("--image", default="drk-invoices-local-db")
    args = parser.parse_args()
    content = args.backup.read_bytes()
    if b"Dump completed" not in content or b"CREATE TABLE `invoices`" not in content:
        raise SystemExit("Unvollständige Sicherung.")
    name = "drk-restore-check-" + uuid4().hex[:16]
    password = secrets.token_urlsafe(32)
    environment = {**os.environ, "MYSQL_ROOT_PASSWORD": password, "MYSQL_PWD": password}

    def docker(*arguments, data=None, check=True):
        return subprocess.run(["docker", *arguments], input=data, env=environment,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=check)

    def sql(statement, database=None):
        return docker("exec", "-i", "-e", "MYSQL_PWD", name, "mysql", "-uroot", "-N", "-B",
                      *([database] if database else []), data=statement)

    try:
        docker("run", "--rm", "-d", "--name", name, "--network", "none",
               "-e", "MYSQL_ROOT_PASSWORD", args.image)
        deadline = time.monotonic() + 120
        while True:
            ready = docker("exec", "-e", "MYSQL_PWD", name, "mysql", "-uroot",
                           "-N", "-B", "-e", "SELECT 1", check=False)
            if ready.returncode == 0:
                # The entrypoint initializes using a temporary socket server;
                # its final exec has mysqld as PID 1.
                process = docker("exec", name, "cat", "/proc/1/comm")
                if process.stdout.strip() == b"mysqld":
                    break
            if time.monotonic() >= deadline:
                raise RuntimeError("Kandidaten-Datenbank wurde nicht bereit.")
            time.sleep(1)
        sql(b"CREATE DATABASE restore_check CHARACTER SET utf8mb4;")
        sql(content, "restore_check")
        result = sql(
            b"SELECT VERSION(); SELECT version_num FROM alembic_version;"
            b"SELECT COUNT(*), COALESCE(SUM(OCTET_LENGTH(file_blob)),0),"
            b" COALESCE(SUM(OCTET_LENGTH(xml_blob)),0) FROM invoices;",
            "restore_check")
        print("Restore in isolated candidate image passed (server, schema, invoice/file totals):")
        print(result.stdout.decode().strip())
    except subprocess.CalledProcessError as exc:
        # SQL errors may quote invoice content. Keep diagnostics private.
        raise SystemExit(f"Prüfung fehlgeschlagen, Docker-Exitcode {exc.returncode}.") from None
    finally:
        docker("rm", "-f", name, check=False)


if __name__ == "__main__":
    main()
