#!/usr/bin/env python3
"""Fetch public, hash-pinned upstream test documents into the ignored local area."""
import hashlib
import json
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / ".local" / "validation-fixtures"


def main():
    manifest = json.loads((ROOT / "ocr-service/validation/fixtures.json").read_text())
    DESTINATION.mkdir(parents=True, exist_ok=True)
    for item in manifest["fixtures"]:
        path = DESTINATION / item["name"]
        if path.exists():
            data = path.read_bytes()
        else:
            with urllib.request.urlopen(item["url"], timeout=30) as response:
                data = response.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024 or hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError("Fixture hash mismatch: " + item["name"])
        if not path.exists():
            path.write_bytes(data)
        print("Verified", item["name"])


if __name__ == "__main__":
    main()
