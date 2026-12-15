"""Run in the production document image with this test folder mounted read-only."""
import asyncio
import io
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import unittest
from unittest.mock import patch

import pikepdf

from core.document_jobs import DocumentError, run_job
from ocrmypdf.main import app


def text_pdf():
    pdf = pikepdf.Pdf.new()
    page = pdf.add_blank_page(page_size=(595, 842))
    page.obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica)))
    page.obj.Contents = pdf.make_stream(b"BT /F1 14 Tf 50 750 Td (Synthetic invoice TEST-123, total EUR 119.00. Please review this test document.) Tj ET")
    output = io.BytesIO()
    pdf.save(output)
    return output.getvalue()


class IsolationTests(unittest.TestCase):
    def test_llm_slow_drip_cannot_extend_total_deadline(self):
        from ocrmypdf import llm
        stopped = threading.Event()
        connected = threading.Event()

        class SlowReply(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                connected.set()
                try:
                    while not stopped.wait(0.05):
                        self.wfile.write(b" ")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), SlowReply)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, {"LLM_ENABLED": "true", "OLLAMA_HOST": "127.0.0.1",
                                        "OLLAMA_PORT": str(server.server_port)}), \
                 patch.object(llm, "LLM_JOB_TIMEOUT", 2):
                started = time.monotonic()
                result = llm.run({"task": "status"})
                elapsed = time.monotonic() - started
            self.assertTrue(connected.is_set())
            self.assertEqual(result["llm_status"], "error")
            self.assertLess(elapsed, 4)
            self.assertGreaterEqual(elapsed, 1.8)
            # The worker must have released its temporary folder on timeout.
            self.assertFalse(list(Path("/tmp").glob("drk-document-*")))
        finally:
            stopped.set()
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_subprocess_does_not_inherit_environment_secrets(self):
        with patch.dict(os.environ, {"DRK_TEST_SECRET_SENTINEL": "secret"}):
            result = run_job(b'{"action":"environment"}', mode="xml", module="worker_checks.fixture")
        self.assertFalse(result["sentinel_present"])

    def test_timeout_kills_grandchildren(self):
        with tempfile.TemporaryDirectory() as folder:
            pidfile = Path(folder) / "pid"
            with self.assertRaises(DocumentError) as exc:
                run_job(json.dumps({"action": "descendant", "pid_file": str(pidfile)}).encode(),
                        mode="xml", timeout=1, module="worker_checks.fixture")
            self.assertEqual(exc.exception.code, "DOCUMENT_TIMEOUT")
            pid = int(pidfile.read_text())
            status = Path(f"/proc/{pid}/status")
            # A killed child may remain a zombie until PID 1 reaps it; it must
            # never remain running/sleeping or hold the temporary input open.
            # SIGKILL has been delivered to the group, but a CPU-throttled
            # descendant may not have been scheduled to exit at this instant.
            deadline = time.monotonic() + 1
            while status.exists() and "State:\tZ" not in status.read_text() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(not status.exists() or "State:\tZ" in status.read_text())

    def test_ocr_text_and_forced_scan_in_real_tools(self):
        for mode in ["ocr", "force_ocr"]:
            result = run_job(text_pdf(), mode=mode)
            self.assertIn("119", result["text"])
            self.assertEqual(result["ocr_performed"], mode == "force_ocr")

    def test_pdf_worker_does_not_claim_validity(self):
        result = run_job(text_pdf(), mode="pdf")
        self.assertEqual(result["validierungs_status"], "nicht_geprueft")
        self.assertIsNone(result["metadaten"])

    def test_request_size_is_rejected_before_multipart(self):
        messages = []

        async def receive():
            self.fail("Oversized request reached the multipart reader")

        async def send(message):
            messages.append(message)

        asyncio.run(app({"type": "http", "method": "POST", "path": "/extract",
                         "headers": [(b"content-length", str(12 * 1024 * 1024).encode())]},
                        receive, send))
        self.assertEqual(messages[0]["status"], 413)
        with self.assertRaises(DocumentError) as exc:
            run_job(b"%PDF-1.7 invalid", mode="pdf")
        self.assertEqual(exc.exception.code, "DOCUMENT_INVALID")

    def test_container_cannot_reach_internet_or_database(self):
        # Connectivity assertion runs only under the Compose internal network.
        with self.assertRaises(OSError):
            socket.create_connection(("1.1.1.1", 443), timeout=1)
        with self.assertRaises(OSError):
            socket.create_connection(("db", 3306), timeout=1)
        self.assertFalse(any(name in os.environ for name in ["DATABASE_URL", "CONFIG_ENCRYPTION_KEY", "SETUP_TOKEN"]))
