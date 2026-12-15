#!/usr/bin/env python3
"""Local-only generation → PostgreSQL → offline delivery without an active mailbox.

Creates one synthetic, explicitly labelled invoice and finally rejects/archives
it through the normal API, restoring its budget balance. Evidence is retained.
Never use against a production environment or configured external mailbox.
"""
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from tests.invoice_samples import invoice_data

API = "http://localhost:3000/api/v1"


def call(path, token, *, method="GET", data=None, version=None, expected=200):
    headers = {"Authorization": "Bearer " + token}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if version is not None:
        headers["If-Match"] = str(version)
    req = Request(API + path, method=method, headers=headers,
                  data=json.dumps(data).encode() if data is not None else None)
    try:
        with urlopen(req, timeout=180) as response:
            status, raw, response_headers = response.status, response.read(), response.headers
    except HTTPError as error:
        status, raw, response_headers = error.code, error.read(), error.headers
    assert status == expected, (method, path, status, raw[:300])
    print("PASS", method, path, status)
    return (json.loads(raw) if "json" in response_headers.get("Content-Type", "") and raw else raw)


def check_offline_delivery(invoice_id, actor):
    """Check both server-side rejection and manual evidence for the same preview."""
    url = f"/workflows/invoice/{invoice_id}"
    draft = call(url + "/mail-draft", actor)
    assert draft["expected_step_id"] == "SENT2CUSTOMER" and draft["recipient"]
    command = {k: v for k, v in draft.items() if k.startswith("expected_")}
    preview = call(url + "/prepare-delivery", actor, method="POST", data=command)
    for result in (draft, preview):
        assert not result["email_transport_available"] and not result["email_available"]
        assert result["email_unavailable_reason"]
    command = {k: v for k, v in preview.items() if k.startswith("expected_")}
    for extra in [{}, {"mail": {"subject": preview["subject"], "body": preview["body"]}}]:
        blocked = call(url + "/execute", actor, method="POST", data={**command, **extra}, expected=409)
        assert blocked["detail"] == preview["email_unavailable_reason"]
    hashes = {}
    for kind, field in [("file", "pdf_sha256"), ("xml", "xml_sha256")]:
        document = call(f"/invoices/{invoice_id}/{kind}?expected_version={command['expected_invoice_version']}", actor)
        hashes[field] = hashlib.sha256(document).hexdigest()
    call(url + "/execute", actor, method="POST", data={**command, "manual_delivery": {
        "method": "post", "note": "Simulierte Übergabe im lokalen Test.", "confirmed": True}})
    invoice = call(f"/invoices/{invoice_id}", actor)
    evidence = invoice["dispatch_data"]["deliveries"]["SENT2CUSTOMER"]
    assert evidence["method"] == "post" and all(evidence[k] == v for k, v in hashes.items())
    print("PASS email blocked without an active mailbox, manual delivery matches both documents")


