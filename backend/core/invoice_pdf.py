"""Render our own invoice data, then convert and embed in the isolated worker.

Never use this converter to rewrite incoming originals. No external images,
stylesheets, arbitrary paths, markup or user-supplied PostScript are accepted.
"""

from html import escape
import io
from pathlib import Path
import subprocess

from core.document_jobs import DocumentError
from core.invoice_document import InvoiceDocument, position_groups, rounded, tax_reason_text
from core.invoice_units import pdf_unit
from core.document_validation import JAVA, ROOT
from core.letterhead_fonts import register_fonts, font_name

ICC = Path("/usr/share/color/icc/ghostscript/srgb.icc")


def _tax_notes(doc: InvoiceDocument) -> list[str]:
    if reason := doc.shared_tax_reason:
        return [reason]

    positions_by_reason: dict[str, list[str]] = {}
    for item in doc.posten:
        if reason := tax_reason_text(item.steuerkategorie, item.steuerbefreiungsgrund):
            positions_by_reason.setdefault(reason, []).append(item.positionsnummer)

    notes = []
    for reason, positions in positions_by_reason.items():
        if len(positions) == 1:
            notes.append(f"Zu Position {positions[0]}: {reason}")
        else:
            numbers = ", ".join(positions[:-1]) + " und " + positions[-1]
            notes.append(f"Zu Positionen {numbers}: {reason}")
    return notes


