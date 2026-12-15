#!/usr/bin/env python3
"""Validate public fixtures through the local API/proxy without saving invoices."""
import hashlib
import json
from pathlib import Path
import uuid
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
from decimal import Decimal

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / '.local/validation-fixtures'


def main():
    # Fixed loopback demo realm: no external identity provider or mailbox access.
    access = json.loads((ROOT / '.local/access.json').read_text())
    form = urlencode({'grant_type': 'password', 'client_id': 'backend', 'username': 'treasurer',
                      'password': access['users']['treasurer']['password'], 'scope': 'openid profile email'}).encode()
    with urlopen(Request('http://localhost:8080/realms/DRK-local/protocol/openid-connect/token',
                         data=form, headers={'Content-Type': 'application/x-www-form-urlencoded'}), timeout=30) as response:
        token = json.load(response)['access_token']

    def upload(content, filename, expected, *, proxy=False):
        boundary = 'drk-validation-' + uuid.uuid4().hex
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="datei"; filename="{filename}"\r\n'
                'Content-Type: application/octet-stream\r\n\r\n').encode() + content + f'\r\n--{boundary}--\r\n'.encode()
        port = 3000 if proxy else 8000
        url = f'http://localhost:{port}/api/v1/incoming-e-invoices/rechnung-verarbeiten'
        request = Request(url, data=body, headers={'Authorization': 'Bearer ' + token,
                           'Content-Type': 'multipart/form-data; boundary=' + boundary})
        with urlopen(request, timeout=120) as response:
            result = json.load(response)
        report = result['pruefbericht']
        assert report['status'] == expected, (filename, report['status'])
        assert report['input_sha256'] == hashlib.sha256(content).hexdigest()
        assert result['validierungs_status'] == (expected if expected in {'gueltig', 'ungueltig'} else 'nicht_geprueft')
        print('PASS', filename, 'proxy' if proxy else 'API', expected)
        return report

    for name in ['kosit-01.01a-INVOICE_ubl.xml', 'kosit-01.01a-INVOICE_uncefact.xml']:
        upload((FIXTURES / name).read_bytes(), name, 'gueltig')
    name = 'zugferd_2p1_EXTENDED_PDFA-3A.pdf'
    report = upload((FIXTURES / name).read_bytes(), name, 'gueltig', proxy=True)
    assert report['pdfa_valid'] and report['xml_valid']
    (ROOT / '.local/audit/validator-example-report.json').write_text(json.dumps(report, ensure_ascii=False))
    xml = ET.fromstring((FIXTURES / 'kosit-01.01a-INVOICE_ubl.xml').read_bytes())
    amount = xml.find('.//{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}PayableAmount')
    amount.text = str(Decimal(amount.text) + 1)
    report = upload(ET.tostring(xml), 'changed-total.xml', 'ungueltig', proxy=True)
    (ROOT / '.local/audit/validator-negative-report.json').write_text(json.dumps(report, ensure_ascii=False))
    name = '01.01a-INVOICE_ubl.xml'
    upload((FIXTURES / name).read_bytes(), name, 'nicht_unterstuetzt')
    name = 'validAvoir_FR_type380_BASICWL.pdf'
    assert upload((FIXTURES / name).read_bytes(), name, 'gueltig')['partial_profile']
    print('PASS 6 document checks; no invoice, budget entry or outbound message created')


if __name__ == '__main__':
    main()