def main():
    subprocess.run([str(ROOT / "scripts/local.sh"), "exec", "-T", "backend", "python", "-c",
        "from models import registry; from core.config import settings; "
        "from database import SessionLocal; from core.mailbox_state import transport; "
        "assert settings.LOCAL_DEMO_MODE and settings.KEYCLOAK_REALM == 'DRK-local'; "
        "assert settings.SMTP_HOST == 'mailpit' and settings.MAIL_ENABLED; "
        "db=SessionLocal(); assert transport(db) is None; db.close()"], check=True)
    access = json.loads((ROOT / ".local/access.json").read_text())
    tokens = {}
    for user in ["member", "treasurer", "outsider"]:
        form = urlencode({"grant_type": "password", "client_id": "backend", "username": user,
                          "password": access["users"][user]["password"], "scope": "openid profile email"}).encode()
        with urlopen(Request("http://localhost:8080/realms/DRK-local/protocol/openid-connect/token",
                data=form, headers={"Content-Type": "application/x-www-form-urlencoded"}), timeout=30) as response:
            tokens[user] = json.load(response)["access_token"]
    member, treasurer = tokens["member"], tokens["treasurer"]
    issuer = call("/issuer", member)
    assert issuer["profile"]["lieferant_name"] == "Beispielverein e.V.", "Requires the synthetic demo issuer"
    budget = next(x for x in call("/budgets/", member)["items"]
                  if x["name"] == "Testbudget Test-Bereitschaft 2026")
    before = Decimal(str(budget["outgoing_amount"]))
    data = invoice_data(betreff="DEMO – keine echte Forderung")
    number = call('/outgoing/number', member, method='POST', data={'budget_id': budget['id'], 'invoice_date': data['rechnungsdatum'], 'key': str(uuid4())})['number']
    data['rechnungsnummer'] = number
    data.update(issuer["profile"])
    payload = {"document": data, "format": "zugferd", "budget_id": budget["id"],
               "issuer_revision": issuer["revision"], "notes": "Automatisierter lokaler Test ohne aktives Rechnungspostfach."}
    created = call("/outgoing-e-invoices/invoice", member, method="POST", data=payload, expected=201)
    invoice_id = created["id"]
    assert created["validation_report"]["pdfa_valid"] and created["validation_report"]["xml_valid"]
    pdf = call(f"/invoices/{invoice_id}/file", member)
    assert hashlib.sha256(pdf).hexdigest() == created["validation_report"]["input_sha256"]
    call(f"/outgoing-e-invoices/invoice/{invoice_id}", tokens["outsider"], expected=403)
    call(f"/invoices/{invoice_id}", member, method="PUT", data={"amount": "0.01"},
         version=created["version"], expected=409)

    # Regenerate as a 500 EUR XRechnung with an independently validated XML.
    payload["format"] = "xrechnung"
    data["posten"][0].update(menge="5", einzelpreis_netto="100", steuerkategorie="Z", umsatzsteuersatz="0")
    updated = call(f"/outgoing-e-invoices/invoice/{invoice_id}", member, method="PUT",
                   data=payload, version=created["version"])
    assert Decimal(str(updated["amount"])) == Decimal("500.00")
    xml = call(f"/invoices/{invoice_id}/xml", member)
    assert hashlib.sha256(xml).hexdigest() == updated["validation_report"]["input_sha256"]
    call(f"/outgoing-e-invoices/invoice/{invoice_id}", member, method="PUT",
         data=payload, version=created["version"], expected=409)
    workflow = f"/workflows/invoice/{invoice_id}"
    step = next(s for s in call(workflow, member) if not s["completed"])
    if step["step_id"] == "PENDIG":  # Legacy demo process.
        call(workflow + "/execute", member, method="POST", data={
            "expected_step_id": step["step_id"], "expected_step_position": step["step_position"],
            "expected_invoice_version": step["invoice_version"]})
    actor = member if call(workflow + "/actionrequired/", member)["action"] else treasurer
    check_offline_delivery(invoice_id, actor)
    latest = call(f"/invoices/{invoice_id}", treasurer)
    call(f"/workflows/invoice/{invoice_id}/cancel", member, method="POST", data={
        "expected_invoice_version": latest["version"], "confirmed": True,
        "comment": "Synthetischen Testvorgang nach dem Versandtest abschließen.",
    })
    after = call(f"/budgets/{budget['id']}", member)
    assert Decimal(str(after["outgoing_amount"])) == before
    final = call(f"/invoices/{invoice_id}", member)
    assert final["is_archived"] and final["status"] == "rejected"
    history = call(f"/invoices/{invoice_id}/history", member)
    actions = {entry["action"] for entry in history["items"]}
    assert {"invoice.regenerated", "invoice.dispatch_prepared",
            "workflow.SENT2CUSTOMER.MANUAL", "workflow.cancelled"} <= actions
    assert "workflow.SENT2CUSTOMER" not in actions
    print(f"PASS archived synthetic invoice {invoice_id}; budget restored; files and history retained")


if __name__ == "__main__":
    main()
