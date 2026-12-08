"""PSL's Scope of Work as a PDF: landscape slide pages in PSL's layout (from PSL's sample SOW, 5 Dec 2026).

Renders the structured SOW built by apps/pmo/sow_document.build, page by page like PSL's sample deck: cover, contents,
overview, objectives, design and development deliverables, core modules, a week-by-week timeline, pricing,
communication and governance, the engagement summary, the client's acknowledgement and who prepared it. Plain black on
white with grey labels, as the sample. Uses reportlab (already a deployment dependency, see requirements.deploy.txt).
"""
from functools import lru_cache
import hashlib
from io import BytesIO
import json
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape

WIDTH, HEIGHT = 960, 540
MARGIN = 56
INK, MUTED, FAINT, RULE, DARK, PAPER = '#0A0A0A', '#6B6B6B', '#9A9A9A', '#D9D9D9', '#0A0A0A', '#FFFFFF'
SANS, BOLD, GLYPH = 'Helvetica', 'Helvetica-Bold', 'PSLSowGlyphs'
LOGO = Path(__file__).with_name('assets') / 'psl-product-studio-logo.png'
FONT_FILE = Path(__file__).with_name('fonts') / 'DejaVuSans.ttf'
RENDER_LOCK = Lock()


@lru_cache(maxsize=1)
def _glyphs():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    pdfmetrics.registerFont(TTFont(GLYPH, str(FONT_FILE)))
    return True


def markup(text):
    """Escaped paragraph text; characters Helvetica cannot print (₦ and other non-Latin-1) use the bundled font."""
    out = []
    for char in str(text):
        if char == '\n':
            out.append('<br/>')
            continue
        try:
            char.encode('cp1252')
            out.append(escape(char))
        except UnicodeEncodeError:
            out.append(f'<font name="{GLYPH}">{escape(char)}</font>')
    return ''.join(out)


