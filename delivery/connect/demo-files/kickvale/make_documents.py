"""Kickvale (fictional betting company) document set for the PM meeting. Usage: kickvale_docs.py OUTDIR [PRICE_NGN]"""
import sys, os
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

out = sys.argv[1]
price = sys.argv[2] if len(sys.argv) > 2 else '58,400,000'
DATE = '9 December 2026'
REF = 'KICKVALE-2026-12-09'
CLIENT = 'Kickvale Gaming Ltd'
CONTACT, TITLE = 'Adaeze Okonkwo', 'Head of Product, Kickvale Gaming Ltd'
PM = 'Camala Chelsea'

ss = getSampleStyleSheet()
H1 = ParagraphStyle('H1', parent=ss['Title'], fontSize=20, leading=24, alignment=0, spaceAfter=6)
H2 = ParagraphStyle('H2', parent=ss['Heading2'], fontSize=13, spaceBefore=10, spaceAfter=4)
B = ParagraphStyle('B', parent=ss['BodyText'], fontSize=10, leading=14)
S = ParagraphStyle('S', parent=B, fontSize=9, textColor=colors.HexColor('#555555'))
def P(t, s=B): return Paragraph(t, s)
def bullets(items): return [P('&bull;&nbsp;' + i) for i in items]
def numbered(items): return [P(f'{n}.&nbsp;{i}') for n, i in enumerate(items, 1)]
def table(rows, widths):
    t = Table([[P(c) for c in r] for r in rows], colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#999999')),
                           ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#EEEEEE')), ('VALIGN', (0,0), (-1,-1), 'TOP')]))
    return t
def footer(canvas, doc):
    canvas.saveState(); canvas.setFont('Helvetica', 8); canvas.setFillColor(colors.HexColor('#777777'))
    canvas.drawRightString(A4[0]-18*mm, 10*mm, f'{doc.page}'); canvas.restoreState()
def build(name, title, story):
    SimpleDocTemplate(os.path.join(out, name), pagesize=A4, title=title, author=CLIENT if 'brief' in name or 'award' in name else 'PSL Product Studio',
                      leftMargin=18*mm, rightMargin=18*mm, topMargin=18*mm, bottomMargin=18*mm).build(story, onFirstPage=footer, onLaterPages=footer)

# 1. Developer brief
s = [P('Kickvale — Sports Betting Platform: Developer Brief', H1), P(f'{DATE} &middot; {CONTACT}', S), Spacer(1, 8),
 P('Project overview', H2),
 P('Kickvale is a licensed sports betting business. Today our customers bet through agents in shops and a basic mobile site '
   'we rent from a third party. We want our own platform: a fast mobile-first website where customers open an account, fund a '
   'wallet, place bets on football and other sports, cash out and withdraw winnings, and a back office where our staff run '
   'trading, payments, customer support and compliance from one place.'),
 P('The platform has three parts:'),
 *numbered(['<b>Public website</b> — who we are, promotions, how to bet, responsible gambling information and sign-up.',
            '<b>Customer app (mobile web)</b> — account, identity checks, wallet, sportsbook, bet slip, bet history, cash out and withdrawals.',
            '<b>Back office</b> — trading and risk, payments, customer support, compliance, agents and reports.']),
 P('Goals', H2),
 *bullets(['A new customer can sign up, verify and place a first bet from a phone in under 5 minutes.',
           'Odds update live during matches, and a bet slip never accepts a price the customer did not see.',
           'Deposits reach the wallet within a minute; approved withdrawals are paid the same day.',
           'Every bet settles automatically from the official result feed, with manual settlement only by authorised traders.',
           'Management can see turnover, payouts, gross gaming revenue and liabilities at any time.',
           'The platform meets Nigerian gaming licence conditions, responsible gambling rules and data protection law from day one.']),
 P('Market and currency: Nigeria first; all amounts in Nigerian naira (&#8358;). Build so that another country or currency can be added later without a rewrite.'),
 P('Users and roles', H2),
 P('Every staff action is limited by role. Staff sign in with email, password and a one-time code (two-factor authentication is required).'),
 table([['Role', 'Who they are', 'What they can do'],
        ['Visitor', 'Anyone on the public site', 'Read pages, view odds, see promotions, start sign-up'],
        ['Customer', 'Verified account holder (18+)', 'Fund wallet, place and cash out bets, withdraw, set limits, self-exclude, raise tickets'],
        ['Trader', 'Odds and markets staff', 'Manage markets, suspend or settle events, adjust prices within limits'],
        ['Risk Manager', 'Senior trader', 'Set stake and liability limits, flag suspicious accounts, approve manual settlements'],
        ['Payments Officer', 'Finance staff', 'Review and release withdrawals, reconcile deposits, handle refunds'],
        ['Compliance Officer', 'Licence and AML staff', 'Review identity checks, AML alerts, self-exclusions, regulator reports'],
        ['Customer Support', 'Support desk', 'View customer profiles (read-only money data), answer tickets, reset access'],
        ['Super Admin', 'Management', 'Everything above, plus staff accounts, roles, settings, audit log and all reports']],
       [32*mm, 45*mm, 97*mm]),
 P('A trader who settles an event manually cannot also approve that settlement, and the person who approves a large withdrawal cannot release it.', S),
 P('Public website', H2),
 *bullets(['Home, Sports (today’s and upcoming matches), Promotions, How to bet, Responsible gambling, About us, FAQs, Contact, Legal pages (Terms, Privacy, Cookies, Betting rules, Complaints).',
           'Mobile-first; pages load in under 3 seconds on 3G/4G. Staff can edit pages, FAQs and promotions without a developer.',
           'Age gate (18+) and licence number shown on every page; cookie consent banner; analytics and ad tracking.']),
 P('Customer app', H2),
 P('<b>Account and identity.</b> Sign up with phone number; verify by one-time code. Identity check with BVN or NIN and date of birth before the first withdrawal; under-18s are refused. One account per person.'),
 P('<b>Wallet.</b> Deposit by card, bank transfer and USSD through a payment provider. Withdraw to a verified bank account in the customer’s own name. Full transaction history and downloadable statements.'),
 P('<b>Sportsbook.</b> Pre-match and live markets from an odds feed provider: football first (Premier League, NPFL, Champions League, AFCON), then basketball and tennis. Search, favourites and popular bets.'),
 P('<b>Bet slip.</b> Singles, accumulators and system bets; minimum and maximum stakes; potential winnings shown before placing; odds changes shown and confirmed by the customer. Shareable booking codes so customers can share a slip on WhatsApp.'),
 P('<b>Cash out.</b> Full and partial cash out on eligible bets, priced live.'),
 P('<b>Responsible gambling.</b> Deposit, loss and session limits; time-outs; self-exclusion (6 months, 1 year, permanent); reality checks; links to support organisations. Limits can be lowered at once, raised only after 24 hours.'),
 P('<b>Notifications.</b> SMS, email and push for deposits, withdrawals, bet settlements and promotions (marketing only with consent).'),
 P('Back office', H2),
 *bullets(['<b>Trading:</b> event and market list, suspend/unsuspend, price overrides within limits, manual settlement with a second approval, void rules.',
           '<b>Risk:</b> liability per event and market, stake limits per customer, alerts for unusual betting patterns, account restrictions.',
           '<b>Payments:</b> deposit reconciliation against the provider, withdrawal queue with approval thresholds, refunds, daily cash report.',
           '<b>Compliance:</b> identity check results, AML alerts and case notes, self-exclusion register, regulator reports.',
           '<b>Agents:</b> agent accounts, float, commissions and agent-placed bets (phase 2).',
           '<b>Reports:</b> turnover, payouts, gross gaming revenue, active customers, deposits and withdrawals, tax and levy summaries; export to Excel.',
           '<b>Audit log:</b> every staff action recorded with who, what and when; nothing can be deleted.']),
 P('Integrations', H2),
 table([['Service', 'Purpose'],
        ['Odds and results feed', 'Pre-match and live odds, match events and official results for settlement'],
        ['Payment provider', 'Card, bank transfer and USSD deposits; payouts to bank accounts'],
        ['Identity verification', 'BVN / NIN checks, date of birth and name match'],
        ['SMS, email and WhatsApp', 'One-time codes, notifications and support'],
        ['Accounting export', 'Daily summaries to our finance system']],
       [55*mm, 119*mm]),
 P('Compliance and security', H2),
 *bullets(['Meet the conditions of our national and state gaming licences, including regulator reporting and the age limit.',
           'Nigeria Data Protection Act: consent, data minimisation, customer data requests, breach handling.',
           'Anti-money-laundering checks on deposits and withdrawals; suspicious activity reports.',
           'Encryption in transit and at rest, regular penetration testing, no card data stored on our servers.',
           'The platform must keep working during peak matches (target: 20,000 concurrent users, 500 bets per second).']),
 P('Out of scope', H2),
 *bullets(['Native iOS and Android apps (build the backend so they can be added later).', 'Casino, virtual sports and lottery games.',
           'Writing website content and promotional copy.', 'Ongoing maintenance terms, to be agreed separately.']),
 P('What we will provide', H2),
 *bullets(['Logo, colours and brand guidelines.', 'Accounts with the odds feed, payment and identity providers.',
           'Licence documents and the regulator’s reporting requirements.', 'A product owner available for weekly reviews.']),
 P('Timeline and budget', H2),
 P('We would like a first release (sign-up, wallet, football pre-match and live betting, cash out, back office essentials) before the 2027 football season. '
   'Please propose a timeline, phases and cost in your response.'),
 Spacer(1, 10), P(f'{CONTACT}<br/>{TITLE}')]
build('kickvale-developer-brief.pdf', 'Kickvale — Sports Betting Platform: Developer Brief', s)

# 2. Award letter
s = [P(CLIENT, H1), P('Sports Betting Platform', S), Spacer(1, 14), P(DATE), Spacer(1, 8),
     P('PSL Product Studio'), Spacer(1, 12), P(f'<b>Award of contract: Kickvale Sports Betting Platform (reference {REF})</b>'), Spacer(1, 6),
     P('Thank you for your proposal for the Kickvale sports betting platform. We are pleased to confirm that PSL Product Studio’s bid has been accepted.'),
     P('Please proceed to prepare the Statement of Work on the basis of your proposal, covering the public website, customer app, back office and integrations described in our developer brief.'),
     P('Our Head of Product, Adaeze Okonkwo, will be your main contact and will sign the Statement of Work on behalf of Kickvale.'),
     Spacer(1, 6), P('We look forward to working with you.'), Spacer(1, 24), P(f'Yours sincerely,<br/><br/>{CONTACT}<br/>{TITLE}')]
build('kickvale-award-letter.pdf', 'Kickvale award letter', s)

# 3. Signed SOW
s = [P('Statement of Work — Kickvale Sports Betting Platform', H1), P(f'Reference {REF} &middot; {DATE}', S), Spacer(1, 8),
     P('Parties', H2), P(f'{CLIENT} (“the Client”) and PSL Product Studio (“PSL”).'),
     P('Scope', H2),
     *bullets(['Design: public website, customer app and back office concepts, a mobile-first design system using the Client’s brand, presented for approval before development.',
               'Public website with promotions, responsible gambling pages and staff-editable content.',
               'Customer app: sign-up and identity checks, wallet (deposits and withdrawals), sportsbook with pre-match and live football, bet slip, cash out, bet history and responsible gambling tools.',
               'Back office: trading, risk, payments, compliance, customer support, reports and audit log.',
               'Integrations: odds and results feed, payment provider, identity verification, SMS, email and WhatsApp.',
               'Staged rollout, staff training and post-go-live support.']),
     P('Out of scope', H2), *bullets(['Native mobile apps, casino, virtual sports and lottery games, content writing, and ongoing maintenance (to be agreed separately).']),
     P('Client responsibilities', H2), *bullets(['Brand assets, provider accounts, licence documents and regulator reporting requirements; a product owner for weekly reviews.']),
     P('Price, billing and timeline', H2),
     table([['Item', 'Detail'], ['Price', f'&#8358;{price}'], ['Billing', '30% on signing, 50% on staging release, 20% on go-live'], ['Timeline', 'About 12 weeks from signing']],
           [40*mm, 134*mm]),
     P('Timeline extensions caused by delays outside PSL’s control or by added scope may incur additional cost, agreed through a change request.', S),
     P('Acceptance', H2), P('The Client accepts each release in writing within 5 working days of delivery.'),
     Spacer(1, 18),
     table([['Signed for Kickvale Gaming Ltd', 'Signed for PSL Product Studio'],
            [f'{CONTACT}<br/>Head of Product<br/><br/><i>Adaeze Okonkwo</i><br/>Date: {DATE}', f'{PM}<br/>Project Manager<br/><br/><i>Camala Chelsea</i><br/>Date: {DATE}']],
           [87*mm, 87*mm])]
build('kickvale-signed-sow.pdf', 'Kickvale signed Statement of Work', s)

# 4. Kick-off meeting notes
s = [P('Kickvale Sports Betting Platform — kick-off meeting notes', H1),
     P(f'Date: {DATE}, 10:00–11:00 (video call)'), P(f'Attendees: {PM} (PSL, Project Manager); {CONTACT} (Kickvale, Head of Product)'),
     P('Discussion', H2),
     *numbered(['Scope confirmed as in the signed SOW: public website, customer app, back office and integrations. Football first; basketball and tennis after the first release.',
                'Kickvale asked whether virtual football can be added. It is outside the signed scope; PSL will log it as a change request for impact assessment.',
                'Kickvale will share the odds feed and payment provider sandbox accounts, and the regulator’s reporting template.',
                'Weekly status reports will go to Adaeze every Friday by email.']),
     P('Decisions', H2), P('D1. Work starts from the signed SOW baseline; virtual football waits for the change decision.'),
     P('Actions', H2),
     table([['#', 'Action', 'Owner', 'Due'],
            ['A1', 'Share the delivery plan and milestone dates with Kickvale', PM + ' (PSL)', '12 Dec 2026'],
            ['A2', 'Send the first weekly status report to Kickvale', PM + ' (PSL)', '11 Dec 2026'],
            ['A3', 'Send odds feed and payment provider sandbox access and the regulator reporting template', CONTACT + ' (Kickvale)', '16 Dec 2026']],
           [10*mm, 92*mm, 45*mm, 27*mm]),
     Spacer(1, 8), P('Next meeting: 16 December 2026, 10:00.')]
build('kickvale-kickoff-notes.pdf', 'Kickvale kick-off meeting notes', s)
print('ok')
