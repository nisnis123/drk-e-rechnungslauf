"""PDF import and template drawing inside the bounded, isolated document worker."""
import base64
from html import escape
import io
from pathlib import Path
import subprocess
from core.document_jobs import DocumentError
from core.letterhead_schema import LetterheadPayload, TOKEN
from core.letterhead_fonts import font_name


def import_letterhead(data):
    import pikepdf
    from PIL import Image
    if not data.startswith(b'%PDF-'):
        raise DocumentError('DOCUMENT_INVALID')
    Path('letterhead.pdf').write_bytes(data)
    try:
        with pikepdf.Pdf.open('letterhead.pdf') as pdf:
            if pdf.is_encrypted:
                raise DocumentError('DOCUMENT_ENCRYPTED')
            if not 1 <= len(pdf.pages) <= 2:
                raise DocumentError('LETTERHEAD_PAGES')
            if len(pdf.objects)>20000 or pdf.attachments or '/AcroForm' in pdf.Root:
                raise DocumentError('DOCUMENT_INVALID')
            forbidden={'/JS','/JavaScript','/OpenAction','/AA','/Launch','/RichMedia','/EmbeddedFiles','/XFA','/EF'}
            for obj in pdf.objects:
                if isinstance(obj,(pikepdf.Dictionary,pikepdf.Stream)):
                    if forbidden.intersection(str(k) for k in obj.keys()):
                        raise DocumentError('DOCUMENT_INVALID')
            for page in pdf.pages:
                mb=list(map(float,page.mediabox))
                cb=list(map(float,page.cropbox))
                if any(abs(a-b)>1 for a,b in zip(mb,[0,0,595.276,841.89])) or cb!=mb or int(page.obj.get('/Rotate',0))%360 or float(page.obj.get('/UserUnit',1))!=1:
                    raise DocumentError('LETTERHEAD_FORMAT')
            pages=len(pdf.pages)
            # Rebuild xref safely; the input may have been exported by Quartz.
            pdf.save('normalized.pdf')
    except pikepdf.PasswordError:
        raise DocumentError('DOCUMENT_ENCRYPTED') from None
    except (pikepdf.PdfError,ValueError,OverflowError):
        raise DocumentError('DOCUMENT_INVALID') from None
    subprocess.run(['pdftoppm','-png','-r','200','-hide-annotations','normalized.pdf','page'],check=True,
                   stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    images=[]
    for path in sorted(Path('.').glob('page-*.png')):
        with Image.open(path) as image:
            output=io.BytesIO()
            image.convert('RGB').save(output,format='PNG',optimize=True)
            content=output.getvalue()
            if len(content)>2*1024*1024: raise DocumentError('DOCUMENT_SIZE')
            images.append(base64.b64encode(content).decode())
    if len(images)!=pages: raise DocumentError('DOCUMENT_INVALID')
    return {'pages':images,'page_count':pages}


def placeholder_values(doc, page, pages):
    join=lambda items: '\n'.join(str(v) for v in items if v)
    def sender(field):
        return getattr(doc, doc.sender_party + '_' + field, None)

    def recipient(field):
        return getattr(doc, doc.recipient_party + '_' + field, None)

    sender_ids = ([doc.kunde_ust_idnr, None] if doc.dokumenttyp == '389'
                  else [doc.ust_idnr, doc.steuernummer])
    return {
        'empfaenger':join([recipient('name'),recipient('adresszusatz'),recipient('adresse'),f"{recipient('plz')} {recipient('ort')}",recipient('land')]),
        'absenderzeile':f"{sender('name')} · {sender('adresse')} · {sender('plz')} {sender('ort')}",
        'organisation':sender('name'),
        'anschrift':join([sender('adresszusatz'),sender('adresse'),f"{sender('plz')} {sender('ort')}",sender('land')]),
        'kontakt':join([sender('kontakt_name'),sender('telefon'),sender('email')]),
        'bankverbindung':join([doc.kontoname,doc.bankname,'IBAN: '+doc.iban if doc.iban else None,'BIC: '+doc.bic if doc.bic else None])
            if doc.dokumenttyp == '380' else '',
        'steuerdaten':join([f'{label}: {value}' for label, value in zip(['USt-ID', 'Steuernummer'], sender_ids) if value]),
        'rechnungsnummer':doc.rechnungsnummer,'rechnungsdatum':doc.rechnungsdatum.strftime('%d.%m.%Y'),
        'faelligkeitsdatum':doc.faelligkeitsdatum.strftime('%d.%m.%Y') if doc.faelligkeitsdatum else '',
        'seite':str(page),'seiten':str(pages),
    }


def page_background(encoded, layout):
    from PIL import Image, ImageDraw
    from reportlab.lib.utils import ImageReader
    if not encoded: return None
    try:
        image=Image.open(io.BytesIO(base64.b64decode(encoded,validate=True)))
        if image.format!='PNG' or image.width>1700 or image.height>2400:
            raise ValueError()
        image=image.convert('RGB')
    except Exception:
        raise DocumentError('DOCUMENT_INVALID') from None
    draw=ImageDraw.Draw(image)
    # Erase pixels BEFORE embedding: covered invitation text cannot be recovered
    # by extracting the background image from the resulting invoice PDF.
    for area in layout.clear:
        draw.rectangle((area.x/210*image.width,area.y/297*image.height,
                        (area.x+area.width)/210*image.width,(area.y+area.height)/297*image.height),fill='white')
    return ImageReader(image)


def field_segments(field, values):
    """Resolve split tokens using their first character's style, as literal data."""
    from core.letterhead_schema import TextRun
    runs = field.runs or [TextRun(text=field.text)]
    spans = []
    offset = 0
    for run in runs:
        spans.append((offset, offset + len(run.text), run))
        offset += len(run.text)

    def literal(start, end):
        return [(field.text[max(start, a):min(end, b)], run)
                for a, b, run in spans if a < end and b > start]

    parts = []
    start = 0
    for match in TOKEN.finditer(field.text):
        parts.extend(literal(start, match.start()))
        run = next(run for a, b, run in spans if a <= match.start() < b)
        parts.append((values[match.group(1)], run))
        start = match.end()
    parts.extend(literal(start, len(field.text)))
    return parts


def formatted_field(field, values):
    """Emit fixed tags and validated font values; never render input markup."""
    parts = []
    for text, run in field_segments(field, values):
        safe = escape(text).replace('\n', '<br/>')
        for tag, enabled in [('b', run.bold), ('i', run.italic), ('u', run.underline)]:
            if enabled:
                safe = f'<{tag}>{safe}</{tag}>'
        attrs = []
        if run.font_family is not None:
            attrs.append(f'name="{font_name(run.font_family)}"')
        if run.font_size is not None:
            attrs.append(f'size="{run.font_size:g}"')
        if attrs:
            safe = '<font ' + ' '.join(attrs) + '>' + safe + '</font>'
        parts.append(safe)
    return ''.join(parts)


def draw_page(canvas, doc, layout, image, page, pages):
    from reportlab.lib.units import mm
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    from reportlab.pdfbase import pdfmetrics
    from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
    if image: canvas.drawImage(image,0,0,width=210*mm,height=297*mm)
    values=placeholder_values(doc,page,pages)
    for field in layout.fields:
        for text, run in field_segments(field, values):
            glyphs=pdfmetrics.getFont(font_name(run.font_family or field.font_family, run.bold, run.italic)).face.charToGlyph
            if any(ord(c) not in glyphs for c in text if not c.isspace()):
                raise DocumentError('DOCUMENT_FONT_UNSUPPORTED')
        # Reserve enough line height for every selected size. Larger text must
        # fail the frame check instead of overlapping or silently disappearing.
        largest=max([field.font_size]+[run.font_size or field.font_size for run in field.runs or []])
        p=Paragraph(formatted_field(field, values),ParagraphStyle('Field',fontName=font_name(field.font_family),fontSize=field.font_size,
            leading=largest*field.line_spacing,textColor='#000000',splitLongWords=True,
            alignment={'left':TA_LEFT,'center':TA_CENTER,'right':TA_RIGHT}[field.align]))
        _,height=p.wrap(field.width*mm,field.height*mm)
        if height>field.height*mm+.1: raise DocumentError('LETTERHEAD_OVERFLOW')
        p.drawOn(canvas,field.x*mm,(297-field.y)*mm-height)
