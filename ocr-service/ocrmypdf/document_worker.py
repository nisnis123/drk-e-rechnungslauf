"""One untrusted document per process, within the private worker container."""
import json
import os
from pathlib import Path
import resource
import subprocess
import sys


def limits(validation=False):
    # The JVM reserves more virtual address space than its bounded heap uses.
    # The container's resident memory limit remains 1 GiB for every operation.
    address_space = (1536 if validation else 768) * 1024 * 1024
    for key, value in [(resource.RLIMIT_AS, address_space),
                       (resource.RLIMIT_CPU, 110),
                       (resource.RLIMIT_FSIZE, 128 * 1024 * 1024),
                       (resource.RLIMIT_NOFILE, 128), (resource.RLIMIT_CORE, 0)]:
        resource.setrlimit(key, (value, value))


def pdf_hints(data):
    """Best-effort native text, bounded and isolated. Never run OCR or a model here."""
    from core.pdf_hints import labeled_fields
    try:
        Path('input.pdf').write_bytes(data)
        subprocess.run(['pdftotext', '-f', '1', '-l', '2', '-layout', '-enc', 'UTF-8',
                        'input.pdf', 'hints.txt'], check=True, timeout=4,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with Path('hints.txt').open('rb') as text:
            return labeled_fields(text.read(65536).decode('utf-8', errors='replace'))
    except (OSError, subprocess.SubprocessError):
        return {}


def ocr(data, force):
    import pikepdf
    from core.einvoice_extract import check_pdf
    from core.document_jobs import DocumentError
    source, text_file, output = Path("input.pdf"), Path("text.txt"), Path("output.pdf")
    source.write_bytes(data)
    try:
        with pikepdf.Pdf.open(source, attempt_recovery=False) as pdf:
            check_pdf(pdf)
    except pikepdf.PasswordError:
        raise DocumentError("DOCUMENT_ENCRYPTED") from None
    except pikepdf.PdfError:
        raise DocumentError("DOCUMENT_INVALID") from None

    def command(args):
        # Same process group as this job. The supervisor kills the entire group
        # at its wall-clock deadline, including these grandchildren.
        environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
        subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=environment)

    def read_text():
        if text_file.stat().st_size > 1024 * 1024:
            raise DocumentError("DOCUMENT_TEXT_LIMIT")
        return text_file.read_text(encoding="utf-8", errors="replace").strip()

    extracted, performed = "", False
    if not force:
        command(["pdftotext", "-enc", "UTF-8", "-layout", str(source), str(text_file)])
        extracted = read_text()
    if not extracted:
        command(["ocrmypdf", "--language", "deu", "--force-ocr", "--output-type", "pdf",
                 "--optimize", "0", "--jobs", "1", "--tesseract-timeout", "30",
                 "--max-image-mpixels", "40", "--sidecar", str(text_file), str(source), str(output)])
        extracted, performed = read_text(), True
    return {"success": True, "text": extracted, "text_length": len(extracted), "ocr_performed": performed}


def main():
    mode = sys.argv[1]
    limits(validation=mode in {"validate", "generate"})
    from core.document_jobs import DocumentError, MAX_INPUT, MAX_RESULT
    from core.einvoice_extract import extract_pdf, extract_xml
    try:
        data = sys.stdin.buffer.read(MAX_INPUT + 1)
        if not data or len(data) > MAX_INPUT:
            raise DocumentError("DOCUMENT_SIZE")
        if mode == "llm":
            from ocrmypdf.llm import analyze_in_worker
            result = analyze_in_worker(json.loads(data))
        elif mode == 'letterhead_import':
            from core.letterhead_worker import import_letterhead
            result = import_letterhead(data)
        elif mode == 'letterhead_preview':
            from core.invoice_pdf import invoice_pdf
            from core.invoice_document import InvoiceDocument
            import base64
            payload = json.loads(data)
            pdf = invoice_pdf(InvoiceDocument.model_validate(payload['document']), payload['letterhead'])
            if len(pdf) > 2*1024*1024: raise DocumentError('DOCUMENT_SIZE')
            result = {'pdf_base64':base64.b64encode(pdf).decode()}
        elif mode == "generate":
            from core.invoice_generation import generate_document
            result = generate_document(data)
        elif mode == "validate":
            from core.document_validation import validate_document
            result = validate_document(data)
        elif mode == "xml":
            result = extract_xml(data)
        elif mode == "pdf":
            result = extract_pdf(data)
            if not result.get('metadaten'):
                result['pdf_hints'] = pdf_hints(data)
        elif mode in {"ocr", "force_ocr"} and data.startswith(b"%PDF-"):
            result = ocr(data, mode == "force_ocr")
        else:
            raise DocumentError("DOCUMENT_INVALID")
        payload = json.dumps({"ok": True, "result": result}, ensure_ascii=True, allow_nan=False).encode()
        if len(payload) > MAX_RESULT:
            raise DocumentError("DOCUMENT_TEXT_LIMIT")
    except DocumentError as exc:
        payload = json.dumps({"ok": False, "code": exc.code}).encode()
    except MemoryError:
        payload = b'{"ok":false,"code":"DOCUMENT_RESOURCE_LIMIT"}'
    except Exception:
        payload = b'{"ok":false,"code":"DOCUMENT_PROCESSING_FAILED"}'
    sys.stdout.buffer.write(payload)


if __name__ == "__main__":
    main()
