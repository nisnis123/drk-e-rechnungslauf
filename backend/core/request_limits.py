"""Reject oversized/slow HTTP bodies before FastAPI parses JSON or multipart."""
import asyncio
import json
import re
from core.branding_limits import MAX_IMAGE_BYTES


from core.invoice_ids import UUID_PATTERN

class RequestLimits:
    def __init__(self, app, *, json_limit=1024 * 1024, upload_limit=11 * 1024 * 1024,
                 timeout=60, concurrency=16, upload_paths=None):
        self.app = app
        self.json_limit = json_limit
        self.upload_limit = upload_limit
        self.timeout = timeout
        self.slots = asyncio.Semaphore(concurrency)
        self.image_slots = asyncio.Semaphore(1)
        self.upload_paths = re.compile(upload_paths or (
            rf"^/api/v1/(?:bank-import/(?:preview|confirm)|admin/letterhead/source|invoices/{UUID_PATTERN}/upload(?:-xml)?|ocr/?|incoming-e-invoices/(?:rechnung-verarbeiten|preview|invoice))$"))

    async def reject(self, scope, send, status, detail):
        scim = scope.get("path", "").startswith("/api/v1/scim/v2")
        content = ({"schemas": ["urn:ietf:params:scim:api:messages:2.0:Error"],
                    "status": str(status), "detail": detail} if scim else {"detail": detail})
        body = json.dumps(content, ensure_ascii=False).encode()
        headers = [(b"content-type", b"application/scim+json" if scim else b"application/json"),
                   (b"content-length", str(len(body)).encode()), (b"cache-control", b"no-store"),
                   (b"x-content-type-options", b"nosniff")]
        if status == 503:
            headers.append((b"retry-after", b"1"))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        lengths = [value for key, value in scope["headers"] if key == b"content-length"]
        transfer = any(key == b"transfer-encoding" for key, _ in scope["headers"])
        if len(lengths) > 1 or (lengths and transfer):
            return await self.reject(scope, send, 400, "Widersprüchliche Größenangaben.")
        length = None
        if lengths:
            value = lengths[0]
            if not value or len(value) > 10 or not value.isdigit():
                return await self.reject(scope, send, 400, "Ungültige Größenangabe.")
            length = int(value)
        limit = self.upload_limit if self.upload_paths.fullmatch(scope.get("path", "")) else self.json_limit
        image_upload = scope.get("path") in {"/api/v1/admin/branding/background", "/api/v1/admin/branding/logo/light", "/api/v1/admin/branding/logo/dark"}
        if image_upload:
            limit = MAX_IMAGE_BYTES + 64 * 1024
        if length is not None and length > limit:
            return await self.reject(scope, send, 413, "Die Anfrage überschreitet die zulässige Größe.")
        if any(key == b"content-encoding" and value.lower() != b"identity" for key, value in scope["headers"]):
            return await self.reject(scope, send, 415, "Komprimierte Anfragen werden nicht unterstützt.")
        if scope["method"] in {"GET", "HEAD", "OPTIONS"} and not transfer and length in (None, 0):
            return await self.app(scope, receive, send)
        slots = self.image_slots if image_upload else self.slots
        try:
            await asyncio.wait_for(slots.acquire(), timeout=0.1)
        except TimeoutError:
            return await self.reject(scope, send, 503, "Die Verarbeitung ist ausgelastet. Bitte erneut versuchen.")
        try:
            body = bytearray()
            deadline = asyncio.get_running_loop().time() + self.timeout
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    return await self.reject(scope, send, 408, "Zeitlimit beim Übertragen der Anfrage überschritten.")
                try:
                    message = await asyncio.wait_for(receive(), timeout=remaining)
                except TimeoutError:
                    return await self.reject(scope, send, 408, "Zeitlimit beim Übertragen der Anfrage überschritten.")
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > limit:
                    return await self.reject(scope, send, 413, "Die Anfrage überschreitet die zulässige Größe.")
                body.extend(chunk)
                if not message.get("more_body", False):
                    break
            if length is not None and len(body) != length:
                return await self.reject(scope, send, 400, "Die übertragene Größe stimmt nicht mit der Angabe überein.")
            consumed = False

            async def replay():
                nonlocal consumed
                if consumed:
                    return await receive()
                consumed = True
                value = bytes(body)
                body.clear()
                return {"type": "http.request", "body": value, "more_body": False}

            await self.app(scope, replay, send)
        finally:
            slots.release()
