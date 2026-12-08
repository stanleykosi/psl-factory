"""Render only the client fields of one reviewed weekly document as a PowerPoint."""
import hashlib
from io import BytesIO
import json
from textwrap import wrap
from django.core.cache import cache
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

MIME = 'application/vnd.openxmlformats-officedocument.presentationml.presentation'
DECK_CACHE_TTL = 3600


def _cache_key(version, report):
    digest_input = json.dumps({
        'version_id': getattr(version, 'pk', None),
        'number': getattr(version, 'number', None),
        'payload_sha256': getattr(version, 'payload_sha256', None) or '',
        'payload': version.payload,
        'start': report.start_at.isoformat(),
        'end': report.end_at.isoformat(),
    }, sort_keys=True, default=str).encode('utf-8')
    return 'psl:weekly_deck:v1:' + hashlib.sha256(digest_input).hexdigest()


def render(version, report):
    key = _cache_key(version, report)
    cached = cache.get(key)
    if isinstance(cached, bytes) and cached:
        return cached
    fields = {s['heading']: s['text'] for s in version.payload['sections']}
    def field(key, fallback='Not recorded for this period.'):
        text = (fields.get(key) or '').strip()
        return text if text else fallback

    summary_parts = [part for part in (
        (fields.get('executive_summary') or '').strip(),
        (fields.get('next_steps') or '').strip(),
    ) if part]
    summary = '\n\n'.join(summary_parts) if summary_parts else field('status')
    pages = [
        ('Weekly status report', f"{report.start_at:%d %B %Y} to {report.end_at:%d %B %Y} (cutoff)"),
        ('Contents', 'Project overview\nProject objective\nTimeline\nScope and deliverables\nDependencies\nRisks and mitigations\nNext week’s focus\nSummary'),
        ('Project overview', field('executive_summary')), ('Project objective', field('scope')),
        ('Timeline and milestones', field('timeline')), ('Scope and deliverables', field('status')),
        ('Dependencies and client decisions', field('dependencies')), ('Risks and mitigations', field('risks')),
        ('Next week’s focus', field('next_steps')), ('Summary', summary),
        ('Weekly status report', f"Report version {version.number}"),
    ]
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    for title, body in pages:
        lines = [line for para in body.splitlines() for line in (wrap(para, width=78) or [''])]
        for offset in range(0, max(len(lines),1), 12):
            page = deck.slides.add_slide(deck.slide_layouts[6])
            for top, height, size, color, value in [
                (.55, .8, 31, '153849', title + (' (continued)' if offset else '')),
                (1.6, 5.1, 21, '284452', '\n'.join(lines[offset:offset+12])),
                (6.95, .3, 11, '406873', f'PSL Product Studio   |   {len(deck.slides)}')]:
                frame = page.shapes.add_textbox(Inches(.75), Inches(top), Inches(11.85), Inches(height)).text_frame
                frame.word_wrap = True
                for index, text in enumerate(value.splitlines() or ['']):
                    p = frame.add_paragraph() if index else frame.paragraphs[0]
                    p.text = text
                    p.font.name, p.font.size, p.font.color.rgb = 'Aptos', Pt(size), RGBColor.from_string(color)
                    p.space_after = Pt(2)
    output = BytesIO()
    deck.save(output)
    data = output.getvalue()
    cache.set(key, data, DECK_CACHE_TTL)
    return data
