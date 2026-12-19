#!/usr/bin/env python3
"""Exercise the real local database/Keycloak/API stack using synthetic accounts only."""
import json
from pathlib import Path
import time
import subprocess
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from smoke_outgoing import check_smoke_environment, invoice_data

ROOT = Path(__file__).resolve().parents[1]
(ROOT / '.local/audit').mkdir(parents=True, exist_ok=True)
access = json.loads((ROOT / '.local/access.json').read_text())
API = 'http://localhost:8000'
checks = []


def request(url, method='GET', data=None, token=None, headers=None):
    headers = dict(headers or {})
    if token:
        headers['Authorization'] = 'Bearer ' + token
    if isinstance(data, dict):
        data = json.dumps(data).encode()
        headers['Content-Type'] = 'application/json'
    try:
        with urlopen(Request(url, data=data, method=method, headers=headers), timeout=180) as response:
            return response.status, response.read(), response.headers
    except HTTPError as error:
        return error.code, error.read(), error.headers


def check(label, result, expected=200):
    status, body, headers = result
    passed = status == expected
    checks.append({'check': label, 'status': status, 'expected': expected, 'passed': passed})
    print(('PASS' if passed else 'FAIL') + f' {label}: HTTP {status}')
    if not passed:
        raise RuntimeError(f'{label}: expected {expected}, received {status}; {body[:200]!r}')
    return body


def upload(url, field, filename, content, token, version=None):
    boundary = 'drk-' + uuid.uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
            'Content-Type: application/pdf\r\n\r\n').encode() + content + f'\r\n--{boundary}--\r\n'.encode()
    headers = {'Content-Type': 'multipart/form-data; boundary=' + boundary}
    if version is not None:
        headers['If-Match'] = str(version)
    return request(url, 'POST', body, token, headers)


