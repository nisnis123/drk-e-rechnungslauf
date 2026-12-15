"""Exercise raw ASGI streams, including requests without Content-Length."""
import asyncio
import json
import unittest
from unittest.mock import patch

from invoice_fixture_ids import invoice_fixture_id
from core.request_limits import RequestLimits


class RequestLimitsTests(unittest.IsolatedAsyncioTestCase):
    async def test_branding_limits_cover_background_and_both_logo_routes(self):
        paths = ("/api/v1/admin/branding/background", "/api/v1/admin/branding/logo/light", "/api/v1/admin/branding/logo/dark")
        with patch("core.request_limits.MAX_IMAGE_BYTES", 8):
            for path in paths:
                entered, sent, _ = await self.execute(self.scope(path=path, headers=[(b"content-length", b"70000")]), [])
                self.assertEqual(entered, []); self.assertEqual(sent[0]["status"], 413)
                entered, sent, _ = await self.execute(self.scope(path=path), [
                    {"type": "http.request", "body": b"x" * 40000, "more_body": True},
                    {"type": "http.request", "body": b"x" * 40000, "more_body": False}])
                self.assertEqual(entered, []); self.assertEqual(sent[0]["status"], 413)

    async def test_only_one_image_body_is_buffered_at_a_time(self):
        async def endpoint(*args):
            raise AssertionError("Full image slot must reject before parsing")
        async def receive():
            raise AssertionError("Full image slot must reject before reading")
        sent = []
        async def send(message):
            sent.append(message)
        middleware = RequestLimits(endpoint)
        await middleware.image_slots.acquire()
        try:
            await middleware(self.scope(path="/api/v1/admin/branding/logo/light"), receive, send)
            self.assertEqual(sent[0]["status"], 503)
            self.assertFalse(middleware.slots.locked())
        finally:
            middleware.image_slots.release()

    def scope(self, *, path="/api/v1/invoices/", headers=None):
        return {"type": "http", "method": "POST", "path": path, "headers": headers or []}

    async def execute(self, scope, chunks, **options):
        entered, sent, received = [], [], []

        async def endpoint(scope, receive, send):
            entered.append(True)
            received.append(await receive())
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        queue = iter(chunks)

        async def receive():
            return next(queue)

        async def send(message):
            sent.append(message)
        await RequestLimits(endpoint, json_limit=8, upload_limit=16, **options)(scope, receive, send)
        return entered, sent, received

    async def test_oversized_declaration_rejected_without_reading_or_parsing(self):
        entered, sent, _ = await self.execute(self.scope(headers=[(b"content-length", b"9")]), [])
        self.assertEqual(entered, [])
        self.assertEqual(sent[0]["status"], 413)

    async def test_chunked_body_cannot_bypass_limit(self):
        entered, sent, _ = await self.execute(self.scope(), [
            {"type": "http.request", "body": b"12345", "more_body": True},
            {"type": "http.request", "body": b"6789", "more_body": False},
        ])
        self.assertEqual(entered, [])
        self.assertEqual(sent[0]["status"], 413)

    async def test_body_replayed_exactly_and_upload_paths_have_separate_limit(self):
        for path, expected in [(f"/api/v1/invoices/{invoice_fixture_id(1)}/upload", 200),
                               (f"/api/v1/invoices/{invoice_fixture_id(1)}/upload-xml", 200),
                               ("/api/v1/ocr/", 200),
                               ("/api/v1/incoming-e-invoices/rechnung-verarbeiten", 200),
                               ("/api/v1/admin/identity/proposal", 413)]:
            entered, sent, received = await self.execute(self.scope(path=path), [
                {"type": "http.request", "body": b"12345", "more_body": True},
                {"type": "http.request", "body": b"6789", "more_body": False},
            ])
            self.assertEqual(sent[0]["status"], expected)
            if entered:
                self.assertEqual(received[0]["body"], b"123456789")

    async def test_malformed_duplicate_and_mismatching_lengths_fail(self):
        for headers in [[(b"content-length", b"-1")], [(b"content-length", b" " * 20)],
                        [(b"content-length", b"1"), (b"content-length", b"1")],
                        [(b"content-length", b"1"), (b"transfer-encoding", b"chunked")],
                        [(b"content-length", b"2")]]:
            entered, sent, _ = await self.execute(self.scope(headers=headers),
                [{"type": "http.request", "body": b"x", "more_body": False}])
            self.assertEqual(entered, [])
            self.assertEqual(sent[0]["status"], 400)

    async def test_compressed_body_rejected_and_scim_error_format_preserved(self):
        _, sent, _ = await self.execute(self.scope(path="/api/v1/scim/v2/Users",
            headers=[(b"content-encoding", b"gzip")]), [])
        self.assertEqual(sent[0]["status"], 415)
        self.assertIn((b"content-type", b"application/scim+json"), sent[0]["headers"])
        self.assertEqual(json.loads(sent[1]["body"])["status"], "415")

    async def test_slow_body_times_out_before_endpoint_and_releases_slot(self):
        entered, sent = [], []

        async def endpoint(*args):
            entered.append(True)

        async def receive():
            await asyncio.sleep(1)

        async def send(message):
            sent.append(message)
        middleware = RequestLimits(endpoint, timeout=0.01, concurrency=1)
        await middleware(self.scope(), receive, send)
        self.assertEqual(entered, [])
        self.assertEqual(sent[0]["status"], 408)
        self.assertFalse(middleware.slots.locked())

    async def test_concurrency_limit_returns_retry_instead_of_unbounded_queue(self):
        entered, sent = [], []

        async def endpoint(*args):
            entered.append(True)

        async def receive():
            raise AssertionError("Body must not be consumed without a slot")

        async def send(message):
            sent.append(message)
        middleware = RequestLimits(endpoint, concurrency=1)
        await middleware.slots.acquire()
        await middleware(self.scope(), receive, send)
        self.assertEqual(entered, [])
        self.assertEqual(sent[0]["status"], 503)
        self.assertIn((b"retry-after", b"1"), sent[0]["headers"])
        middleware.slots.release()
