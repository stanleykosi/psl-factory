"""Ibadan Dairies (fictional) signed SOW acknowledgement for the 10 Dec live test. Usage: make_signed_sow.py OUT.pdf"""
import sys
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
ss = getSampleStyleSheet()
doc = SimpleDocTemplate(sys.argv[1], pagesize=A4, title='Ibadan Dairies signed SOW (demo)')
doc.build([
    Paragraph('DEMO DOCUMENT · synthetic test data, not a real client', ss['Italic']),
    Paragraph('Statement of Work · Supplier ordering app', ss['Title']),
    Paragraph('Client: Ibadan Dairies Ltd · Reference IBD-RFP-2026-12 · Prepared by Camala Chelsea, PSL', ss['BodyText']),
    Spacer(1, 12),
    Paragraph('Price NGN 3,828,000. Billing: Contract signed NGN 1,148,400 (30%); UAT passed NGN 1,531,200 (40%); '
              'Full rollout NGN 1,148,400 (30%). Indicative timeline about 2 weeks.', ss['BodyText']),
    Spacer(1, 18),
    Paragraph('Client acknowledgement', ss['Heading2']),
    Paragraph('Signed for Ibadan Dairies Ltd by Funmi Adeyemi, Procurement Lead (fictional), on 10 December 2026.', ss['BodyText']),
])