try:
    deadline = time.monotonic() + 120
    urls = [API + '/health', 'http://localhost:8080/realms/DRK-local/.well-known/openid-configuration',
            'http://localhost:3000/login', 'http://localhost:8025/api/v1/info']
    for url in urls:
        while True:
            try:
                result = request(url)
                if result[0] == 200:
                    check('Ready ' + url, result)
                    if url == 'http://localhost:3000/login':
                        headers = result[2]
                        directives = headers.get('Content-Security-Policy', '').split(';')
                        if ("frame-ancestors 'none'" not in {d.strip() for d in directives}
                                or headers.get('X-Frame-Options') != 'DENY'):
                            raise RuntimeError('Frame-Schutz der Anmeldeseite fehlt.')
                    break
            except (URLError, ConnectionError, TimeoutError):
                pass
            if time.monotonic() > deadline:
                raise RuntimeError('Startup timeout: ' + url)
            time.sleep(2)
    check('Mailpit rejects unlisted hosts',
          request('http://localhost:8025/api/v1/info', headers={'Host': 'unlisted.invalid:8025'}), expected=403)
    check_smoke_environment()
    tokens = {}
    for username in access['users']:
        form = urlencode({'grant_type': 'password', 'client_id': 'backend', 'username': username,
                          'password': access['users'][username]['password'], 'scope': 'openid profile email'}).encode()
        body = check('Keycloak login ' + username,
                      request('http://localhost:8080/realms/DRK-local/protocol/openid-connect/token',
                              'POST', form, headers={'Content-Type': 'application/x-www-form-urlencoded'}))
        tokens[username] = json.loads(body)['access_token']
        check('API profile ' + username, request(API + '/api/v1/users/me', token=tokens[username]))
    check('Anonymous invoice access denied', request(API + '/api/v1/invoices/'), 401)
    check('Anonymous document generation denied', request(API + '/api/v1/outgoing-e-invoices/generate-xrechnung-xml', 'POST', {}), 401)
    check('User administration denied for member', request(API + '/api/v1/users/', token=tokens['member']), 403)
    check('Admin user listing', request(API + '/api/v1/users/', token=tokens['admin']))
    # Other smoke tests deliberately retain archived evidence. Search for the
    # seeded fixtures instead of assuming they remain on the newest first page.
    samples = {}
    for number in ('DEMO-OTHER-001', 'DEMO-IN-001'):
        invoices = json.loads(check('Treasurer invoice list ' + number,
                                    request(API + '/api/v1/invoices/?search=' + number, token=tokens['treasurer'])))
        samples.update({x['invoice_number']: x for x in invoices['items'] if not x.get('is_archived')})
    if not {'DEMO-OTHER-001', 'DEMO-IN-001'} <= samples.keys():
        raise RuntimeError('Demobelege fehlen oder sind archiviert. Eine frische lokale Demo mit aktivem Standardprozess und app.seed_local verwenden.')
    outsider_invoice = samples['DEMO-OTHER-001']
    own_invoice = samples['DEMO-IN-001']
    check('Own invoice readable', request(API + f'/api/v1/invoices/{own_invoice["id"]}', token=tokens['member']))
    check('Other organization denied', request(API + f'/api/v1/invoices/{outsider_invoice["id"]}', token=tokens['member']), 403)
    check('Workflow for treasurer', request(API + f'/api/v1/workflows/invoice/{own_invoice["id"]}', token=tokens['treasurer']))
    check('Dashboard on MySQL', request(API + '/api/v1/dashboard/summary/comprehensive', token=tokens['treasurer']))
    check('Budget listing on MySQL', request(API + '/api/v1/budgets/', token=tokens['treasurer']))
    check('Frontend API proxy requires authentication', request('http://localhost:3000/api/v1/invoices/'), 401)
    check('Frontend API proxy forwards access token', request('http://localhost:3000/api/v1/invoices/', token=tokens['treasurer']))
    check('Workflow action permissions', request(API + f'/api/v1/workflows/invoice/{own_invoice["id"]}/actionrequired/', token=tokens['treasurer']))
    check('Keycloak user synchronization', request(API + '/api/v1/users/sync', 'POST', token=tokens['admin']))
    # Reuse synthetic data; no real bank account or implicit organization data.
    metadata = invoice_data(betreff="DEMO – keine echte Forderung")
    reservation = json.loads(check('Reserve automatic number', request(API + '/api/v1/outgoing/number', 'POST', {'budget_id': own_invoice['budget_id'], 'invoice_date': metadata['rechnungsdatum'], 'key': str(uuid.uuid4())}, tokens['treasurer'])))
    metadata['rechnungsnummer'] = reservation['number']
    pdf = check('Generate PDF with embedded XML', request(API + '/api/v1/outgoing-e-invoices/generate-einvoice-pdf?budget_id=' + str(own_invoice['budget_id']), 'POST', metadata, tokens['treasurer']))
    assert pdf.startswith(b'%PDF-')
    check('Save synthetic PDF on demo invoice', upload(API + f'/api/v1/invoices/{own_invoice["id"]}/upload', 'file', 'synthetic.pdf', pdf, tokens['treasurer'], own_invoice['version']))
    downloaded = check('Download saved PDF', request(API + f'/api/v1/invoices/{own_invoice["id"]}/file', token=tokens['member']))
    assert pdf == downloaded
    imported = json.loads(check('Extract embedded invoice XML', upload(API + '/api/v1/incoming-e-invoices/rechnung-verarbeiten', 'datei', 'synthetic.pdf', pdf, tokens['treasurer'])))
    assert imported['metadaten']['rechnungsnummer'] == metadata['rechnungsnummer']
    for query, performed in [('', False), ('?force_ocr=true', True)]:
        ocr = json.loads(check('OCR ' + ('scan' if performed else 'text'), upload(API + '/api/v1/ocr/' + query, 'file', 'synthetic.pdf', pdf, tokens['treasurer'])))
        assert ocr['success'] and len(ocr['text']) > 40 and ocr['ocr_performed'] == performed
        assert ocr['llm_status'] == 'disabled'
    check('Reject invalid PDF upload', upload(API + '/api/v1/ocr/', 'file', 'synthetic.pdf', b'not a PDF', tokens['member']), 400)
    # Mail class is exercised against Mailpit only. No message leaves the local stack.
    subprocess.run([str(ROOT / 'scripts/local.sh'), 'exec', '-T', 'backend', 'python', '-c',
        'from core.config import settings; assert settings.SMTP_HOST == "mailpit"; '
        'from workflows.mail import Mail; m=Mail("DRK local smoke test", text_body="Synthetic test only"); '
        'm.set_address("to", "test@example.org"); m.send(); assert m.status == "Gesendet"'], check=True)
    messages = json.loads(check('Test mail captured by Mailpit', request('http://localhost:8025/api/v1/messages')))
    assert any(m['Subject'] == 'DRK local smoke test' for m in messages['messages'])
    check('Old browser token exchange removed', request('http://localhost:3000/api/auth/callback', 'POST', {}), 410)
    check('Old browser token refresh removed', request('http://localhost:3000/api/auth/refresh', 'POST', {}), 410)
    check('Session without cookie denied', request('http://localhost:3000/api/v1/auth/session'), 401)
    check('Logout origin protection', request('http://localhost:3000/api/v1/auth/logout', 'POST', {}, headers={'Origin': 'https://attacker.invalid'}), 403)
finally:
    (ROOT / '.local/audit/live-smoke.json').write_text(json.dumps(checks, indent=2) + '\n')
