"""Subprocess test payload; mounted only into disposable test containers."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

request = json.load(sys.stdin)
if request["action"] == "environment":
    result = {"ok": True, "result": {"sentinel_present": "DRK_TEST_SECRET_SENTINEL" in os.environ}}
    print(json.dumps(result))
elif request["action"] == "descendant":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    Path(request["pid_file"]).write_text(str(child.pid))
    time.sleep(30)
