#!/bin/sh
# This shell prefix and the following ZIP form one executable release package.
set -eu
for rechnungen_python in python3 python3.15 python3.14 python3.13 python3.12 python3.11; do
    if command -v "$rechnungen_python" >/dev/null 2>&1 && "$rechnungen_python" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
        exec "$rechnungen_python" -I "$0" "$@"
    fi
done
if [ "$(id -u)" != 0 ] || [ "$(uname -s)" != Linux ] || ! command -v apt-get >/dev/null 2>&1; then
    echo 'Python 3.11+ erforderlich. Auf Debian 12/13 oder Ubuntu 24.04/26.04: sudo sh rechnungen.zip' >&2
    exit 1
fi
umask 077
export DEBIAN_FRONTEND=noninteractive
apt-get -o DPkg::Lock::Timeout=120 update
apt-get -y --no-remove --no-install-recommends -o DPkg::Lock::Timeout=120 install python3
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo 'Die Paketquellen liefern kein Python 3.11+. Bitte zuerst das Betriebssystem aktualisieren.' >&2
    exit 1
fi
exec python3 -I "$0" "$@"
exit 1
