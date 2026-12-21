"""An issued invoice as an A4 PDF (PSL's invoice rules, design engineer, 14 Dec 2026).

Shows the invoice number (PSL-INV-<year>-<number>), the issue and due dates, the client, the project and the signed stage
billed, the stage amount, "Tax: not applied" (no tax line and never a zero tax amount, rule 6) and the total due. A
replacement names the invoice it replaces; a re-send is marked COPY. Plain black on white as PSL's SOW. Payment
instructions are not printed: PSL has not given them yet. Deterministic output (reportlab invariant mode), so the same
document always has the same fingerprint. Uses reportlab, already a deployment dependency.
"""
from io import BytesIO

from adapters.sow_pdf import BOLD, INK, MUTED, RULE, SANS, _glyphs, GLYPH

WIDTH, HEIGHT = 595, 842
MARGIN = 56


def _text(c, x, y, value, size=10, font=SANS, colour=INK):
    c.setFillColor(colour)
    try:
        str(value).encode('cp1252')
        c.setFont(font, size)
    except UnicodeEncodeError:
        _glyphs()
        c.setFont(GLYPH, size)
    # A supported 24-digit amount with eight decimals can exceed the column.
    if x == WIDTH - MARGIN - 150:
        width = c.stringWidth(str(value))
        if width > 150:
            c.setFontSize(size * 150 / width)
    c.drawString(x, y, str(value))


def render(document, *, copy=False):
    """PDF bytes for `document` (apps/finance/invoice_sends.document)."""
    from reportlab.pdfgen.canvas import Canvas

    out = BytesIO()
    c = Canvas(out, pagesize=(WIDTH, HEIGHT), invariant=1, pageCompression=1)
    c.setTitle(f'Invoice {document["number"]}' + (' (copy)' if copy else ''))
    c.setAuthor(document['organisation'])
    y = HEIGHT - MARGIN
    _text(c, MARGIN, y, document['organisation'], 14, BOLD)
    if copy:
        _text(c, WIDTH - MARGIN - 60, y, 'COPY', 14, BOLD)
    if document.get('office'):
        y -= 16
        _text(c, MARGIN, y, document['office'], 9, colour=MUTED)
    y -= 40
    _text(c, MARGIN, y, 'Invoice', 22, BOLD)
    y -= 22
    _text(c, MARGIN, y, document['number'], 12, BOLD)
    if document.get('replaces'):
        y -= 16
        _text(c, MARGIN, y, f'Replaces invoice {document["replaces"]}, which is void.', 10, colour=MUTED)
    y -= 34
    for label, value in (('Issued', document['issued_on']), ('Due', document['due_on']), ('Billed to', document['client']),
                         ('Project', document['project']), ('Contract', document['contract'])):
        _text(c, MARGIN, y, label, 9, colour=MUTED)
        _text(c, MARGIN + 110, y, value or '—', 10)
        y -= 18
    y -= 18
    c.setStrokeColor(RULE)
    c.line(MARGIN, y, WIDTH - MARGIN, y)
    y -= 20
    _text(c, MARGIN, y, 'Description', 9, colour=MUTED)
    _text(c, WIDTH - MARGIN - 150, y, 'Amount', 9, colour=MUTED)
    y -= 20
    _text(c, MARGIN, y, document['description'], 10)
    _text(c, WIDTH - MARGIN - 150, y, document.get('net') or document['amount'], 10)
    y -= 26
    c.line(MARGIN, y, WIDTH - MARGIN, y)
    y -= 20
    if document.get('tax') is None:
        _text(c, MARGIN, y, 'Tax: not applied', 10)
    else:
        _text(c, MARGIN, y, 'Tax', 10)
        _text(c, WIDTH - MARGIN - 150, y, document['tax'], 10)
    y -= 22
    _text(c, MARGIN, y, 'Total due', 11, BOLD)
    _text(c, WIDTH - MARGIN - 150, y, document['amount'], 11, BOLD)
    # Only show the months actually billed. The usage summary never repeats
    # a transaction ID, includes another customer or invents a unit price.
    charges = document.get('usage') or []
    for index, row in enumerate(charges):
        if index == 0 or y < MARGIN + 105:
            if y < MARGIN + 105:
                c.showPage()
                y = HEIGHT - MARGIN
                _text(c, MARGIN, y, document['number'] + (' · COPY' if copy else ''), 12, BOLD)
            y -= 33
            _text(c, MARGIN, y, 'Service month and price', 9, BOLD)
            _text(c, WIDTH - MARGIN - 150, y, 'Including tax', 9, BOLD)
            y -= 18
        line = f"{row['period']} · {row['quantity']} × {document['currency']} {row['rate']} per {row['unit']}"
        _text(c, WIDTH - MARGIN - 150, y, f"{document['currency']} {row['total']}", 9)
        while line:
            end = min(len(line), 72)
            while end > 1 and c.stringWidth(line[:end], SANS, 9) > WIDTH - 2 * MARGIN - 165:
                end -= 1
            _text(c, MARGIN, y, line[:end], 9)
            line = line[end:]
            y -= 13
        y -= 4
    c.showPage()
    c.save()
    return out.getvalue()
