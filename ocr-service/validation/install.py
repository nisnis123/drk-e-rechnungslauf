"""Build-time fetch of reviewed, digest-pinned public validation artifacts."""
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import shutil
import stat
import sys
import time
import urllib.request
import zipfile
from patch_dependencies import patch

MAX_DOWNLOAD = 80 * 1024 * 1024


def relative(value):
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\\" in value:
        raise ValueError("Unsafe artifact path")
    return Path(*path.parts)


def download(item):
    if not item["url"].startswith("https://"):
        raise ValueError("HTTPS required")
    deadline, data = time.monotonic() + 180, bytearray()
    request = urllib.request.Request(item["url"], headers={"User-Agent": "DRK-invoice-validator-build"})
    with urllib.request.urlopen(request, timeout=30) as response:  # nosec B310 -- HTTPS manifest URLs and mandatory SHA-256 verification
        if not response.url.startswith("https://"):
            raise ValueError("HTTPS required after redirect")
        while chunk := response.read(65536):
            data.extend(chunk)
            if len(data) > MAX_DOWNLOAD or time.monotonic() > deadline:
                raise ValueError("Artifact download limit")
    if hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ValueError("Artifact digest mismatch: " + item["name"])
    return data


def main():
    manifest = Path(__file__).with_name("manifest.json")
    destination = Path(sys.argv[1])
    destination.mkdir(parents=True, exist_ok=True)
    configuration = json.loads(manifest.read_text())
    for item in configuration["artifacts"]:
        data = download(item)
        if "unpack" in item:
            target = destination / relative(item["unpack"])
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                members = archive.infolist()
                if len(members) > 10000 or sum(x.file_size for x in members) > 64 * 1024 * 1024:
                    raise ValueError("Archive expansion limit")
                for member in members:
                    path = target / relative(member.filename)
                    if member.is_dir():
                        path.mkdir(parents=True, exist_ok=True)
                    else:
                        if stat.S_ISLNK(member.external_attr >> 16):
                            raise ValueError("Symlink in artifact")
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(archive.read(member))
        else:
            target = destination / relative(item["path"])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        print("Verified", item["name"], item["version"])
    patch(destination, configuration)
    shutil.copyfile(manifest, destination / "manifest.json")


if __name__ == "__main__":
    main()
