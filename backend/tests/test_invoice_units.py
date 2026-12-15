import hashlib
import json
import unittest
from decimal import Decimal

from core.invoice_units import UNIT_CATALOG_PATH, invoice_units, pdf_unit


class InvoiceUnitsTests(unittest.TestCase):
    def test_catalog_matches_the_en16931_unit_code_set(self):
        catalog = json.loads(UNIT_CATALOG_PATH.read_text(encoding="utf-8"))
        codes = sorted(unit["code"] for unit in catalog)
        self.assertEqual(len(catalog), 2162)
        self.assertEqual(len(invoice_units()), 2162)
        # Sorted Unit.gc codes, EN 16931 code list version 18.0 (2026-11-15).
        self.assertEqual(
            hashlib.sha256("\n".join(codes).encode()).hexdigest(),
            "3847fd1bdbb74b8d0891703a5a602ebfa8408373a9554b9486093cd1267838b3",
        )
        for unit in catalog:
            with self.subTest(code=unit["code"]):
                self.assertTrue(unit["name"].strip())
                self.assertTrue(unit["pdf"].strip())
                self.assertEqual(pdf_unit(unit["code"], Decimal("1")), unit["pdf"])

    def test_pdf_uses_german_symbols_and_keeps_legacy_values(self):
        self.assertEqual(pdf_unit("KMT", Decimal("12.5")), "km")
        self.assertEqual(pdf_unit("MTK", Decimal("12.5")), "m²")
        self.assertEqual(pdf_unit("XCT", Decimal("2")), "Ktn.")
        self.assertEqual(pdf_unit("DAY", Decimal("1.000")), "Tag")
        self.assertEqual(pdf_unit("DAY", Decimal("2")), "Tage")
        self.assertEqual(pdf_unit("ZZZ", Decimal("1")), "ZZZ")
