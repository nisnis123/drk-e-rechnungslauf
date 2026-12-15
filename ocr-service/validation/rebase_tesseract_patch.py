"""Rebase one deletion-only hunk onto the hash-pinned 5.5.3 release context.

Upstream had added a three-line ClassPruners initialization after the release.
The security patch removes that initialization again because it changes the
constructor to in-class std::array initialization. Those three old lines are
absent in 5.5.3, so omit their deletion. All added security code stays identical.
"""
from pathlib import Path

path = Path("/patches/01-intproto.patch")
source = path.read_text()
obsolete = (
    "-  for (int i = 0; i < MAX_NUM_CLASS_PRUNERS; i++) {\n"
    "-    ClassPruners[i] = nullptr;\n"
    "-  }\n"
)
header = "@@ -583,41 +582,36 @@"
if source.count(obsolete) != 1 or source.count(header) != 1:
    raise ValueError("Unexpected upstream patch context")
Path("/patches/01-intproto.upstream.txt").write_text(source)
path.write_text(source.replace(obsolete, "").replace(header, "@@ -583,38 +582,36 @@"))
