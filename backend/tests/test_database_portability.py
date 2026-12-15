"""Migration regressions: UTC, exact JSON numbers and original file evidence."""
import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import Column, JSON, LargeBinary, MetaData, Table

from core.db_types import UTCDateTime
from app.transfer_postgres import normalized


class DatabasePortabilityTests(unittest.TestCase):
    def test_aware_input_retains_instant_without_depending_on_server_timezone(self):
        column = UTCDateTime()
        expected = datetime(2026, 10, 21, 1, 30)
        for hours in (-7, 0, 2, 5.5):
            value = expected.replace(tzinfo=timezone.utc).astimezone(timezone(timedelta(hours=hours)))
            self.assertEqual(column.process_bind_param(value, None), expected)
            self.assertEqual(column.process_result_value(value, None), expected)
        self.assertIsNone(column.process_bind_param(None, None))

    def test_json_semantics_preserve_large_numbers_and_sql_null(self):
        table = Table("invoices", MetaData(), Column("document_data", JSON))
        def value(raw):
            return normalized({"document_data": raw}, table)
        self.assertEqual(value('{"b":1.00,"a":9999999999999999.99}'),
                         value('{"a":9999999999999999.990,"b":1}'))
        self.assertNotEqual(value('{"a":9999999999999999.99}'), value('{"a":10000000000000000.00}'))
        self.assertNotEqual(value(None), value('null'))
        self.assertNotEqual(value('null'), value('{}'))

    def test_original_document_digest_detects_single_byte_change(self):
        table = Table("invoices", MetaData(), Column("file_blob", LargeBinary))
        self.assertEqual(normalized({"file_blob": b"%PDF\x00\xff"}, table),
                         normalized({"file_blob": memoryview(b"%PDF\x00\xff")}, table))
        self.assertNotEqual(normalized({"file_blob": b"%PDF\x00\xff"}, table),
                            normalized({"file_blob": b"%PDF\x00\xfe"}, table))
