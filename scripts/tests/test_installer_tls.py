"""Real loopback TLS checks: NAT-independent connection must retain CA/SNI/Host checks."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from installer.runtime import tls_ready


class Handler(BaseHTTPRequestHandler):
    status = 200
    body = b'{"configured": false}'

    def do_GET(self):
        self.server.last_host = self.headers['Host']
        self.server.last_path = self.path
        self.send_response(self.status)
        self.send_header('Content-Length', str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args):
        pass


class InstallerTLSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        folder = Path(cls.temp.name)
        key, cert = folder/'key.pem', folder/'cert.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-subj', '/CN=verein.dyndns.example.org', '-addext', 'subjectAltName=DNS:verein.dyndns.example.org',
                        '-keyout', str(key), '-out', str(cert)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.cert = cert
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        context.set_servername_callback(lambda sock, name, ctx: setattr(cls, 'last_sni', name))
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        cls.addClassCleanup(cls.server.server_close)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.server.shutdown)
        cls.settings = {'domain':'verein.dyndns.example.org', 'https_port':cls.server.server_port, 'listen_address':'0.0.0.0'}

    def setUp(self):
        Handler.status, Handler.body = 200, b'{"configured": false}'

    def trusted(self):
        return patch.dict(os.environ, {'SSL_CERT_FILE':str(self.cert)})

    def test_local_connection_works_without_public_dns_but_retains_host_and_sni(self):
        with self.trusted():
            self.assertTrue(tls_ready(self.settings, local=True, attempts=1))
        self.assertEqual(self.last_sni, self.settings['domain'])
        self.assertEqual(self.server.last_host, f'{self.settings["domain"]}:{self.server.server_port}')
        self.assertEqual(self.server.last_path, '/api/v1/auth/status')

    def test_untrusted_certificate_fails(self):
        # A normal system trust store must not accept the private test certificate.
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(tls_ready(self.settings, local=True, attempts=1))

    def test_wrong_hostname_fails_even_with_trusted_certificate(self):
        with self.trusted():
            self.assertFalse(tls_ready({**self.settings,'domain':'someone-else.example.org'}, local=True, attempts=1))

    def test_http_and_application_errors_are_not_success(self):
        with self.trusted():
            for status, body in [(503,b'{"configured": false}'), (200,b'{}'), (200,b'not-json'),
                                 (200,b'{"configured": "false"}'), (200,b'x'*65537)]:
                with self.subTest(status=status,body_length=len(body)):
                    Handler.status, Handler.body = status, body
                    self.assertFalse(tls_ready(self.settings, local=True, attempts=1))


if __name__ == '__main__':
    unittest.main()
