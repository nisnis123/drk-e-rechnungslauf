"""Small allowlist for signed-in deep links; never accepts an external redirect."""
import re

from core.invoice_ids import UUID_PATTERN

RECORD_ID = rf"(?:{UUID_PATTERN}|[1-9][0-9]{{0,9}})"


def return_path(value):
    if not isinstance(value, str) or not re.fullmatch(
        rf'/(?:startseite|posteingang(?:\?document={UUID_PATTERN})?|rechnungen/(?:RechnungseingangEinzelansicht|RechnungsausgangEinzelansicht|RechnungsDetails)\?id={RECORD_ID}|rechnungen/zuordnungsregeln|rechnungen/stornos\?case={RECORD_ID}|budget/buchungen\?budget=[1-9][0-9]{{0,17}})', value):
        raise ValueError('Ungültiger interner Rücksprungpfad.')
    return value
