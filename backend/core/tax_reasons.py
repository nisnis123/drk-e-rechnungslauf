"""Organization-wide catalog of suggestions. Documents store the legal text."""
from pathlib import Path
from typing import Literal

from pydantic import Field, TypeAdapter, field_validator, model_validator

from core.invoice_document import DocumentModel


class TaxReason(DocumentModel):
    category: Literal["E", "AE", "K", "G", "O"]
    basis: str = Field(min_length=1, max_length=250)
    label: str = Field(min_length=1, max_length=160)
    help: str = Field("", max_length=1000)
    enabled: bool = True

    @field_validator("basis", "label")
    @classmethod
    def single_line(cls, value):
        if "\n" in value or "\r" in value or "\t" in value:
            raise ValueError("Bitte einen einzeiligen Text eingeben.")
        return value


class CatalogRevision(DocumentModel):
    revision: int = Field(ge=1)


class CatalogUpdate(CatalogRevision):
    items: list[TaxReason] = Field(max_length=100)

    @model_validator(mode="after")
    def unique_reasons(self):
        keys = {(item.category, item.basis.casefold()) for item in self.items}
        if len(keys) != len(self.items):
            raise ValueError("Jede Rechtsgrundlage darf pro Steuerkategorie nur einmal vorkommen.")
        return self


reasons_type = TypeAdapter(list[TaxReason])
DEFAULT_TAX_REASONS = tuple(reasons_type.validate_json(Path(__file__).with_name("default_tax_reasons.json").read_bytes()))


def tax_reasons_for(config):
    saved = config.organization.get("tax_reasons")
    return DEFAULT_TAX_REASONS if saved is None else reasons_type.validate_python(saved)


def disabled_default(config, category, basis):
    return bool(basis) and any(
        not item.enabled and item.category == category and item.basis.casefold() == basis.casefold()
        for item in tax_reasons_for(config)
    )
