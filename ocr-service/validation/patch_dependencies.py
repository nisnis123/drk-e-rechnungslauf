"""Replace only selected dependency namespaces in the pinned unsigned CLI jar.

Rules, Mustang classes and document resources remain byte-for-byte unchanged.
This is a local dependency rebuild, not an upstream Mustang release. Input jar
digests are verified by install.py; the installed build records its output hash.
"""
import hashlib
import json
import re
import zipfile


def patch(destination, manifest):
    replacements = manifest["mustang_dependency_replacements"]
    artifacts = {item["name"]: item for item in manifest["artifacts"]}
    vendor = artifacts["mustang-validator"]
    target = destination / "mustang/validator.jar"
    with zipfile.ZipFile(target) as original:
        entries = {name: original.read(name) for name in original.namelist() if not name.endswith("/")}
    if any(re.fullmatch(r"META-INF/[^/]+\.(SF|RSA|DSA|EC)", name, re.I) for name in entries):
        raise ValueError("Refusing to modify a signed vendor artifact")
    before = hashlib.sha256(target.read_bytes()).hexdigest()
    if before != vendor["sha256"]:
        raise ValueError("Unexpected Mustang artifact")
    for component in ("Mustang-CLI", "library", "validator"):
        pom = entries[f"META-INF/maven/org.mustangproject/{component}/pom.properties"]
        if f"version={vendor['version']}".encode() not in pom.splitlines():
            raise ValueError("Mustang component version mismatch: " + component)
    protected = {
        name: data for name, data in entries.items()
        if not name.startswith("META-INF/")
        and not any(name.startswith(item["namespace"]) for item in replacements)
    }
    for item in replacements:
        artifact = artifacts[item["name"]]
        if any(artifact[key] != item[key] for key in ("path", "version", "sha256")):
            raise ValueError("Replacement metadata mismatch: " + item["name"])
        prefix, metadata = item["namespace"], item["metadata"]

        def replaced(name):
            logical = re.sub(r"^META-INF/versions/[0-9]+/", "", name)
            return logical.startswith(prefix) or name.startswith(metadata)

        entries = {name: data for name, data in entries.items() if not replaced(name)}
        source = destination / item["path"]
        with zipfile.ZipFile(source) as update:
            for name in update.namelist():
                if name.endswith("/"):
                    continue
                logical = re.sub(r"^META-INF/versions/[0-9]+/", "", name)
                if logical == "module-info.class" or name in {"META-INF/MANIFEST.MF", "META-INF/INDEX.LIST"}:
                    continue
                data = update.read(name)
                if logical.startswith(prefix) or name.startswith(metadata):
                    entries[name] = data
                elif name.startswith("META-INF/services/"):
                    lines = entries.get(name, b"").splitlines() + data.splitlines()
                    entries[name] = b"\n".join(dict.fromkeys(lines)) + b"\n"
                elif name.startswith("META-INF/"):
                    # Preserve the dependency's own notices without replacing
                    # the vendor's notices or executable jar manifest.
                    entries[f'META-INF/dependency-notices/{item["name"]}/{name[9:]}'] = data
                else:
                    raise ValueError("Unexpected dependency namespace: " + name)
        source.unlink()
    if any(entries.get(name) != data for name, data in protected.items()):
        raise ValueError("Dependency patch changed a protected vendor resource")
    header = entries["META-INF/MANIFEST.MF"].decode("utf-8").rstrip()
    if "Multi-Release:" not in header:
        header += "\r\nMulti-Release: true"
    entries["META-INF/MANIFEST.MF"] = (header + "\r\n\r\n").encode()
    entries.pop("META-INF/INDEX.LIST", None)
    entries["META-INF/drk-dependency-rebuild.json"] = json.dumps(
        {"vendor_sha256": before, "replacements": replacements}, sort_keys=True).encode()
    # Stable order, timestamp and permissions make the transformation auditable.
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as output:
        for name, data in sorted(entries.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            output.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    result = {"vendor_sha256": before, "installed_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
              "replacements": replacements}
    (destination / "mustang/dependency-rebuild.json").write_text(json.dumps(result, indent=2) + "\n")
