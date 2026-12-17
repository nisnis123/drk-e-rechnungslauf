"""Read structured XRechnung payment terms from BT-20."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re


def discount_amount(basis, percent):
    return (basis * percent / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


_DISCOUNT = re.compile(
    r"#SKONTO#TAGE=([0-9]{1,4})#PROZENT=([0-9]{1,3}\.[0-9]{2})#"
    r"(?:BASISBETRAG=([0-9]{1,16}(?:\.[0-9]{1,2})?)#)?"
)


def with_discounts(metadata):
    """Also usable on older stored metadata, without parsing the original again."""
    if not metadata or metadata.get("skontostaffeln"):
        return metadata
    terms = metadata.get("zahlungsbedingung_text")
    if not isinstance(terms, str) or len(terms) > 10000 or "#SKONTO#" not in terms:
        return metadata
    try:
        issued = date.fromisoformat(metadata.get("rechnungsdatum") or "")
    except (TypeError, ValueError):
        issued = None
    amount = str(metadata.get("zahlbetrag"))
    payable = Decimal(amount) if re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,2})?", amount) else None
    tiers = []
    for line in terms.split("\n"):
        match = _DISCOUNT.fullmatch(line.strip())
        if not match:
            continue
        days, rate, base = match.groups()
        days = int(days)
        percent = Decimal(rate)
        if not days or not 0 < percent <= 100:
            continue
        tier = {"tage": days, "prozent": rate, "basisbetrag": base}
        if issued and days <= (date.max - issued).days:
            tier["frist"] = (issued + timedelta(days=days)).isoformat()
        # Each line is a separate alternative. A partial basis limits the
        # discount, never the amount from which the discount is deducted.
        basis = Decimal(base) if base is not None else payable
        if (payable and 0 < basis <= payable and metadata.get("waehrung")
                and metadata.get("dokumenttyp") not in {"381", "384", "389"}):
            deduction = discount_amount(basis, percent)
            tier.update(abzug=str(deduction), zahlbetrag=str(payable - deduction))
        tiers.append(tier)
    if not tiers:
        return metadata
    result = {**metadata, "skontostaffeln": tiers}
    # The existing invoice columns can represent only one unambiguous rate.
    if len(tiers) == 1:
        result.update(skonto_prozent=tiers[0]["prozent"], skonto_tage=tiers[0]["tage"])
    return result
