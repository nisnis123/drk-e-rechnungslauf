"""Deterministic bank-data checks; never repair digits or consult a third party.

Checksum: ISO 7064 MOD 97-10, as documented by Swift's IBAN Plus FAQ.
This checks the international envelope/checksum, not account ownership or
national bank/branch registries. Only layout whitespace is ignored.
"""
import re

LAYOUT = r"[\s\u200b\u00ad]"


def normalize_iban(value):
    compact = re.sub(LAYOUT, '', value or '')
    return compact.upper() if compact.isascii() else compact


def optional_iban(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 500:
        raise ValueError('Bitte eine IBAN mit höchstens 34 Zeichen ohne Leerzeichen eingeben.')
    normalized = normalize_iban(value)
    if not normalized:
        return None
    error = iban_error(value)
    if error:
        raise ValueError(error['message'])
    return normalized


def iban_error(value):
    iban = normalize_iban(value)
    if not re.fullmatch(r'[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}', iban):
        return {'code': 'IBAN_FORMAT', 'message': 'Die IBAN hat ein ungültiges Format. Bitte Länderkennung, Prüfziffern und Kontonummer am Original prüfen.'}
    if iban.startswith('DE') and (len(iban) != 22 or not iban[4:].isdigit()):
        return {'code': 'IBAN_FORMAT', 'message': 'Eine deutsche IBAN besteht aus DE und genau 20 Ziffern.'}
    numeric = ''.join(str(ord(c) - 55) if 'A' <= c <= 'Z' else c for c in iban[4:] + iban[:4])
    if not 2 <= int(iban[2:4]) <= 98 or int(numeric) % 97 != 1:
        return {'code': 'IBAN_CHECKSUM', 'message': 'Die Prüfsumme der IBAN ist falsch. Bitte die IBAN am Original prüfen und korrigieren; keine Zahlung mit diesem Wert veranlassen.'}
    return None


def iban_in_document(value, text):
    iban = normalize_iban(value)
    # Presence is independent of validity: a short, visible model fragment
    # should report a format error, not falsely claim that its text is absent.
    if not re.fullmatch(r'[A-Z0-9]{4,34}', iban):
        return False
    # Match only a contiguous sequence of the actual characters, allowing
    # spaces, OCR line breaks and layout characters between them. Do not
    # concatenate arbitrary words, punctuation or substitute O/0 and I/1.
    pattern = r'(?<![\w])' + (LAYOUT + '{0,16}').join('(?ai:' + c + ')' for c in iban) + r'(?![\w])'
    return re.search(pattern, text or '') is not None


def check_extracted_iban(value, text):
    if not value or not normalize_iban(value):
        return {'status': 'missing', 'candidate': None, 'checksum_valid': None,
                'document_match': None, 'issues': []}
    error = iban_error(value)
    found = iban_in_document(value, text)
    issues = [error] if error else []
    if not found:
        issues.append({'code': 'IBAN_NOT_IN_DOCUMENT' if text and text.strip() else 'IBAN_TEXT_MISSING',
            'message': 'Die ermittelte IBAN ist im lesbaren Dokumenttext nicht nachweisbar. Sie wird nicht übernommen. Bitte Original und OCR-Text prüfen.'})
    return {'status': 'invalid' if issues else 'valid', 'candidate': value,
            'checksum_valid': not bool(error), 'document_match': found, 'issues': issues}
