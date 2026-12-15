#!/bin/sh
set -eu
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# The installed command fetches a release. Running a downloaded ZIP updates from that file.
if [ "${1-}" = update ]; then
    shift
    set -- update-github "$@"
fi
exec python3 -I "$base/current/rechnungen.zip" --directory "$base" "$@"
