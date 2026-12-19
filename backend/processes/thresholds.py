"""EUR thresholds belong to the signed process, never to mutable global settings."""
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_WAIVER_LIMIT = '50.00'
DEFAULT_THRESHOLDS = {
    'leadership_information_eur_from': '500.00',
    'leadership_approval_eur_above': '1000.00',
}


class ThresholdValues(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    leadership_information_eur_from: str = Field(pattern=r'^(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,2})?$', max_length=15)
    leadership_approval_eur_above: str = Field(pattern=r'^(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,2})?$', max_length=15)

    @model_validator(mode='after')
    def positive(self):
        if min(Decimal(self.leadership_information_eur_from), Decimal(self.leadership_approval_eur_above)) <= 0:
            raise ValueError('Grenzen müssen positiv sein.')
        return self


class Thresholds(ThresholdValues):
    @model_validator(mode='after')
    def ordered(self):
        lower = Decimal(self.leadership_information_eur_from)
        upper = Decimal(self.leadership_approval_eur_above)
        if not 0 < lower < upper:
            raise ValueError('Die Informationsgrenze muss größer als 0 EUR und kleiner als die Freigabegrenze sein.')
        return self


def document_thresholds(document):
    # Versions 1/2 and historical version 3 documents retain their original limits.
    return (document.get('thresholds', DEFAULT_THRESHOLDS)
            if document.get('policy_version') in {3, 4} else DEFAULT_THRESHOLDS)


def amounts(document, *, outgoing=False):
    thresholds = (document.get('outgoing_thresholds') if outgoing else None) or document_thresholds(document)
    disabled = document.get('disabled_limits', [])
    direction = 'outgoing_' if outgoing else 'incoming_'
    return (Decimal('Infinity' if direction + 'info' in disabled else thresholds['leadership_information_eur_from']),
            Decimal('Infinity' if direction + 'approval' in disabled else thresholds['leadership_approval_eur_above']))


def invoice_amounts(db, invoice):
    from models.process import ProcessVersion
    from processes.store import require_verified
    version = require_verified(db, db.get(ProcessVersion, invoice.process_version_id))
    return amounts(version.document, outgoing=invoice.is_outgoing)
