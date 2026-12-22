"""Exact matches against checked invoice fields. No OCR, mail text or MIME hints."""
import re
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, or_

from core.browser_sessions import utcnow
from core.budget_year import available
from core.mailbox_mime import address
from models.budget import Budget
from models.mailbox import InboxBuyerReference, InboxRule
from models.organizational_unit import OrganizationalUnit


FIELDS = ("order_reference", "buyer_reference", "seller_id", "sender")
PLACEHOLDERS = {"-", "NA", "N/A", "N.A."}


class ReferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget_id: int = Field(ge=1)
    request_id: UUID


class RuleFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sender: str | None = Field(None, max_length=254)
    buyer_reference: str | None = Field(None, max_length=100)
    order_reference: str | None = Field(None, max_length=100)
    seller_id: str | None = Field(None, max_length=100)


class RuleInput(RuleFields):
    budget_id: int = Field(ge=1)
    # Unselected fields may reveal conflicts on this invoice. They never become conditions.
    example: RuleFields | None = None
    label: str | None = Field(None, max_length=100)
    reservation_id: UUID | None = None
    active: StrictBool = True
    version: int | None = Field(default=None, ge=1)

    def conditions(self):
        fields = {key: (getattr(self, key) or "").strip() or None for key in FIELDS}
        if not (fields["buyer_reference"] or fields["order_reference"]):
            raise HTTPException(422, "Bitte Bestellnummer (BT-13) oder Käuferreferenz (BT-10) angeben.")
        if any(ord(c) < 32 or ord(c) == 127 for s in [self.label, *fields.values()] for c in s or ""):
            raise HTTPException(422, "Bitte einzeilige Werte ohne Steuerzeichen verwenden.")
        if fields["sender"]:
            normalized = address(fields["sender"])
            if not normalized or normalized.casefold() != fields["sender"].casefold():
                raise HTTPException(422, "Bitte eine einzelne gültige Absenderadresse eingeben oder das Feld leeren.")
            fields["sender"] = normalized.casefold()
        return fields


class RulePreview(RuleInput):
    rule_id: str | None = Field(None, min_length=1, max_length=36)


def rule_values(rule):
    return {key: getattr(rule, key) for key in FIELDS}


def invoice_values(sender, metadata):
    if not metadata:
        return {}
    return {"sender": sender,
            "buyer_reference": metadata.get("kundennummer"),
            "order_reference": metadata.get("bestellnummer"),
            "seller_id": metadata.get("lieferant_id")}


def matches(conditions, values):
    return bool(conditions.get("buyer_reference") or conditions.get("order_reference")) and all(
        expected is None or expected == values.get(key) for key, expected in conditions.items())


def matching_rules(db, sender=None, buyer_reference=None, order_reference=None, seller_id=None, *, org_ids=None):
    # Keep case and punctuation significant even with a case-insensitive DB collation.
    values = {"sender": sender.casefold() if sender else None, "buyer_reference": buyer_reference,
              "order_reference": order_reference, "seller_id": seller_id}
    # Legacy sender + BT-10 pairs retain their exact comparison, even for "NA".
    candidates = [getattr(InboxRule, key) == values[key] for key in ("buyer_reference", "order_reference")
                  if values.get(key)]
    if not candidates:
        return []
    rows = db.query(InboxRule).join(Budget, Budget.id == InboxRule.budget_id).join(OrganizationalUnit).filter(
        InboxRule.active.is_(True), available(), OrganizationalUnit.is_archived.is_(False),
        or_(*candidates)).order_by(InboxRule.id)
    if org_ids is not None:
        rows = rows.filter(Budget.org_unit_id.in_(org_ids))
    return [row for row in rows if matches(rule_values(row), values)]


def apply_document_rules(db, document, values):
    """Apply the same verified references at import and after a technical retry."""
    rules = matching_rules(db, **values)
    budgets = {rule.budget_id for rule in rules}
    data = document.extracted or {}
    conflict = len(budgets) > 1 or bool(budgets and document.budget_id and document.budget_id not in budgets)
    document.extracted = {**data, 'buyer_reference': values.get('buyer_reference'),
                          'rule_conflict': conflict}
    # A person may already have routed (or explicitly unassigned) this document.
    if rules and not conflict and not document.budget_id and not data.get('last_assignment'):
        document.budget_id, document.assignment_rule_id, document.status = rules[0].budget_id, rules[0].id, 'assigned'
    return bool(rules)


