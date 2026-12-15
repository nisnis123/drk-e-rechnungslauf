#!/bin/sh
# A known failing requirement must also fail the readiness gate.
set -eu
cd "$(dirname "$0")/.."
exec ./scripts/local.sh exec -T -e LOCAL_MAILPIT_DELIVERY=false backend python - <<'PY'
import sys
import unittest

suite = unittest.defaultTestLoader.discover('tests')
result = unittest.TextTestRunner(verbosity=2).run(suite)
if result.expectedFailures:
    print(f'NOT READY: {len(result.expectedFailures)} documented production blockers remain.')
sys.exit(0 if result.wasSuccessful() and not result.expectedFailures else 1)
PY
