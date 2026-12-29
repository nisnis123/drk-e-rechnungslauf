#!/usr/bin/env python3
"""Validate public fixtures through the local API/proxy without saving invoices."""
import hashlib
import json
from pathlib import Path
import uuid
import xml.etree.ElementTree as ET
from decimal import Decimal

from smoke_auth import api_request, app_session

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / '.local/validation-fixtures'


def main():
    (ROOT / '.local/audit').mkdir(parents=True, exist_ok=True)
    with app_session('treasurer') as http:
        verify_documents(http)
    print('PASS 6 document checks and session logout. No invoice, budget entry or outbound message created.')


def verify_documents(http):
    def upload(content, filename, expected, *, proxy=False):
        boundary = 'drk-validation-' + uuid.uuid4().hex
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="datei"; filename="{filename}"\r\n'
                'Content-Type: application/octet-stream\r\n\r\n').encode() + content + f'\r\n--{boundary}--\r\n'.encode()
        result = api_request(http, 'incoming-e-invoices/rechnung-verarbeiten', body=body,
                             content_type='multipart/form-data; boundary=' + boundary, direct=not proxy, timeout=120)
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
    assert report['engine'] == 'Mustang' and report['engine_version'] == '2.27.0 + dependency rebuild 1'
    assert report['rules_version'] == 'ZUGFeRD 2.6 / Factur-X 1.10'
    manifest = ROOT / 'ocr-service/validation/manifest.json'
    assert report['validator_manifest_sha256'] == hashlib.sha256(manifest.read_bytes()).hexdigest()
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


if __name__ == '__main__':
    main()
