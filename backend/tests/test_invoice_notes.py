"""Document notes survive extraction without guessing salutation/subject roles."""
import unittest
from lxml import etree
from core.document_jobs import DocumentError
from core.einvoice_extract import extract_xml
from core.invoice_document import InvoiceDocument
from core.invoice_xml import cii, ubl, NS, node
from schema.e_invoice import RechnungsMetadaten
from tests.invoice_samples import invoice_data


class InvoiceNoteExtractionTests(unittest.TestCase):
    def test_all_document_notes_and_cii_subject_codes_are_preserved(self):
        doc = InvoiceDocument(**invoice_data())
        expected = ['Sehr geehrte Damen und Herren,\n\nvielen Dank & auf gute Zusammenarbeit.',
                    'Zuordnung: Projekt <A>', 'Weitere Angaben aus dem Original']
        for syntax in ('cii', 'ubl', 'credit'):
            with self.subTest(syntax=syntax):
                if syntax == 'credit':
                    doc = InvoiceDocument(**invoice_data(dokumenttyp='381', bezugsrechnung='ORIGINAL'))
                root = etree.fromstring(cii(doc) if syntax == 'cii' else ubl(doc))
                for index, value in enumerate(expected):
                    if syntax == 'cii':
                        note = node(root.find('rsm:ExchangedDocument', NS), 'ram:IncludedNote')
                        node(note, 'ram:Content', value)
                        if index == 2:
                            node(note, 'ram:SubjectCode', 'AAI')
                    else:
                        node(root, 'cbc:Note', value)
                if syntax == 'cii':
                    line = root.find('.//ram:AssociatedDocumentLineDocument', NS)
                    node(node(line, 'ram:IncludedNote'), 'ram:Content', 'Nur zur Position')
                else:
                    node(node(root, 'cac:PaymentTerms'), 'cbc:Note', 'Nur zur Zahlung')
                metadata = extract_xml(etree.tostring(root))['metadaten']
                self.assertEqual([n['text'] for n in metadata['rechnungstexte']], expected)
                self.assertEqual(metadata['rechnungstexte'][-1]['betreff_code'], 'AAI' if syntax == 'cii' else None)
                self.assertEqual(metadata['betreff'], expected[0])  # legacy consumers
                parsed = RechnungsMetadaten.model_validate(metadata).model_dump()
                self.assertEqual(parsed['rechnungstexte'], metadata['rechnungstexte'])

    def test_note_limits_fail_explicitly_instead_of_truncating(self):
        for count, size in [(101, 1), (1, 10001), (11, 10000)]:
            for serializer in (cii, ubl):
                with self.subTest(count=count, size=size, syntax=serializer.__name__):
                    root = etree.fromstring(serializer(InvoiceDocument(**invoice_data())))
                    for _ in range(count):
                        if serializer == cii:
                            note = node(root.find('rsm:ExchangedDocument', NS), 'ram:IncludedNote')
                            node(note, 'ram:Content', 'a' * size)
                        else:
                            node(root, 'cbc:Note', 'a' * size)
                    with self.assertRaises(DocumentError) as error:
                        extract_xml(etree.tostring(root))
                    self.assertEqual(error.exception.code, 'DOCUMENT_XML_LIMIT')
