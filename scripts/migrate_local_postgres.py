#!/usr/bin/env python3
"""Quiesce this local installation, back it up, copy/verify, then switch to PG.

Reversible only while the target has received no new writes. Never delete the
MySQL database/volume or overwrite an existing PostgreSQL schema.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
COMMAND = [str(ROOT / "scripts/local.sh")]
WORKERS = ("mail-worker", "inbox-worker", "notification-worker", "retention-worker")


def compose(*args, **kwargs):
    return subprocess.run([*COMMAND, *args], cwd=ROOT, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--copy-only", action="store_true", help="Leave writers stopped and config unchanged for inspection.")
    args = parser.parse_args()
    if "DATABASE_URL=mysql+pymysql:" not in (LOCAL / "backend.env").read_text():
        raise SystemExit("Die lokale Konfiguration verwendet nicht MySQL; keine Änderung.")
    # Fail before stopping anything if the target already contains data/schema.
    count = compose("exec", "-T", "postgres", "psql", "-XAt", "-U", "postgres", "-d", "drk_local",
                    "-c", "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'",
                    capture_output=True).stdout.strip()
    if count != b"0":
        raise SystemExit("PostgreSQL-Ziel ist nicht leer; keine Änderung.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = LOCAL / "backups" / ("mysql-to-postgres-" + stamp)
    backup.mkdir(mode=0o700, parents=True)
    os.chmod(backup, 0o700)
    for name in ("access.json", "backend.env", "compose.env"):
        shutil.copy2(LOCAL / name, backup / name)
        os.chmod(backup / name, 0o600)
    compose("stop", "frontend", "backend", *WORKERS)
    print("Schreibende Dienste angehalten. Sicherung und geprüfter Import laufen.", flush=True)
    dump = backup / "mysql.sql"
    with dump.open("xb") as output:
        os.chmod(dump, 0o600)
        compose("exec", "-T", "db", "sh", "-c",
                'MYSQL_PWD="$MYSQL_PASSWORD" exec mysqldump -u"$MYSQL_USER" --single-transaction '
                '--hex-blob --no-tablespaces --set-gtid-purged=OFF "$MYSQL_DATABASE"', stdout=output)
    # Derive the target DSN inside the container; passwords never enter argv.
    code = """
import os
from sqlalchemy.engine import make_url
url = make_url(os.environ['DATABASE_URL']).set(drivername='postgresql+psycopg', host='postgres', port=5432)
os.environ['TARGET_DATABASE_URL'] = url.render_as_string(hide_password=False)
from app.transfer_postgres import main
try:
    main()
except Exception as exc:
    raise SystemExit('Import abgebrochen: ' + type(exc).__name__) from None
"""
    evidence = compose("run", "--rm", "--no-deps", "-T", "-v", f"{ROOT / 'backend'}:/app:ro",
                       "backend", "python", "-c", code, capture_output=True)
    result = json.loads(evidence.stdout)
    if result.get("verified") is not True:
        raise RuntimeError("Vollständiger Datenvergleich fehlt.")
    report = backup / "comparison.json"
    report.write_text(json.dumps(result, indent=2) + "\n")
    os.chmod(report, 0o600)
    print(f"Alle {len(result['tables'])} Tabellen geprüft. Sicherung: {backup.relative_to(ROOT)}", flush=True)
    if not args.copy_only:
        # Change only the connection entry. Do not regenerate other credentials
        # or silently alter a customized installation's security settings.
        for name in ("backend.env", "compose.env"):
            path = LOCAL / name
            old = path.read_text()
            new = old.replace("DATABASE_URL=mysql+pymysql:", "DATABASE_URL=postgresql+psycopg:")
            lines = [line.replace("@db:3306/", "@postgres:5432/") if line.startswith("DATABASE_URL=") else line
                     for line in new.splitlines()]
            path.write_text("\n".join(lines) + "\n")
        compose("up", "-d", "--no-deps", "backend")
        # Compose waits for backend health before starting dependent services.
        compose("up", "-d", "frontend", *WORKERS)
        compose("--profile", "legacy-mysql", "stop", "db")
        print("PostgreSQL aktiviert. MySQL bleibt als Rückfallstand erhalten.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError:
        raise SystemExit("Migration unterbrochen. Dienste nicht ungeprüft starten; Sicherung unter .local/backups prüfen.") from None
