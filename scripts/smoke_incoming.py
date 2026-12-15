#!/usr/bin/env python3
"""Local-only original → validation → PostgreSQL → four-eyes integration.

Creates two synthetic incoming invoices and archives them through the regular
workflow, retaining evidence and restoring the budget. Never sends externally.
"""
import base64
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from smoke_outgoing import API, call, invoice_data

ROOT = Path(__file__).resolve().parents[1]


def upload(path, token, content, filename, data=None, expected=200):
    boundary = "drk-incoming-" + uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="datei"; filename="{filename}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n').encode() + content + b"\r\n"
    if data is not None:
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="data"\r\n\r\n').encode()
        body += json.dumps(data).encode() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    request = Request(API + path, data=body, headers={
        "Authorization": "Bearer " + token, "Content-Type": "multipart/form-data; boundary=" + boundary})
    try:
        with urlopen(request, timeout=180) as response:
            status, raw = response.status, response.read()
    except HTTPError as error:
        status, raw = error.code, error.read()
    assert status == expected, (path, status, raw[:300])
    print("PASS POST", path, status)
    return json.loads(raw)


def main():
    subprocess.run([str(ROOT / "scripts/local.sh"), "exec", "-T", "backend", "python", "-c",
        "from models import registry; from core.config import settings; "
        "from database import SessionLocal; from core.mailbox_state import transport; "
        "assert settings.LOCAL_DEMO_MODE and settings.KEYCLOAK_REALM == 'DRK-local'; "
        "assert settings.SMTP_HOST == 'mailpit'; "
        "db=SessionLocal(); assert transport(db) is None; db.close()"], check=True)
    access = json.loads((ROOT / ".local/access.json").read_text())
    tokens = {}
    for user in ["member", "treasurer", "outsider"]:
        form = urlencode({"grant_type": "password", "client_id": "backend", "username": user,
            "password": access["users"][user]["password"], "scope": "openid profile email"}).encode()
        with urlopen(Request("http://localhost:8080/realms/DRK-local/protocol/openid-connect/token", data=form,
                             headers={"Content-Type": "application/x-www-form-urlencoded"}), timeout=30) as response:
            tokens[user] = json.load(response)["access_token"]
    member, treasurer = tokens["member"], tokens["treasurer"]
    budget = next(x for x in call("/budgets/", member)["items"] if x["name"] == "Testbudget Test-Bereitschaft 2026")
    before = Decimal(str(budget["remaining_amount"]))
    created_ids = []
    try:
        for format_, extension in [("xrechnung", "xml"), ("zugferd", "pdf")]:
            source = invoice_data(betreff="DEMO – keine echte Forderung")
            number = call('/outgoing/number', member, method='POST', data={'budget_id': budget['id'], 'invoice_date': source['rechnungsdatum'], 'key': str(uuid4())})['number']
            source['rechnungsnummer'] = number
            generated = call('/outgoing-e-invoices/generate?budget_id=' + str(budget['id']) + '&format=' + format_, member, method='POST', data=source)
            content = base64.b64decode(generated[extension + "_base64"])
            xml = base64.b64decode(generated["xml_base64"])
            filename = number + "." + extension
            preview = upload("/incoming-e-invoices/preview", member, content, filename)
            assert preview["structured"] and preview["pruefbericht"]["status"] == "gueltig"
            assert preview["suggested"]["amount"] == "119.00"
            value = {"reviewed": True, "invoice": {
                **preview["suggested"], "description": "DEMO – keine echte Forderung",
                "notes": "Automatisierter lokaler Eingangstest; kein externer Versand.",
                "budget_id": budget["id"], "is_outgoing": False}}
            upload("/incoming-e-invoices/invoice", member, content, filename,
                   {**value, "invoice": {**value["invoice"], "amount": "1.00"}}, expected=422)
            created = upload("/incoming-e-invoices/invoice", member, content, filename, value, expected=201)
            invoice_id = created["id"]
            created_ids.append(invoice_id)
            assert created["validation_report"]["input_sha256"] == hashlib.sha256(content).hexdigest()
            assert call(f"/invoices/{invoice_id}/xml", member) == xml
            if extension == "pdf":
                assert call(f"/invoices/{invoice_id}/file", member) == content
            else:
                call(f"/invoices/{invoice_id}/file", member, expected=404)
            call(f"/incoming-e-invoices/invoice/{invoice_id}/source", tokens["outsider"], expected=403)
            source_data = call(f"/incoming-e-invoices/invoice/{invoice_id}/source", member)
            assert source_data["metadata"]["gesamtbetrag_brutto"] == "119.00"
            value["invoice"]["description"] = "DEMO – geprüft, keine echte Forderung"
            updated = call(f"/incoming-e-invoices/invoice/{invoice_id}", member, method="PUT",
                           data=value, version=created["version"])
            call(f"/incoming-e-invoices/invoice/{invoice_id}", member, method="PUT",
                 data=value, version=created["version"], expected=409)
            for who, step, position, expected in [
                (member, "SEND2CHECK", 1, 200), (member, "INVOICE_OK", 2, 403), (treasurer, "INVOICE_OK", 2, 200)]:
                latest = call(f"/invoices/{invoice_id}", member)
                call(f"/workflows/invoice/{invoice_id}/execute", who, method="POST", expected=expected,
                     data={"expected_step_id": step, "expected_step_position": position,
                           "expected_invoice_version": latest["version"]})
            call(f"/incoming-e-invoices/invoice/{invoice_id}", member, method="PUT",
                 data=value, version=updated["version"], expected=409)
            print("PASS", format_, "original, report, exact totals, editing locks and incoming four-eyes")
    finally:
        for invoice_id in created_ids:
            current = call(f"/invoices/{invoice_id}", treasurer)
            if not current["is_archived"]:
                call(f"/workflows/invoice/{invoice_id}/decline", treasurer, method="POST", version=current["version"])
            history = call(f"/invoices/{invoice_id}/history", member)
            assert history["items"]
        after = call(f"/budgets/{budget['id']}", member)
        assert Decimal(str(after["remaining_amount"])) == before
        print("PASS synthetic invoices archived; original files, reports and history retained; budget restored")


if __name__ == "__main__":
    main()