def invoice_pdf(doc: InvoiceDocument, letterhead=None):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.platypus import (
        BaseDocTemplate, Frame, PageTemplate,
        Table,
        TableStyle,
        Paragraph,
        Spacer,
        KeepTogether,
    )

    custom = None
    if letterhead:
        from core.letterhead_schema import LetterheadPayload, TOKEN
        from core.letterhead_worker import page_background, draw_page
        custom = LetterheadPayload.model_validate(letterhead)
    family = custom.layout.body_font_family if custom else 'sans'
    regular_font, bold_font = font_name(family), font_name(family, bold=True)
    register_fonts()
    glyphs = set(pdfmetrics.getFont(regular_font).face.charToGlyph) & set(pdfmetrics.getFont(bold_font).face.charToGlyph)

    def check_text(value):
        if isinstance(value, str) and any(
            ord(c) not in glyphs for c in value if not c.isspace()
        ):
            raise DocumentError("DOCUMENT_FONT_UNSUPPORTED")
        if isinstance(value, dict):
            for v in value.values():
                check_text(v)
        if isinstance(value, list):
            for v in value:
                check_text(v)

    check_text(doc.model_dump(mode="json"))
    red, ink, grey, light = map(
        colors.HexColor, ["#a51d2d", "#1e2936", "#536170", "#f1f3f5"]
    )
    body = ParagraphStyle(
        "Body", fontName=regular_font, fontSize=9, leading=14, textColor=ink, spaceAfter=4
    )
    small = ParagraphStyle("Small", parent=body, fontSize=8, leading=12, textColor=grey)
    title = ParagraphStyle(
        "Title",
        parent=body,
        fontName=bold_font,
        fontSize=11,
        leading=15,
        textColor=colors.black,
        spaceAfter=10,
    )
    strong = ParagraphStyle("Strong", parent=body, fontName=bold_font)
    right = ParagraphStyle("Right", parent=small, alignment=TA_RIGHT)

    def para(text, style=body):
        return Paragraph(escape(str(text or "")).replace("\n", "<br/>"), style)

    def money(value):
        return f"{rounded(value):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")

    def precise(value):
        return (
            format(value, "f").rstrip("0").rstrip(".").replace(".", ",")
            if "." in format(value, "f")
            else format(value, "f")
        )

    def dt(value):
        return value.strftime("%d.%m.%Y") if value else ""

    width = min(custom.layout.first.body.width, custom.layout.following.body.width) if custom else 178
    output = io.BytesIO()
    document_title = f'{doc.document_label} {doc.rechnungsnummer}'
    pdf = BaseDocTemplate(
        output,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=17 * mm,
        bottomMargin=20 * mm,
        title=document_title,
        author=getattr(doc, doc.sender_party + '_name'),
    )
    if custom:
        backgrounds = {key: page_background(getattr(custom, key + '_image'), getattr(custom.layout, key)) for key in ('first', 'following')}
        for key in ('first', 'following'):
            area = getattr(custom.layout, key).body
            def background(canvas, document, image=backgrounds[key]):
                if image:
                    canvas.drawImage(image, 0, 0, width=210*mm, height=297*mm)
            frame = Frame(area.x*mm, (297-area.y-area.height)*mm, width*mm, area.height*mm,
                          leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id=key)
            pdf.addPageTemplates(PageTemplate(id=key, frames=[frame], onPage=background, autoNextPageTemplate='following'))
    elements = []
    self_billed = doc.dokumenttyp == '389'
    compact = self_billed and custom is not None

    def sender(field):
        return getattr(doc, doc.sender_party + '_' + field, None)

    def recipient(field):
        return getattr(doc, doc.recipient_party + '_' + field, None)

    heading = Table(
        [
            [
                para(
                    sender('name'),
                    ParagraphStyle("Issuer", parent=strong, fontSize=14, leading=20),
                ),
                para(
                    "\n".join(
                        filter(
                            None,
                            [
                                "Leistungsempfänger und Aussteller" if self_billed else None,
                                sender('adresszusatz'),
                                sender('adresse'),
                                f"{sender('plz')} {sender('ort')} · {sender('land')}",
                                sender('email'),
                                sender('telefon'),
                            ],
                        )
                    ),
                    right,
                ),
            ]
        ],
        colWidths=[103 * mm, 75 * mm],
    )
    heading.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("LINEBELOW", (0, 0), (-1, -1), 1, red),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
            ]
        )
    )
    tokens = {key for field in custom.layout.first.fields for key in TOKEN.findall(field.text)} if custom else set()
    if not custom:
        elements += [heading, Spacer(1, 12 * mm)]
    elif not {'organisation', 'anschrift'} <= tokens:
        sender_address = "\n".join(filter(None, [sender('adresszusatz'), sender('adresse'),
            f"{sender('plz')} {sender('ort')}", sender('land')]))
        elements += [para(sender('name'), strong), para(sender_address), Spacer(1, 5*mm)]
    if 'empfaenger' not in tokens:
        recipient_address = "\n".join(filter(None, [recipient('adresszusatz'), recipient('adresse'),
            f"{recipient('plz')} {recipient('ort')}", recipient('land')]))
        recipient_label = "LEISTUNGSERBRINGER UND ZAHLUNGSEMPFÄNGER" if self_billed else "RECHNUNGSEMPFÄNGER"
        elements += [para(recipient_label, small), para(recipient('name'), strong),
                     para(recipient_address), Spacer(1, 8 * mm)]
    correction = doc.dokumenttyp != '380'
    if correction:
        title.fontSize, title.leading, title.spaceAfter = 16, 19, 7
    elements.append(para(document_title, title))
    pairs = [
        ("Aussteller", doc.kunde_name if compact else None),
        ("Leistungserbringer", doc.lieferant_name if self_billed and 'empfaenger' in tokens else None),
        ("Belegdatum" if correction else "Rechnungsdatum", dt(doc.rechnungsdatum)),
        ("Fällig am", dt(doc.faelligkeitsdatum)),
        ("Käuferreferenz", doc.kundennummer),
        ("Bestellung", doc.bestellnummer),
        ("Originalrechnung", doc.bezugsrechnung),
        ("Originaldatum", dt(doc.bezugsrechnungsdatum)),
        (
            "Lieferanschrift",
            (
                f"{doc.lieferadresse}\n{doc.lieferplz} {doc.lieferort}\n{doc.lieferland}"
                if doc.lieferland
                else None
            ),
        ),
        ("Lieferdatum", dt(doc.lieferdatum)),
    ]
    if doc.leistung_beginn:
        single_day = self_billed and doc.leistung_beginn == doc.leistung_ende
        pairs.append(
            (
                "Leistungsdatum" if single_day else "Leistungszeitraum",
                dt(doc.leistung_beginn) if single_day else f"{dt(doc.leistung_beginn)} – {dt(doc.leistung_ende)}",
            )
        )
    account_result = doc.credit_account_result
    if account_result:
        balance_label, residual = account_result
        pairs.append((balance_label, money(residual) + " " + doc.waehrung))
    label_width = .31 if compact else .25
    details = Table(
        [[para(k, small), para(v, strong if account_result and k == account_result[0] else body)] for k, v in pairs if v],
        colWidths=[width * label_width * mm, width * (1 - label_width) * mm],
    )
    details.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    elements += [details, Spacer(1, (4 if correction else 6) * mm)]
    derived_storno_subject = doc.dokumenttyp == '384' and doc.betreff == f'Stornorechnung zur Rechnung {doc.bezugsrechnung}'
    if doc.betreff and not derived_storno_subject:
        elements += [para(doc.betreff, strong), Spacer(1, 4 * mm)]
    if doc.einleitung:
        elements += [para(doc.einleitung), Spacer(1, 4 * mm)]
    show_discount = any(item.has_discount for item in doc.posten)
    columns = ["Pos.", "Leistung / Artikel", "Menge", "Einzelpreis\nnetto", "USt."]
    if show_discount:
        columns.append("Rabatt")
    columns.append("Betrag\nnetto")
    weights = [9, 39, 16, 19, 12, 14, 17] if custom else [9, 65, 21, 25, 14, 18, 26]
    if not show_discount:
        weights[1] += weights.pop(5)
    column_widths = [w * width / sum(weights) * mm for w in weights]
    frame_height = min(custom.layout.first.body.height, custom.layout.following.body.height) if custom else 260
    max_description_height = max(28, frame_height * mm - 125)

    def quantity_cell(item):
        value = precise(item.menge)
        unit = pdf_unit(item.einheit, item.menge)
        inline = f"{value} {unit}"
        if pdfmetrics.stringWidth(inline, right.fontName, right.fontSize) <= column_widths[2] - 8:
            return para(inline, right)
        return Paragraph(f'{escape(value)}<br/><font size="7">{escape(unit)}</font>', right)

    def description_parts(text):
        pending, result = [para(text)], []
        while pending:
            part = pending.pop(0)
            if part.wrap(column_widths[1] - 8, max_description_height)[1] <= max_description_height:
                result.append(part)
                continue
            split = part.split(column_widths[1] - 8, max_description_height)
            if len(split) < 2:
                raise DocumentError('DOCUMENT_PROCESSING_FAILED')
            result.append(split[0])
            pending[0:0] = split[1:]
        return result
    rows = [
        [
            para(x, ParagraphStyle("Column", parent=small, fontSize=6.5 if custom else 8, leading=10))
            for x in columns
        ]
    ]
    section_headers, section_subtotals, position_rows = [], [], []
    for title, group, subtotal in position_groups(doc.posten):
        if title:
            section_headers.append(len(rows))
            rows.append([para(title, strong), *[''] * (len(columns) - 1)])
        for item in group:
            descriptions = description_parts(item.beschreibung)
            discount_kind, discount_value = item.display_discount
            row = [
                para(item.positionsnummer, small),
                descriptions[0],
                quantity_cell(item),
                para(money(item.einzelpreis_netto), right),
                para(f"{precise(item.umsatzsteuersatz)} %", right),
            ]
            if show_discount:
                discount = f"{money(discount_value)} {doc.waehrung}" if discount_kind == "amount" else f"{precise(discount_value)} %"
                row.append(para(discount, right))
            row.append(para(money(item.net), right))
            for index, description in enumerate(descriptions):
                position_rows.append(len(rows))
                rows.append(row if index == 0 else ['', description, *[''] * (len(columns) - 2)])
        if title:
            section_subtotals.append(len(rows))
            rows.append([para('Zwischensumme netto', small), *[''] * (len(columns) - 2), para(money(subtotal), right)])
    table = Table(
        rows,
        colWidths=column_widths,
        repeatRows=1,
        # Keep normal rows intact. Only split within a position when that row
        # cannot fit on a page; splitting a spanned heading stretches its cell.
        splitByRow=1,
        splitInRow=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (0, 0), (-1, 0), light),
                ("LINEBELOW", (0, 0), (-1, 0), 0.6, grey),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    section_styles = []
    for row in position_rows:
        section_styles.append(('LINEBELOW', (0, row), (-1, row), .3, colors.HexColor('#dde1e5')))
    for row in section_headers:
        section_styles += [('SPAN', (0, row), (-1, row)),
                           ('TOPPADDING', (0, row), (-1, row), 16),
                           ('BOTTOMPADDING', (0, row), (-1, row), 4),
                           ('NOSPLIT', (0, row), (-1, min(row + 1, len(rows) - 1)))]
    for row in section_subtotals:
        section_styles += [('SPAN', (0, row), (len(columns) - 2, row)), ('LINEABOVE', (0, row), (-1, row), 0.6, grey),
                           ('NOSPLIT', (0, row - 1), (-1, row))]
    if section_styles:
        table.setStyle(TableStyle(section_styles))
    elements += [table, Spacer(1, 5 * mm)]
    totals = [("Nettobetrag", doc.net)]
    for group in doc.tax_groups:
        totals.append(
            (
                f"Umsatzsteuer {precise(group['rate'])} % auf {money(group['base'])}",
                group["tax"],
            )
        )
    totals.append(("Bruttobetrag", doc.gross))
    if doc.vorausgezahlt:
        totals.append(("Bereits gezahlt", -doc.vorausgezahlt))
    if doc.rundungsbetrag:
        totals.append(("Rundung", doc.rundungsbetrag))
    totals.append(
        ('Betrag der Teilgutschrift' if doc.korrekturart == 'teilgutschrift' else
         {'381': 'Gutschriftsbetrag', '384': 'Stornobetrag', '389': 'Auszahlungsbetrag'}.get(doc.dokumenttyp, 'Zu zahlen'), doc.payable)
    )
    total_table = Table(
        [
            [
                para(k, strong if i == len(totals) - 1 else body),
                para(
                    money(v) + " " + doc.waehrung,
                    ParagraphStyle(
                        "TotalRight", parent=right, fontName=bold_font, fontSize=10
                    ),
                ),
            ]
            for i, (k, v) in enumerate(totals)
        ],
        colWidths=[width * .70 * mm, width * .30 * mm],
    )
    total_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, -1), (-1, -1), light),
                ("LINEABOVE", (0, -1), (-1, -1), 0.7, ink),
                ("TOPPADDING", (0, 0), (-1, -1), 4 if compact else 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4 if compact else 6),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    elements += [KeepTogether([total_table]), Spacer(1, (3 if compact else 5) * mm)]
    if account_result:
        account_rows = [*doc.credit_account_rows, account_result]
        account_table = Table([
            [para(label, strong if index == len(account_rows) - 1 else small), para(money(value) + " " + doc.waehrung, right)]
            for index, (label, value) in enumerate(account_rows)
        ], colWidths=[width * .68 * mm, width * .32 * mm])
        account_table.setStyle(TableStyle([
            ("BACKGROUND", (0, -1), (-1, -1), light),
            ("LINEABOVE", (0, -1), (-1, -1), .7, ink),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        elements += [KeepTogether([para("Offener Betrag der Originalrechnung · Stand zum Belegdatum", strong),
                                  account_table]), Spacer(1, 4 * mm)]
    tax_and_payment_notes = [para(note) for note in _tax_notes(doc)]
    if terms := doc.display_terms:
        tax_and_payment_notes.append(para(terms))
    if len(tax_and_payment_notes) > 1:
        elements.append(KeepTogether(tax_and_payment_notes))
    else:
        elements.extend(tax_and_payment_notes)
    if doc.iban and doc.dokumenttyp in {'380', '389'}:
        elements += [Spacer(1, (2 if compact else 4) * mm), KeepTogether([
            para("Auszahlung an den Leistungserbringer" if self_billed else "Kontoverbindung", strong),
            para(
                "\n".join(
                    filter(
                        None,
                        [
                            doc.kontoname or doc.lieferant_name,
                            doc.bankname,
                            "IBAN: " + doc.iban,
                            "BIC: " + doc.bic if doc.bic else None,
                        ],
                    )
                )
            ),
            para("Verwendungszweck: " + doc.rechnungsnummer),
        ])]
    seller_ids = " · ".join(
        filter(
            None,
            [
                "Lieferantenkennung: " + doc.lieferant_id
                if doc.lieferant_id and not (self_billed and doc.lieferant_id == doc.steuernummer) else None,
                "USt-ID: " + doc.ust_idnr if doc.ust_idnr else None,
                "Steuernummer: " + doc.steuernummer if doc.steuernummer else None,
            ],
        )
    )
    if seller_ids:
        elements += [Spacer(1, (3 if compact else 5) * mm), para(("Leistungserbringer · " if self_billed else "") + seller_ids, small)]
    if doc.kunde_ust_idnr:
        party = "Leistungsempfängers" if self_billed else "Empfängers"
        elements.append(para(f"USt-ID des {party}: " + doc.kunde_ust_idnr, small))
    if not compact:
        for prefix, label in [
            (doc.sender_party, "Elektronische Absenderadresse"),
            (doc.recipient_party, "Elektronische Empfängeradresse"),
        ]:
            identifier, scheme = doc.endpoint(prefix)
            if identifier:
                elements.append(para(f"{label}: {identifier} ({scheme})", small))

    def footer(canvas, document):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#d8dfe5"))
        canvas.line(16 * mm, 15 * mm, 194 * mm, 15 * mm)
        canvas.setFont(regular_font, 7)
        canvas.setFillColor(grey)
        canvas.drawString(16 * mm, 11 * mm, doc.document_label if doc.dokumenttyp != '380' else "Rechnungsunterlagen")
        canvas.drawRightString(194 * mm, 11 * mm, f"Seite {document.page}")
        canvas.restoreState()

    if custom:
        from reportlab.pdfgen.canvas import Canvas
        class PagedCanvas(Canvas):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.saved_pages = []
            def showPage(self):
                if len(self.saved_pages) >= 50:
                    raise DocumentError('DOCUMENT_PAGES')
                self.saved_pages.append(dict(self.__dict__))
                self._startPage()
            def save(self):
                total = len(self.saved_pages)
                for state in self.saved_pages:
                    self.__dict__.update(state)
                    page = self._pageNumber
                    draw_page(self, doc, custom.layout.first if page == 1 else custom.layout.following, None, page, total)
                    Canvas.showPage(self)
                Canvas.save(self)
        from reportlab.platypus.doctemplate import LayoutError
        try:
            pdf.build(elements, canvasmaker=PagedCanvas)
        except LayoutError:
            raise DocumentError('LETTERHEAD_OVERFLOW') from None
    else:
        frame = Frame(pdf.leftMargin, pdf.bottomMargin, pdf.width, pdf.height,
                      leftPadding=0, rightPadding=0, id='neutral')
        pdf.addPageTemplates(PageTemplate(id='neutral', frames=[frame], onPage=footer, pagesize=A4))
        pdf.build(elements)
    return output.getvalue()


def factur_x_pdf(doc, xml, letterhead=None):
    Path("visual.pdf").write_bytes(invoice_pdf(doc, letterhead))
    Path("factur-x.xml").write_bytes(xml)
    # All PostScript is static, including the ICC path. No invoice text enters it.
    Path("pdfa.ps").write_text(
        """%!
/ICCProfile (/usr/share/color/icc/ghostscript/srgb.icc) def
[/_objdef {icc_PDFA} /type /stream /OBJ pdfmark
[{icc_PDFA} << /N 3 >> /PUT pdfmark
[{icc_PDFA} ICCProfile (r) file /PUT pdfmark
[/_objdef {OutputIntent_PDFA} /type /dict /OBJ pdfmark
[{OutputIntent_PDFA} << /Type /OutputIntent /S /GTS_PDFA1 /DestOutputProfile {icc_PDFA} /OutputConditionIdentifier (sRGB) >> /PUT pdfmark
[{Catalog} << /OutputIntents [ {OutputIntent_PDFA} ] >> /PUT pdfmark
"""
    )

    def run(command):
        # Supervisor owns the whole process group; never shell=True.
        subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )

    run(
        [
            "gs",
            "-dSAFER",
            "-dBATCH",
            "-dNOPAUSE",
            "-dPDFA=3",
            "-dPDFACompatibilityPolicy=2",
            "-sDEVICE=pdfwrite",
            "-sColorConversionStrategy=RGB",
            "-dEmbedAllFonts=true",
            "--permit-file-read=" + str(ICC),
            "-sOutputFile=archival.pdf",
            "pdfa.ps",
            "visual.pdf",
        ]
    )
    run(
        JAVA
        + [
            "-jar",
            str(ROOT / "mustang/validator.jar"),
            "--action",
            "combine",
            "--disable-file-logging",
            "--source",
            str(Path("archival.pdf").resolve()),
            "--source-xml",
            str(Path("factur-x.xml").resolve()),
            "--out",
            str(Path("hybrid.pdf").resolve()),
            "--format",
            "fx",
            "--version",
            "1",
            "--profile",
            "e",
            "--no-additional-attachments",
        ]
    )
    result = Path("hybrid.pdf")
    if result.stat().st_size > 2 * 1024 * 1024:
        raise DocumentError("DOCUMENT_SIZE")
    return result.read_bytes()
