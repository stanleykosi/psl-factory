"""Render only the client fields of one reviewed weekly document as a PowerPoint."""
from io import BytesIO
from textwrap import wrap
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

MIME = 'application/vnd.openxmlformats-officedocument.presentationml.presentation'


def render(version, report):
    fields = {s['heading']:s['text'] for s in version.payload['sections']}
    pages = [
        ('Weekly status report', f"{report.start_at:%d %B %Y} to {report.end_at:%d %B %Y} (cutoff)"),
        ('Contents', 'Project overview\nProject objective\nTimeline\nScope and deliverables\nDependencies\nRisks and mitigations\nNext week’s focus\nSummary'),
        ('Project overview', fields['executive_summary']), ('Project objective', fields['scope']),
        ('Timeline and milestones', fields['timeline']), ('Scope and deliverables', fields['status']),
        ('Dependencies and client decisions', fields['dependencies']), ('Risks and mitigations', fields['risks']),
        ('Next week’s focus', fields['next_steps']), ('Summary', fields['status']),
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
    return output.getvalue()
