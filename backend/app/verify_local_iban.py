"""Synthetic read-only OCR/inference smoke test. No database writes or mail."""
import asyncio
from io import BytesIO
import json
from types import SimpleNamespace
from reportlab.pdfgen.canvas import Canvas
from core.document_client import process_document
from core.local_ai import extract, request
from core.ai_contract import checked_extraction, Extraction, PROMPT_VERSION

async def main():
    out = BytesIO()
    pdf = Canvas(out)
    for index, line in enumerate(['Synthetische Testrechnung TEST-IBAN-1', 'Rechnungsdatum 22.10.2026', 'Bruttobetrag 100,00 EUR', 'IBAN: DE89 3704', '0044 0532 0130 00']):
        pdf.drawString(40, 780 - 25 * index, line)
    pdf.save()
    processed = await process_document(out.getvalue(), suffix='.pdf', ocr=True)
    text = processed.get('text', '')
    raw = {field: None for field in Extraction.model_fields}
    raw.update(absender=[], empfaenger=[], posten=[], iban='DE89370400440532013000')
    check = checked_extraction(raw, text)['iban_check']
    assert check['status'] == 'valid', check
    inventory = await request('/status')
    model = next(m for m in inventory['models'] if m['model'] == 'qwen3.5:2b')
    config = SimpleNamespace(organization={'local_ai': {'extraction_enabled': True, 'model': model['model'], 'digest': model['digest']}})
    result = await extract(text, config)
    assert result['llm_status'] == 'success', result
    # A small model may abstain or return only a prefix across a line break.
    # In either case the application must withhold it; never complete digits.
    split_status = result['iban_check']['status']
    assert result['structured_data']['iban'] == ('DE89370400440532013000' if split_status == 'valid' else None), result
    single = BytesIO()
    pdf = Canvas(single)
    pdf.drawString(40, 780, 'Synthetische Rechnung TEST-IBAN-2 ueber 100,00 EUR')
    pdf.drawString(40, 750, 'IBAN: DE89 3704 0044 0532 0130 00')
    pdf.save()
    single_text = (await process_document(single.getvalue(), suffix='.pdf', ocr=True))['text']
    full = await extract(single_text, config)
    assert full['llm_status'] == 'success' and full['iban_check']['status'] == 'valid', full
    assert full['structured_data']['iban'] == 'DE89370400440532013000', full
    bad_text = single_text.replace('0130 00', '0130 01')
    bad = await extract(bad_text, config)
    assert bad['llm_status'] == 'success', bad
    assert bad['structured_data']['iban'] is None, bad
    assert bad['iban_check']['status'] == 'invalid', bad
    print(json.dumps({'scope': 'synthetic PDF text extraction and actual local model; no application configuration changed', 'prompt_version': PROMPT_VERSION, 'model': model['model'], 'model_digest': model['digest'], 'split_iban_source_match': True, 'split_model_status': split_status, 'valid_iban_passed': True, 'invalid_iban_withheld': True, 'invalid_codes': [i['code'] for i in bad['iban_check']['issues']]}, indent=2))

if __name__ == '__main__':
    asyncio.run(main())
