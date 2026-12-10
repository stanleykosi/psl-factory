"""Ibadan Dairies (fictional) award letter for the 10 Dec live test. Usage: make_award.py OUT.pdf"""
import sys
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
ss = getSampleStyleSheet()
doc = SimpleDocTemplate(sys.argv[1], pagesize=A4, title='Ibadan Dairies award letter (demo)')
body = [
    Paragraph('DEMO DOCUMENT · synthetic test data, not a real client', ss['Italic']),
    Paragraph('Ibadan Dairies Ltd', ss['Title']),
    Paragraph('10 December 2026', ss['BodyText']), Spacer(1, 12),
    Paragraph('To: Camala Chelsea, PSL', ss['BodyText']),
    Paragraph('Re: RFP IBD-RFP-2026-12 · Supplier ordering app', ss['Heading2']),
    Paragraph('We are pleased to inform you that PSL has been selected for the supplier ordering app, at the proposed '
              'price of NGN 3,828,000 billed 30% on contract signature, 40% on UAT and 30% on full rollout. '
              'Please send the statement of work for signature.', ss['BodyText']), Spacer(1, 24),
    Paragraph('Yours faithfully,<br/>Funmi Adeyemi, Procurement Lead, Ibadan Dairies Ltd (fictional)', ss['BodyText']),
]
doc.build(body)