class Deck:
    def __init__(self, document, preview):
        from reportlab.pdfgen.canvas import Canvas

        self.d = document
        self.preview = preview
        self.out = BytesIO()
        self.c = Canvas(self.out, pagesize=(WIDTH, HEIGHT), invariant=1, pageCompression=1)
        self.c.setTitle('Scope of Work · ' + document['cover']['project'])
        self.c.setAuthor(document['prepared_by']['organisation'])
        self.page = 0

    # Drawing helpers.
    def style(self, size, font=SANS, color=INK, leading=None, align=0):
        from reportlab.lib.styles import ParagraphStyle

        return ParagraphStyle('s', fontName=font, fontSize=size, leading=leading or size * 1.3, textColor=color, alignment=align)

    def para(self, text, x, top, width, size, font=SANS, color=INK, leading=None, align=0, max_height=None, min_size=7):
        """Draw text with its top at `top`; shrinks to fit `max_height`. Returns the height used."""
        from reportlab.platypus import Paragraph

        while True:
            p = Paragraph(markup(text), self.style(size, font, color, leading, align))
            _, h = p.wrap(width, HEIGHT)
            if max_height is None or h <= max_height or size <= min_size:
                p.drawOn(self.c, x, top - h)
                return h
            size -= 0.5
            leading = None

    def fill(self, color):
        self.c.setFillColor(color)
        self.c.setStrokeColor(color)

    def start(self, dark=False):
        if self.page:
            self.c.showPage()
        self.page += 1
        if dark:
            self.fill(DARK)
            self.c.rect(0, 0, WIDTH, HEIGHT, stroke=0, fill=1)
        if self.preview:
            self.fill('#B45309')
            self.c.setFont(BOLD, 8)
            self.c.drawRightString(WIDTH - MARGIN, HEIGHT - 22, 'PREVIEW · not yet approved or reviewed for the client')
        if self.page > 1:
            color = FAINT
            self.fill(color)
            self.c.setFont(SANS, 8)
            self.c.drawString(MARGIN, 24, f'{self.d["prepared_by"]["organisation"]} · Scope of Work · {self.d["cover"]["client"]}'[:140])
            self.c.drawRightString(WIDTH - MARGIN, 24, f'P. {self.page:02d}')

    def heading(self, eyebrow, title, subtitle=None, dark=False):
        top = HEIGHT - MARGIN
        if eyebrow:
            self.para(eyebrow, MARGIN, top, 400, 11, SANS, FAINT)
            top -= 22
        h = self.para(title, MARGIN, top, WIDTH - 2 * MARGIN, 34, BOLD, PAPER if dark else INK, max_height=90, min_size=20)
        top -= h + 10
        if subtitle:
            h = self.para(subtitle, MARGIN, top, 620, 13, SANS, '#B8B8B8' if dark else MUTED, max_height=60)
            top -= h + 8
        return top - 18

    def logo(self, x, y, width):
        from reportlab.lib.utils import ImageReader

        image = ImageReader(str(LOGO))
        w, h = image.getSize()
        self.c.drawImage(image, x, y, width=width, height=width * h / w, mask='auto')

    def cards(self, rows, top, columns, *, numbered=True, bottom=60, dark=False):
        """Numbered cards in a grid: a number, a bold title and a description each."""
        if not rows:
            return
        columns = max(1, columns)
        gap = 22
        width = (WIDTH - 2 * MARGIN - gap * (columns - 1)) / columns
        lines = max(1, -(-len(rows) // columns))
        height = (top - bottom - gap * (lines - 1)) / lines
        for i, row in enumerate(rows):
            col, line = i % columns, i // columns
            x, y = MARGIN + col * (width + gap), top - line * (height + gap)
            self.fill(RULE if not dark else '#333333')
            self.c.setLineWidth(0.8)
            self.c.line(x, y, x + width, y)
            inner = y - 12
            if numbered:
                self.para(f'{i + 1:02d}', x, inner, width, 11, BOLD, FAINT)
                inner -= 20
            h = self.para(row['title'], x, inner, width, 15, BOLD, PAPER if dark else INK, max_height=height * 0.35, min_size=10)
            inner -= h + 6
            self.para(row['description'], x, inner, width, 11, SANS, '#B8B8B8' if dark else MUTED, max_height=max(20, inner - (y - height)), min_size=7)

    def stack(self, items, x, top, width, size, color, *, first=None, bottom=50):
        """Short items one under another; the whole list shrinks until it fits above `bottom`."""
        from reportlab.platypus import Paragraph

        while True:
            heights = [Paragraph(markup(item), self.style(size)).wrap(width, HEIGHT)[1] for item in items]
            if sum(heights) + 6 * len(items) <= top - bottom or size <= 6:
                break
            size -= 0.5
        y = top
        for i, item in enumerate(items):
            y -= self.para(item, x, y, width, size, SANS, first if first and i == 0 else color) + 6

    # Pages.
    def cover(self):
        d = self.d['cover']
        self.start()
        self.logo(MARGIN, HEIGHT - MARGIN - 44, 150)
        self.para(d['title'], MARGIN, 330, 520, 82, BOLD, INK, leading=80, max_height=180, min_size=40)
        self.para(d['brief'], MARGIN, 128, 460, 14, SANS, MUTED, leading=20, max_height=76)
        # The month in a rounded pill, then the client and project, on the right as in the sample.
        self.fill(FAINT)
        self.c.setLineWidth(0.8)
        self.c.roundRect(WIDTH - MARGIN - 130, 150, 100, 30, 15, stroke=1, fill=0)
        self.fill(INK)
        self.c.setFont(SANS, 12)
        self.c.drawCentredString(WIDTH - MARGIN - 80, 160, d['month'])
        self.para(d['client'] if d['client'] == d['project'] else f'{d["client"]} · {d["project"]}', WIDTH - MARGIN - 330, 130, 330, 12, BOLD, MUTED, align=2, max_height=40)

    def contents(self, pages):
        self.start()
        top = self.heading('Index', 'Table of Contents', 'Seven sections covering the engagement end-to-end, from project objective through to sign-off.')
        row_h = min(40, (top - 60) / max(1, len(self.d['contents'])))
        for i, row in enumerate(self.d['contents']):
            y = top - i * row_h
            self.fill(RULE)
            self.c.setLineWidth(0.6)
            self.c.line(MARGIN, y - row_h + 8, WIDTH - MARGIN, y - row_h + 8)
            self.fill(FAINT)
            self.c.setFont(BOLD, 12)
            self.c.drawString(MARGIN, y - row_h + 18, row['number'])
            self.fill(INK)
            self.c.setFont(BOLD, 16)
            self.c.drawString(MARGIN + 60, y - row_h + 18, row['title'])
            self.fill(MUTED)
            self.c.setFont(SANS, 12)
            self.c.drawRightString(WIDTH - MARGIN, y - row_h + 18, f'P. {pages[row["title"]]:02d}')

    def overview(self):
        self.start()
        top = self.heading('Section 01', 'Project Overview')
        self.para(self.d['overview'], MARGIN, top, 640, 14, SANS, INK, leading=21, max_height=top - 60)

    def objectives(self):
        self.start()
        top = self.heading('Section 02', 'Project Objective')
        self.cards(self.d['objectives'], top, min(3, max(1, len(self.d['objectives']))))

    def deliverables(self, rows, title, subtitle, first):
        self.start()
        top = self.heading('Section 03 · Scope Deliverables' if first else 'Scope Deliverables', title, subtitle)
        self.cards(rows, top, min(3, max(1, len(rows))) if len(rows) <= 3 else (2 if len(rows) == 4 else 3))

    def modules(self):
        self.start()
        top = self.heading('Section 04', 'Core Functional Modules',
                           'Integrated modules supporting the platform’s users, operations and administration.')
        rows = self.d['modules']
        self.cards(rows, top, 3 if len(rows) != 4 else 2)

    def timeline(self):
        t = self.d['timeline']
        self.start(dark=True)
        top = self.heading('Section 05', 'Timeline', dark=True)
        # Duration box.
        self.fill(FAINT)
        self.c.setFont(SANS, 9)
        self.c.drawString(MARGIN, top + 4, 'DURATION')
        self.fill(PAPER)
        self.c.setFont(BOLD, 22)
        self.c.drawString(MARGIN, top - 22, self.d['summary']['duration'].title())
        top -= 50
        weeks, rows = t['weeks'], t['milestones']
        if not rows or not weeks or weeks <= 0:
            return
        label_w = 270
        grid_x, grid_w = MARGIN + label_w, WIDTH - 2 * MARGIN - label_w
        col = grid_w / max(1, weeks)
        self.fill(FAINT)
        self.c.setFont(SANS, 9)
        self.c.drawString(MARGIN, top, 'MILESTONE')
        for w in range(weeks):
            self.c.drawCentredString(grid_x + col * w + col / 2, top, f'W{w + 1}' if weeks <= 26 or w % 2 == 0 else '')
        top -= 12
        row_h = min(30, (top - 50) / max(1, len(rows)))
        for i, row in enumerate(rows):
            y = top - (i + 1) * row_h
            self.fill('#2A2A2A')
            self.c.setLineWidth(0.5)
            self.c.line(MARGIN, y, WIDTH - MARGIN, y)
            self.para(row['name'], MARGIN, y + row_h - 6, label_w - 14, 10, SANS, PAPER, max_height=row_h - 6, min_size=6.5)
            self.fill(PAPER)
            bar_y, bar_h = y + row_h * 0.25, row_h * 0.5
            self.c.roundRect(grid_x + col * (row['start_week'] - 1) + 2, bar_y, col * (row['end_week'] - row['start_week'] + 1) - 4,
                             bar_h, min(6, bar_h / 2), stroke=0, fill=1)

    @staticmethod
    def stage_text(row):
        return f'{row["percent"]}%', f'{row["name"]} · {row["trigger"]}'

    def pricing(self):
        p = self.d['pricing']
        self.start()
        top = self.heading('Section 06', 'Pricing', p['note'])
        self.fill(FAINT)
        self.c.setFont(SANS, 9)
        self.c.drawString(MARGIN, top, 'TOTAL COST')
        self.para(p['total_text'], MARGIN, top - 8, 400, 40, BOLD, INK, max_height=60, min_size=20)
        y = top - 80
        width = 400
        for row in p['billing_stages']:
            big, small = self.stage_text(row)
            self.fill(RULE)
            self.c.line(MARGIN, y, MARGIN + width, y)
            self.para(big, MARGIN, y - 8, 80, 22, BOLD, INK)
            h = self.para(small, MARGIN + 90, y - 10, width - 90, 11, SANS, MUTED, max_height=34)
            y -= max(40, h + 18)
        # Included items, as the sample's costing table.
        x, w = WIDTH - MARGIN - 380, 380
        self.fill(FAINT)
        self.c.setFont(SANS, 9)
        self.c.drawString(x, top, 'INCLUDED IN THIS SCOPE')
        rows = p['included']
        row_h = min(30, (top - 70) / max(1, len(rows)))
        for i, row in enumerate(rows):
            y = top - 14 - i * row_h
            self.fill(RULE)
            self.c.line(x, y - row_h, x + w, y - row_h)
            self.para(row['item'], x, y - 8, w - 110, 11, SANS, INK, max_height=row_h - 6, min_size=7)
            self.fill(INK)
            self.c.setFont(BOLD, 11)
            self.c.drawRightString(x + w, y - 19, row['status'])

    def governance(self):
        self.start()
        top = self.heading(None, 'Communication & Governance')
        self.cards(self.d['governance'], top, 3, bottom=220)

    def summary(self):
        s = self.d['summary']
        self.start(dark=True)
        top = self.heading('Section 07', 'Engagement Summary', 'Headline numbers and commercial terms.', dark=True)
        col_w = (WIDTH - 2 * MARGIN - 3 * 24) / 4
        xs = [MARGIN + i * (col_w + 24) for i in range(4)]

        def label(x, y, text):
            self.fill(FAINT)
            self.c.setFont(SANS, 8.5)
            self.c.drawString(x, y, text)

        label(xs[0], top, 'TOTAL COST')
        h = self.para(s['total_text'], xs[0], top - 8, col_w, 22, BOLD, PAPER, max_height=60, min_size=12)
        label(xs[0], top - 30 - h, 'DURATION')
        self.para(s['duration'], xs[0], top - 38 - h, col_w, 20, BOLD, PAPER)
        self.para(s['delay_clause'], xs[0], top - 70 - h, col_w, 9.5, SANS, '#B8B8B8', max_height=80)
        label(xs[1], top, 'BILLING STRUCTURE')
        y = top - 12
        for row in s['billing_stages']:
            big, small = self.stage_text(row)
            self.para(big, xs[1], y, col_w, 16, BOLD, PAPER)
            h = self.para(small, xs[1], y - 20, col_w, 9.5, SANS, '#B8B8B8', max_height=40)
            y -= 28 + h
        label(xs[2], top, 'MILESTONES')
        self.stack([f'{i + 1:02d}  {name}' for i, name in enumerate(s['milestones'])], xs[2], top - 12, col_w, 10, PAPER)
        label(xs[3], top, 'OUT OF SCOPE')
        self.stack(['· ' + item for item in s['out_of_scope']], xs[3], top - 12, col_w, 9.5, PAPER, first='#B8B8B8')

    def acknowledgement(self):
        a = self.d['acknowledgement']
        self.start()
        top = self.heading('Acknowledgement', 'Signed & Sealed',
                           f'To be acknowledged and signed off by an authorised representative of {a["client"]}.')
        width = (WIDTH - 2 * MARGIN - 3 * 30) / 4
        for i, name in enumerate(a['fields']):
            x = MARGIN + i * (width + 30)
            self.fill(INK)
            self.c.setLineWidth(1)
            self.c.line(x, top - 110, x + width, top - 110)
            self.fill(FAINT)
            self.c.setFont(SANS, 9)
            self.c.drawString(x, top - 126, name.upper())

    def prepared(self):
        p = self.d['prepared_by']
        self.start()
        self.logo(MARGIN, HEIGHT - MARGIN - 44, 150)
        self.para('Thank You.', MARGIN, 330, 520, 64, BOLD, INK, max_height=90)
        rows = [('PREPARED BY', f'{p["name"]}\n{p["organisation"]}'), ('EMAIL', p['email']), ('OFFICE', p['office'])]
        x = WIDTH - MARGIN - 330
        y = 300
        for label, value in rows:
            self.fill(FAINT)
            self.c.setFont(SANS, 9)
            self.c.drawString(x, y, label)
            h = self.para(value, x, y - 8, 330, 13, BOLD if label == 'PREPARED BY' else SANS, INK, max_height=60)
            y -= h + 30

    def render(self):
        d = self.d
        # Cover 1, contents 2, overview 3, objectives 4, then one page per kind of deliverable from 5.
        n = 5 + int(bool(d['design_deliverables'])) + int(bool(d['development_deliverables']))
        pages = {'Overview': 3, 'Project Objective': 4, 'Scope Deliverables': 5, 'Core Functional Modules': n,
                 'Timeline': n + 1, 'Pricing': n + 2, 'Summary': n + 4}
        self.cover()
        self.contents(pages)
        self.overview()
        self.objectives()
        first = True
        if d['design_deliverables']:
            self.deliverables(d['design_deliverables'], 'Design Deliverables', None, first)
            first = False
        if d['development_deliverables']:
            self.deliverables(d['development_deliverables'], 'Development Deliverables',
                              'Engineering streams that take the approved designs to a live, deployed product.', first)
        self.modules()
        self.timeline()
        self.pricing()
        self.governance()
        self.summary()
        self.acknowledgement()
        self.prepared()
        self.c.save()
        return self.out.getvalue()


SOW_PDF_CACHE_TTL = 3600


def _cache_key(document, preview):
    raw = json.dumps({'preview': bool(preview), 'document': document}, sort_keys=True, default=str).encode('utf-8')
    return 'psl:sow_pdf:v1:' + hashlib.sha256(raw).hexdigest()


def render(document, *, preview=False):
    """The SOW PDF bytes for a structured PSL-layout SOW (cached by exact content digest)."""
    from django.core.cache import cache

    key = _cache_key(document, preview)
    cached = cache.get(key)
    if isinstance(cached, bytes) and cached:
        return cached
    with RENDER_LOCK:
        _glyphs()
        data = Deck(document, preview).render()
    cache.set(key, data, SOW_PDF_CACHE_TTL)
    return data
