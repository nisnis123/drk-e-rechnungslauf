"""Fixed local fonts shared by PDF body and template text; no user font paths."""
from pathlib import Path

FONT_ROOT = Path('/usr/share/fonts/truetype/dejavu')
ARIAL_ROOT = Path('/usr/share/fonts/truetype/msttcorefonts')
FONT_FAMILIES = {'sans': 'Invoice', 'serif': 'InvoiceSerif', 'mono': 'InvoiceMono', 'arial': 'InvoiceArial'}


def font_name(family, bold=False, italic=False):
    return FONT_FAMILIES[family] + ('BoldItalic' if bold and italic else 'Bold' if bold else 'Italic' if italic else '')


def register_fonts():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    for family, stem, italic_suffix in [
        ('sans', 'DejaVuSans', 'Oblique'), ('serif', 'DejaVuSerif', 'Italic'),
        ('mono', 'DejaVuSansMono', 'Oblique'),
    ]:
        for bold, italic in [(False, False), (True, False), (False, True), (True, True)]:
            suffix = ('Bold' if bold else '') + (italic_suffix if italic else '')
            path = FONT_ROOT / (stem + ('-' + suffix if suffix else '') + '.ttf')
            pdfmetrics.registerFont(TTFont(font_name(family, bold, italic), str(path)))
    for bold, italic, filename in [
        (False, False, 'Arial.TTF'), (True, False, 'Arialbd.TTF'),
        (False, True, 'Ariali.TTF'), (True, True, 'Arialbi.TTF'),
    ]:
        pdfmetrics.registerFont(TTFont(font_name('arial', bold, italic), str(ARIAL_ROOT / filename)))
    for family in FONT_FAMILIES:
        pdfmetrics.registerFontFamily(FONT_FAMILIES[family], normal=font_name(family),
            bold=font_name(family, True), italic=font_name(family, False, True),
            boldItalic=font_name(family, True, True))
