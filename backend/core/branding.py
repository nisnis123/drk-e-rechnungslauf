"""Resource-bounded image optimization, isolated from application credentials."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

from fastapi import HTTPException
from core.branding_limits import MAX_IMAGE_BYTES, MAX_BACKGROUND_BYTES, MAX_LOGO_BYTES

_image_slots = threading.BoundedSemaphore(1)


def sanitize_image(data: bytes, kind="background"):
    if kind not in {"background", "logo"}:
        raise ValueError("Unknown image purpose")
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "Bitte ein Bild mit höchstens 32 MiB auswählen. Größere Originale zuvor verkleinern.")
    if not _image_slots.acquire(blocking=False):
        raise HTTPException(503, "Die Bildverarbeitung ist ausgelastet. Bitte erneut versuchen.")
    try:
        root = Path(__file__).resolve().parents[1]
        env = {"PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1"}
        with tempfile.TemporaryDirectory(prefix="drk-branding-") as folder:
            source, output = Path(folder) / "source", Path(folder) / "result"
            source.write_bytes(data)
            with source.open("rb") as stdin, output.open("wb") as stdout:
                result = subprocess.run([sys.executable, "-m", "app.branding_image_worker", kind],
                    stdin=stdin, stdout=stdout, stderr=subprocess.DEVNULL, cwd=folder,
                    env=env, timeout=30, start_new_session=True, check=False)
            if result.returncode or output.stat().st_size > 2 * MAX_BACKGROUND_BYTES:
                raise HTTPException(422, "Das Bild konnte innerhalb der sicheren Speicher- und Zeitgrenzen nicht verarbeitet werden. Bitte ein kleineres Original auswählen.")
            payload = json.loads(output.read_bytes())
            if not payload.get("ok"):
                raise HTTPException(422, payload.get("error", "Das Bild konnte nicht verarbeitet werden."))
            content = base64.b64decode(payload.pop("content"), validate=True)
            limit = MAX_BACKGROUND_BYTES if kind == "background" else MAX_LOGO_BYTES
            if not content or len(content) > limit:
                raise ValueError("Invalid output")
            return {"content": content, "info": payload["info"]}
    except HTTPException:
        raise
    except subprocess.TimeoutExpired:
        raise HTTPException(422, "Die Bildverarbeitung dauert zu lange. Bitte ein kleineres Original auswählen.") from None
    except (ValueError, OSError, KeyError):
        raise HTTPException(422, "Das Bild ist beschädigt oder konnte nicht verarbeitet werden.") from None
    finally:
        _image_slots.release()


def sanitize_background(data: bytes) -> bytes:
    return sanitize_image(data)["content"]
