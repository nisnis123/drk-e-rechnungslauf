"""Read XRechnung BT-20 or record a manually reviewed PDF term separately."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class ManualDiscount(BaseModel):
    model_config = ConfigDict(extra='forbid')
    percent: Decimal = Field(gt=0, lt=100, decimal_places=2)
    days: int | None = Field(default=None, strict=True, ge=0, le=9999)
    deadline: date | None = None

    def resolve(self, invoice):
        """Bind the terms to the reviewed values, including the undiscounted payable."""
        from core.incoming_policy import field_error

        if not invoice.invoice_date:
            field_error({'invoice_date': 'Für Skonto bitte das Rechnungsdatum angeben.'})
        issued = invoice.invoice_date.date()
        if (self.days is None) == (self.deadline is None):
            field_error({'manual_discount': 'Bitte die Skontofrist in Tagen oder als Datum angeben.'})
        days = self.days if self.days is not None else (self.deadline - issued).days
        if not 0 <= days <= min(9999, (date.max - issued).days):
            field_error({'manual_discount': 'Bitte die Skontofrist ab Rechnungsdatum prüfen.'})
        original = invoice.payment_amount if invoice.payment_amount is not None else invoice.amount
        deduction = discount_amount(original, self.percent)
        if not 0 < deduction < original or deduction > invoice.amount:
            field_error({'manual_discount': 'Bitte Skontosatz und Zahlbetrag vor Skonto prüfen.'})
        return dict(percent=f'{self.percent:.2f}', days=days, deadline=(issued + timedelta(days=days)).isoformat(),
                    mode='days' if self.days is not None else 'date', issued=issued.isoformat(),
                    original=f'{original:.2f}', gross=f'{invoice.amount:.2f}', currency=invoice.currency)


# Match the existing XML and workflow limit. Single terms retain their original wire format.
ManualTerms = ManualDiscount | Annotated[list[ManualDiscount], Field(min_length=1, max_length=400)]


def resolve_manual_terms(terms: ManualTerms, invoice):
    from core.incoming_policy import field_error

    tiers = terms if isinstance(terms, list) else [terms]
    resolved = sorted((tier.resolve(invoice) for tier in tiers), key=lambda tier: tier['deadline'])
    if len({tier['deadline'] for tier in resolved}) != len(resolved):
        field_error({'manual_discount': 'Bitte für jede Skontostufe eine eigene Frist angeben.'})
    return resolved


def discount_amount(basis, percent):
    return (basis * percent / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


_DISCOUNT = re.compile(
    r"#SKONTO#TAGE=([0-9]{1,4})#PROZENT=([0-9]{1,3}\.[0-9]{2})#"
    r"(?:BASISBETRAG=([0-9]{1,16}(?:\.[0-9]{1,2}0*)?)#)?"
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
    payable = Decimal(amount).quantize(Decimal('0.01')) if re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,2}0*)?", amount) else None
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
