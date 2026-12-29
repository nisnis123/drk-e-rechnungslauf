"""Bounded subprocess boundary for untrusted incoming MIME/XML."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from core.config import settings
from core.mailbox_connections import MailboxError
from core.document_jobs import DocumentError, run_job


def invoice_digest(xml):
    """Keep untrusted XML out of API and mailbox worker processes."""
    if not xml:
        return None
    try:
        return run_job(xml, mode='xml', module='app.mail_parse_worker', timeout=10)['digest']
    except (DocumentError, OSError):
        return None  # Identity unavailable: keep separate originals.


def parse_message(raw):
    if len(raw) > settings.MAX_MAIL_MESSAGE_SIZE:
        raise MailboxError("MESSAGE_TOO_LARGE")
    root = Path(__file__).resolve().parents[1]
    # Do not inherit DATABASE_URL, provider credentials or the encryption key.
    environment = {
        "PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONPATH": str(root),
        "PYTHONDONTWRITEBYTECODE": "1",
        "MAX_UPLOAD_SIZE": str(settings.MAX_UPLOAD_SIZE),
        "MAX_MAIL_MESSAGE_SIZE": str(settings.MAX_MAIL_MESSAGE_SIZE),
    }
    with tempfile.TemporaryDirectory(prefix="drk-mail-parse-") as folder:
        source, output = Path(folder) / "source.eml", Path(folder) / "parsed.json"
        source.write_bytes(raw)
        try:
            with source.open("rb") as stdin, output.open("wb") as stdout:
                process = subprocess.run([sys.executable, "-m", "app.mail_parse_worker"], stdin=stdin,
                    stdout=stdout, stderr=subprocess.DEVNULL, cwd=folder, env=environment,
                    timeout=20, start_new_session=True, check=False)
            if process.returncode or output.stat().st_size > 2 * settings.MAX_MAIL_MESSAGE_SIZE + 1024 * 1024:
                raise MailboxError("MIME_RESOURCE_LIMIT")
            result = json.loads(output.read_bytes())
            if not result.get("ok") or not isinstance(result.get("message"), dict):
                raise MailboxError("MIME_PARSE_FAILED")
            return result["message"]
        except subprocess.TimeoutExpired:
            raise MailboxError("MIME_RESOURCE_LIMIT") from None
        except (ValueError, OSError):
            raise MailboxError("MIME_PARSE_FAILED") from None
