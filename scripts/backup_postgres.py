#!/usr/bin/env python3
"""Create a private, consistent PG dump plus the local decryption configuration.

This is a local recovery copy, not an off-host retention/backup strategy.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"


def main():
    if "DATABASE_URL=postgresql+psycopg:" not in (LOCAL / "backend.env").read_text():
        raise SystemExit("Lokale Anwendung verwendet nicht PostgreSQL.")
    backup = LOCAL / "backups" / ("postgres-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    backup.mkdir(mode=0o700, parents=True)
    os.chmod(backup, 0o700)
    for name in ("access.json", "backend.env", "compose.env"):
        shutil.copy2(LOCAL / name, backup / name)
        os.chmod(backup / name, 0o600)
    path = backup / "postgres.dump"
    with path.open("xb") as output:
        os.chmod(path, 0o600)
        subprocess.run([str(ROOT / "scripts/local.sh"), "exec", "-T", "postgres", "pg_dump",
                        "-U", "drk_local", "--format=custom", "--no-owner", "--no-acl", "drk_local"],
                       stdout=output, check=True, cwd=ROOT)
    files = {}
    for path in backup.iterdir():
        with path.open("rb") as handle:
            checksum = hashlib.sha256()
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                checksum.update(block)
        files[path.name] = checksum.hexdigest()
    manifest = backup / "files.sha256.json"
    manifest.write_text(json.dumps(files, indent=2) + "\n")
    os.chmod(manifest, 0o600)
    print(f"Sicherung erstellt: {backup.relative_to(ROOT)}")
    print("Wiederherstellung mit scripts/test_postgres_integrity.py --backup <Ordner>/postgres.dump prüfen.")


if __name__ == "__main__":
    main()
