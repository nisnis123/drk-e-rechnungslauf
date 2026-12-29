"""One bounded parsing job. Receives no database credentials or application keys."""
import json
import os
import resource
import sys


def main():
    maximum = int(os.environ.get("MAX_MAIL_MESSAGE_SIZE", 25 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CPU, (15, 15))
    resource.setrlimit(resource.RLIMIT_FSIZE, (2 * maximum + 1024 * 1024, 2 * maximum + 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    raw = sys.stdin.buffer.read(maximum + 1)
    try:
        if sys.argv[1:] == ['xml']:
            from core.einvoice_extract import cii_digest
            result = {"ok": True, "result": {"digest": cii_digest(raw)}}
        else:
            from core.mailbox_mime import parse_incoming
            result = {"ok": True, "message": parse_incoming(raw)}
    except Exception:
        result = {"ok": False, "error_code": "MIME_PARSE_FAILED"}
    sys.stdout.write(json.dumps(result, ensure_ascii=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
