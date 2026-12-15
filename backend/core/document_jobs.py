"""Run one document job; no database, settings or credentials in this module.

The surrounding container supplies the network/filesystem isolation. Process
limits alone are not a sandbox. Never execute user-provided commands here.
"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

MAX_INPUT = 10 * 1024 * 1024
# A bounded 5 MiB embedded XML expands to 6.67 MiB in the private JSON
# response. Public preview responses omit these bytes.
MAX_RESULT = 8 * 1024 * 1024


class DocumentError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def kill_group(process):
    # Also kill descendants after the group leader exits. A timeout on
    # subprocess.run alone only kills that leader (not Ghostscript/Tesseract).
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def run_job(content, *, mode, timeout=120, module="ocrmypdf.document_worker"):
    if mode not in {"xml", "pdf", "ocr", "force_ocr", "validate", "generate", "llm", "letterhead_import", "letterhead_preview"}:
        raise ValueError("Unknown internal job mode")
    if not content or len(content) > MAX_INPUT:
        raise DocumentError("DOCUMENT_SIZE")
    root = str(Path(__file__).resolve().parents[1])
    with tempfile.TemporaryDirectory(prefix="drk-document-") as folder:
        source, output = Path(folder) / "source", Path(folder) / "result.json"
        source.write_bytes(content)
        environment = {
            "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8",
            "PYTHONPATH": root, "PYTHONDONTWRITEBYTECODE": "1",
            "TMPDIR": folder, "OMP_THREAD_LIMIT": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "TESSDATA_PREFIX": "/usr/local/share/tessdata",
        }
        with source.open("rb") as stdin, output.open("wb") as stdout:
            process = subprocess.Popen(
                [sys.executable, "-m", module, mode], stdin=stdin, stdout=stdout,
                stderr=subprocess.DEVNULL, cwd=folder, env=environment,
                start_new_session=True,
            )
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                raise DocumentError("DOCUMENT_TIMEOUT") from None
            finally:
                kill_group(process)
        if process.returncode or output.stat().st_size > MAX_RESULT:
            raise DocumentError("DOCUMENT_RESOURCE_LIMIT")
        try:
            result = json.loads(output.read_bytes())
            if not isinstance(result, dict):
                raise ValueError()
        except (ValueError, OSError):
            raise DocumentError("DOCUMENT_PROCESSING_FAILED") from None
        if not result.get("ok"):
            code = result.get("code")
            allowed = {"LETTERHEAD_PAGES", "LETTERHEAD_FORMAT", "LETTERHEAD_OVERFLOW", "DOCUMENT_INVALID", "DOCUMENT_SIZE", "DOCUMENT_PAGES",
                       "DOCUMENT_DIMENSIONS", "DOCUMENT_TEXT_LIMIT", "DOCUMENT_ENCRYPTED",
                       "DOCUMENT_ATTACHMENTS", "DOCUMENT_AMBIGUOUS_XML", "DOCUMENT_XML_LIMIT",
                       "DOCUMENT_PROCESSING_FAILED", "DOCUMENT_RESOURCE_LIMIT", "DOCUMENT_FONT_UNSUPPORTED"}
            raise DocumentError(code if code in allowed else "DOCUMENT_PROCESSING_FAILED")
        if not isinstance(result.get("result"), dict):
            raise DocumentError("DOCUMENT_PROCESSING_FAILED")
        return result["result"]
