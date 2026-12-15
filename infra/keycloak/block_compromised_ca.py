"""Build-time mitigation of RHSB-2026-012 / CVE-2026-114406.

Use certificates already shipped by the vendor. Never download trust anchors.
Root labels are specified by the Red Hat security bulletin. The extracted
system and Java stores are verified after regeneration, including on rebuilds
where the vendor has already removed these authorities.
"""
import argparse
from pathlib import Path
import re
import subprocess

NAMES = ("AAA Certificate Services", "Comodo AAA Services", "emSign ECC Root CA - G3")


def affected_certificates(bundle):
    certificates = re.findall(rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", bundle, re.S)
    if len(certificates) < 50:
        raise RuntimeError("Unexpected CA bundle; refusing to modify an incomplete trust store.")
    result = []
    for certificate in certificates:
        subject = subprocess.check_output(["openssl", "x509", "-noout", "-subject", "-nameopt", "sep_multiline"],
                                          input=certificate).decode("utf-8", errors="replace")
        if any(line.strip() == "CN=" + name or line.strip() == "CN = " + name
               for name in NAMES for line in subject.splitlines()):
            result.append(certificate)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    pem = args.root / "etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem"
    affected = affected_certificates(pem.read_bytes())
    if args.check:
        if affected:
            raise RuntimeError("Compromised root remains in the system TLS trust store.")
        # Read the generated store with the build-stage JDK; the target chroot
        # intentionally has no /proc, required by the JVM launcher.
        java_store = args.root / "etc/pki/ca-trust/extracted/java/cacerts"
        java = subprocess.check_output(["keytool", "-list", "-rfc", "-keystore", str(java_store), "-storepass", "changeit"])
        if affected_certificates(java):
            raise RuntimeError("Compromised root remains in the Java trust store.")
        print("Verified: affected root CAs are absent from both system TLS and Java trust stores.")
        return
    blocklist = args.root / "etc/pki/ca-trust/source/blocklist"
    blocklist.mkdir(exist_ok=True)
    import hashlib
    for certificate in affected:
        digest = hashlib.sha256(certificate).hexdigest()
        (blocklist / ("rhsb-2026-012-" + digest + ".pem")).write_bytes(certificate + b"\n")
    print(f"Added {len(affected)} vendor-provided root certificates to the persistent blocklist.")


if __name__ == "__main__":
    main()