def reserve_reference(db, request):
    """Caller holds the configuration lock shared with rule saves, also on retries."""
    key = str(request.request_id)
    previous = db.get(InboxBuyerReference, key)
    if previous:
        if previous.budget_id != request.budget_id or previous.rule_id:
            raise HTTPException(409, "Diese Reservierung gehört bereits zu einem anderen Vorgang.")
        return previous, False
    serial = db.query(func.max(InboxBuyerReference.serial)).scalar() or 0
    # A legacy, manually entered BT-10 might already use the generated format.
    existing = {value.upper() for value, in db.query(InboxRule.buyer_reference)
                .filter(InboxRule.buyer_reference.isnot(None))}
    while True:
        serial += 1
        reference = f"KR-B{request.budget_id}-{serial:04}"
        if reference not in existing:
            break
    allocation = InboxBuyerReference(request_id=key, budget_id=request.budget_id, serial=serial,
                                     reference=reference, created_at=utcnow())
    db.add(allocation)
    db.flush()
    return allocation, True


def validate_reference(db, value, fields, rule=None):
    buyer = fields["buyer_reference"]
    for key in ("buyer_reference", "order_reference"):
        if (fields[key] or "").upper() in PLACEHOLDERS and (not rule or fields != rule_values(rule)):
            raise HTTPException(422, "Bitte eine konkrete Referenz anstelle eines Platzhalters angeben.")
    if rule:
        bound = db.query(InboxBuyerReference).filter_by(rule_id=rule.id).first()
        # The ID records the issuing budget. Only the rule's current destination moves.
        if bound and buyer != bound.reference:
            raise HTTPException(409, "Eine vergebene Käuferreferenz bleibt an die ursprüngliche Regel gebunden.")
    if value.reservation_id:
        allocation = db.get(InboxBuyerReference, str(value.reservation_id))
        if (not allocation or allocation.rule_id or allocation.budget_id != value.budget_id
                or allocation.reference != buyer):
            raise HTTPException(409, "Die reservierte Käuferreferenz passt nicht zur Regel oder ist bereits vergeben.")
        return allocation
    if re.fullmatch(r"KR-B[0-9]+-[0-9]{4,}", buyer or "", re.I) and (not rule or buyer != rule.buyer_reference):
        raise HTTPException(422, "Diese Kennung ist für automatisch erzeugte Referenzen reserviert. Bitte „ID erzeugen“ wählen.")
    return None


def sample_values(fields, example):
    original = example.model_dump() if example else {}
    return {k: fields[k] or original.get(k) for k in FIELDS}


def rule_conflict(db, value, fields, current=None):
    """Global check, always under the configuration lock when saving. Never name foreign rules."""
    if current and not value.active and fields == rule_values(current) and value.budget_id == current.budget_id:
        # Always allow disabling a legacy duplicate.
        return None
    others = db.query(InboxRule)
    if current:
        others = others.filter(InboxRule.id != current.id)
    buyer, order = fields["buyer_reference"], fields["order_reference"]
    if buyer and others.filter_by(buyer_reference=buyer).first():
        return "Diese Käuferreferenz (BT-10) ist bereits vergeben. Jede Käuferreferenz darf nur in einer Regel vorkommen."
    if order:
        for rule in others.filter_by(order_reference=order):
            # Missing criteria are wildcards. Different specified values keep rules disjoint.
            if all(not fields[k] or not v or fields[k] == v for k, v in rule_values(rule).items()):
                return "Für diese Bestellnummer (BT-13) gibt es bereits eine passende Regel. Bitte die Bedingungen eindeutig abgrenzen."
    if value.example and any(r.budget_id != value.budget_id and (not current or r.id != current.id)
                             for r in matching_rules(db, **sample_values(fields, value.example))):
        return "Für diese Rechnung greift bereits eine Regel mit einem anderen Zielbudget."
    return None


def preview_rule(db, fields, budget_id, example=None, *, rule_id=None, org_ids=None):
    """Exercise the actual matcher without reading or changing any inbox documents."""
    key = "order_reference" if fields["order_reference"] else "buyer_reference"
    data = sample_values(fields, example)
    other_sender = "neu@example.org" if data["sender"] != "neu@example.org" else "post@example.org"
    cases = [
        ("Diese Rechnung" if example else "Alle Angaben stimmen", data),
        ("Mailabsender wechselt", {**data, "sender": other_sender}),
        ("Bestellnummer weicht ab" if key == "order_reference" else "Käuferreferenz weicht ab",
         {**data, key: fields[key] + "-X"}),
    ]
    results = []
    for label, sample in cases:
        hit = matches(fields, sample)
        conflict = hit and any(row.id != rule_id and row.budget_id != budget_id
                               for row in matching_rules(db, org_ids=org_ids, **sample))
        results.append({"label": label, "result": "conflict" if conflict else "match" if hit else "miss"})
    return results
