"""German labels for the EN 16931 invoice line unit codes."""

import json
from functools import cache
from pathlib import Path


UNIT_CATALOG_PATH = Path(__file__).with_name("invoice_units_de.json")


@cache
def invoice_units():
    with UNIT_CATALOG_PATH.open(encoding="utf-8") as catalog:
        return {unit["code"]: unit for unit in json.load(catalog)}


def pdf_unit(code, quantity):
    unit = invoice_units().get(code)
    if unit is None:
        return code
    if quantity != 1 and "pdf_plural" in unit:
        return unit["pdf_plural"]
    return unit["pdf"]
