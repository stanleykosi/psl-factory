"""Production end-to-end test kit (fictional client Ogun Fresh Farms). Synthetic data, every page marked DEMO.
Usage:
  make_kit.py                      -> RFP, award letter, kickoff transcript, design sign-off (milestone evidence)
  make_kit.py uat                  -> UAT sign-off (evidence for the UAT passed milestone)
  make_kit.py sow PRICE S1 S2 S3   -> signed SOW with the price and three billing-stage shares (percent) from Costing
"""
import sys
from decimal import Decimal, ROUND_HALF_UP
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
ss = getSampleStyleSheet()
import os
CLIENT, CONTACT = 'Ogun Fresh Farms Ltd', 'Tunde Bakare, Operations Manager'
# The production run logged the bid again as OFF-RFP-2026-11-B; its PM is the account named "PMO Member".
REF = os.environ.get('OGUN_REF', 'OFF-RFP-2026-11')
PM = os.environ.get('OGUN_PM', 'Camala Chelsea')
DEMO = Paragraph('DEMO DOCUMENT · synthetic test data for the PSL Factory production test, not a real client', ss['Italic'])

def build(name, title, parts):
    SimpleDocTemplate(name, pagesize=A4, title=f'{title} (demo)').build([DEMO, Paragraph(title, ss['Title'])] + parts)

def p(t, s='BodyText'): return Paragraph(t, ss[s])

def kit():
    build('ogun-rfp.pdf', 'Request for Proposal · Farm-to-retailer order and delivery app', [
        p(f'Issued by {CLIENT}, Abeokuta, Ogun State · Reference {REF} · Issued 2 November 2026'),
        p('Submission deadline: 16 November 2026, 17:00 WAT. Contact: ' + CONTACT + ', tunde.bakare@ogunfresh.test'), Spacer(1, 10),
        p('Background', 'Heading2'),
        p('Ogun Fresh Farms supplies vegetables and eggs to about 60 retailers in Abeokuta and Lagos. Orders arrive by phone and WhatsApp, '
          'and deliveries are planned on paper. We want one app for retailers to order and track deliveries, and a back office for our staff.'),
        p('Requirements', 'Heading2'),
        p('1. Retailer app (web, mobile-first): sign-up, product list with daily prices, ordering, delivery tracking, order history.'),
        p('2. Staff back office: confirm orders, plan delivery routes by van, mark deliveries done, daily sales report.'),
        p('3. Notifications by SMS and WhatsApp for order confirmation and delivery.'),
        p('4. Design concepts for review and approval before development; user acceptance testing (UAT) before go-live.'),
        p('Out of scope: payments online (retailers pay on delivery), accounting integration.'),
        p('Commercials', 'Heading2'),
        p('Please give a fixed price in NGN with billing stages tied to delivery milestones, and an indicative timeline.'),
    ])
    build('ogun-award-letter.pdf', 'Letter of award', [
        p(f'{CLIENT} · 20 November 2026'), Spacer(1, 10),
        p(f'Dear PSL, following our evaluation of proposals for {REF} (Farm-to-retailer order and delivery app), we are pleased to award the work to PSL '
          'on the terms of your proposal, subject to signing the Statement of Work.'), Spacer(1, 10),
        p(f'Signed: {CONTACT}, for {CLIENT} (fictional).'),
    ])
    build('ogun-kickoff-transcript.pdf', 'Kickoff call transcript · 27 November 2026', [
        p(f'Attendees: {PM} (PSL, PM), {CONTACT} (Ogun Fresh Farms). Duration 25 minutes.'), Spacer(1, 8),
        p(f'{PM}: Thanks for joining. The SOW is signed, so today we agree the plan and how we work together.'),
        p('Tunde: Good. Our priority is the retailer ordering screens; the delivery planning can follow.'),
        p(f'{PM}: We will start with design concepts. I will send the design review pack by 4 December.'),
        p('Tunde: I will review the designs with our two sales leads and reply by 8 December.'),
        p(f'{PM}: For UAT we need five retailers willing to test. Can you name them by 11 December?'),
        p('Tunde: Yes, I will send the five retailer names by 11 December.'),
        p(f'{PM}: So we agree: designs first, then ordering, then delivery planning. Weekly update every Friday.'),
        p('Tunde: Agreed.'),
    ])
    build('ogun-design-signoff.pdf', 'Design approval · milestone sign-off', [
        p(f'{CLIENT} · 9 December 2026 · Reference {REF}'), Spacer(1, 10),
        p('We have reviewed the design concepts PSL presented on 4 December 2026 for the retailer app and the staff back office '
          '(sign-up, product list, ordering, delivery tracking, order confirmation, route planning and daily report screens).'),
        p('We approve the designs. Development may start.'), Spacer(1, 10),
        p(f'Approved by {CONTACT}, for {CLIENT} (fictional), 9 December 2026.'),
    ])

def uat():
    build('ogun-uat-signoff.pdf', 'User acceptance testing · milestone sign-off', [
        p(f'{CLIENT} · 12 December 2026 · Reference {REF}'), Spacer(1, 10),
        p('Five of our retailers tested the retailer app and our staff tested the back office from 9 to 11 December 2026 '
          '(ordering, delivery tracking, order confirmation, route planning and the daily report).'),
        p('All agreed test cases passed. The two small issues found (a typo on the order screen and a slow report filter) were fixed '
          'and re-tested on 11 December. We accept the system as tested.'), Spacer(1, 10),
        p(f'Accepted by {CONTACT}, for {CLIENT} (fictional), 12 December 2026.'),
    ])

def sow(price, shares):
    price = Decimal(price); shares = [Decimal(s) for s in shares]
    names = ['Contract signed', 'UAT passed', 'Full rollout']
    amounts = [(price * s / 100).quantize(Decimal('1'), ROUND_HALF_UP) for s in shares]
    amounts[-1] = price - sum(amounts[:-1])
    lines = '; '.join(f'{n} NGN {a:,} ({s}%)' for n, a, s in zip(names, amounts, shares))
    build('ogun-signed-sow.pdf', 'Statement of Work · Farm-to-retailer order and delivery app', [
        p(f'Client: {CLIENT} · Reference {REF} · Prepared by {PM}, PSL'), Spacer(1, 10),
        p(f'Price NGN {price:,}. Billing: {lines}.'), Spacer(1, 16),
        p('Client acknowledgement', 'Heading2'),
        p(f'Signed for {CLIENT} by {CONTACT} (fictional) on 24 November 2026.'),
    ])

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'sow': sow(sys.argv[2], sys.argv[3:6])
    elif len(sys.argv) > 1 and sys.argv[1] == 'uat': uat()
    else: kit()
