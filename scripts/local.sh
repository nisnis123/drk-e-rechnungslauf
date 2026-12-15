#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ ! -f .local/compose.env ]; then
  python3 scripts/bootstrap_local.py
fi
exec docker compose --env-file .local/compose.env -f compose.local.yml "$@"
