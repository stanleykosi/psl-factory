"""C09 · Chidi: Questions, read-only (finance-jobs/part-a.md, group C9)."""
from assistant_kit import USERS

USERS['ada'] = ('Ada Okafor', 'Finance Lead')
USERS['bisi'] = ('Bisi Ade', 'Finance')

ASSISTANT = 'chidi'
GROUP = 'C9 · Chidi: Questions'

CHATS = {
    'ada': [('TODAY', [('What is waiting on me?', '4 things'),
                       ('What is overdue?', '2 invoices'),
                       ('What can we invoice now?', 'Ready to prepare'),
                       ('Show invoice PSL-INV-2026-0001', 'Harbourline Fleet Tracker')]),
            ('EARLIER', [('Approve the Harbourline invoice', 'Harbourline Fleet Tracker'),
                         ('Who should we chase first?', 'Overdue invoices')])],
    'bisi': [('TODAY', [('What did Harbourline pay this month?', 'Harbourline Fleet Tracker'),
                        ('What is waiting on me?', '3 things'),
                        ('Show invoice PSL-INV-2026-0099', 'Not found')]),
             ('EARLIER', [('Prepare the Harbourline invoice', 'Harbourline Fleet Tracker'),
                          ('Record a payment', 'Ngozi Clinics booking pilot')])],
}

JOBS = [
    dict(
        id='C09-1-waiting', title='What’s waiting on me', user='ada',
        chat='What is waiting on me?', project=None, tag=None,
        turns=[
            ('you', 'What’s waiting on me?'),
            ('ai', [
                ('p', 'Four things, as of <b>Mon 19 Apr, 09:10</b>, across 5 projects:'),
                ('table', ['WHAT', 'PROJECT', 'AMOUNT', 'YOUR NEXT STEP'], [
                    ['Draft invoice · Pilot running', 'Ngozi Clinics booking pilot', '₦4,800,000', 'Approve it'],
                    ['Ready to prepare · Designs approved', 'Lendora Planning portal', '₦3,150,000', 'Prepare it, or ask me to'],
                    ['Overdue 10 days · Counts live', 'Ibadan Dairies stock app', '₦6,200,000', 'Follow up'],
                    ['Overdue 3 days · Pilot live', 'Harbourline Fleet Tracker', '₦11,440,000', 'Follow up'],
                ]),
                ('p', 'Only the first needs your approval. Want me to draft reminders for the two overdue ones? You would check and send them.'),
                ('replies', ['Draft reminders', 'Open the Ngozi Clinics draft']),
                ('note', 'Read-only. From Finance’s invoices, updated Mon 19 Apr, 09:10.'),
            ]),
        ]),
    dict(
        id='C09-2-overdue', title='What’s overdue and since when', user='ada',
        chat='What is overdue?', project=None, tag=None,
        turns=[
            ('you', 'What’s overdue, and since when?'),
            ('ai', [
                ('p', 'Two invoices, <b>₦17,640,000</b> in all, as of <b>Mon 19 Apr, 09:10</b>:'),
                ('table', ['INVOICE', 'STILL OWED', 'OVERDUE SINCE'], [
                    ['Ibadan Dairies stock app · Counts live<br>Due Fri 9 Apr', '₦6,200,000', 'Sat 10 Apr<br>10 days'],
                    ['Harbourline Fleet Tracker · Pilot live<br>PSL-INV-2027-0001 · Due Fri 16 Apr', '₦11,440,000', 'Sat 17 Apr<br>3 days'],
                ]),
                ('p', 'Finance was alerted the morning after each was due. Neither has a payment recorded and no reminder has gone out.'),
                ('replies', ['Draft reminders', 'Who should we chase first?']),
                ('note', 'Read-only. From Finance’s invoices, updated Mon 19 Apr, 09:10. Due dates are each milestone’s planned end, or the day it was sent if later.'),
            ]),
        ]),
    dict(
        id='C09-3-paid-month', title='What a client paid this month', user='bisi',
        chat='What did Harbourline pay this month?', project='Harbourline Fleet Tracker', tag=None,
        turns=[
            ('you', 'What did Harbourline pay this month?'),
            ('ai', [
                ('p', 'One payment in April, as of <b>Tue 20 Apr, 11:00</b>:'),
                ('table', ['DATE', 'AMOUNT', 'HOW', 'REFERENCE', 'RECORDED BY'], [
                    ['Tue 20 Apr 2027', '₦11,440,000', 'Bank transfer', 'TRF-0420-558213', 'Ada Okafor · 10:42'],
                ]),
                ('p', 'It paid <b>PSL-INV-2027-0001</b>, Pilot live, in full. Nothing is still owed on it. '
                      'The only other Harbourline payment was ₦8,580,000 for Contract signed, on 19 Dec 2026.'),
                ('p', 'Total this month: <b>₦11,440,000</b>. The last stage, Full rollout (₦8,580,000), isn’t ready to invoice yet.'),
                ('note', 'Read-only. These are payments Finance has recorded, from Finance’s invoices, updated Tue 20 Apr, 10:42.'),
            ]),
        ]),
    dict(
        id='C09-4-ready', title='Which milestones are ready to invoice', user='ada',
        chat='What can we invoice now?', project=None, tag=None,
        turns=[
            ('you', 'Which milestones are ready to invoice?'),
            ('ai', [
                ('p', 'One is ready, and one draft is waiting for you, as of <b>Mon 19 Apr, 09:10</b>:'),
                ('table', ['MILESTONE', 'PROJECT', 'AMOUNT', 'STATE'], [
                    ['Designs approved', 'Lendora Planning portal', '₦3,150,000', 'Ready to prepare · completed by the PM'],
                    ['Pilot running', 'Ngozi Clinics booking pilot', '₦4,800,000', 'Draft · waiting for your approval'],
                ]),
                ('p', 'Coming up: <b>Rollout complete</b> on Harbourline Fleet Tracker is planned to end <b>Fri 21 May</b>. When Camala completes it, the Full rollout invoice (₦8,580,000) is ready to prepare.'),
                ('replies', ['Prepare the Lendora invoice', 'Open the Ngozi Clinics draft']),
                ('note', 'Read-only. Milestones that bill nothing never reach Finance, so they aren’t listed. From Finance’s invoices and the plans, updated Mon 19 Apr, 09:10.'),
            ]),
        ]),
    dict(
        id='C09-5-show-invoice', title='Show an invoice', user='ada',
        chat='Show invoice PSL-INV-2026-0001', project='Harbourline Fleet Tracker', tag=('ok', 'PAID'),
        turns=[
            ('you', 'Show me invoice PSL-INV-2026-0001.'),
            ('ai', [
                ('p', 'Here it is. It’s Harbourline’s first invoice, and it’s paid.'),
                ('box', dict(icon='doc', k='INVOICE · PAID IN FULL', title='PSL-INV-2026-0001',
                             lines=[('Client', 'Harbourline Fresh Foods Ltd · Harbourline Fleet Tracker'),
                                    ('What it’s for', 'Contract signed · 30% of the fee'),
                                    ('Amount', '₦8,580,000 · Tax: not applied'),
                                    ('Sent', 'Mon 14 Dec 2026 · by email to Adaora Nwosu'),
                                    ('Due', 'Mon 14 Dec 2026. The milestone was planned for Mon 7 Dec, and it was sent later, so it was due the day it was sent'),
                                    ('Paid', '₦8,580,000 on 19 Dec 2026 · recorded by Finance'),
                                    ('Approved by', 'Ada Okafor, Finance Lead')],
                             buttons=[('sec', 'Open the invoice'), ('link', 'Download PDF')])),
                ('note', 'Read-only. From Finance’s invoices. Nothing was changed.'),
            ]),
        ]),
    dict(
        id='C09-91-wrong', title='Something went wrong: two cases', user='bisi',
        chat='Show invoice PSL-INV-2026-0099', project=None, tag=None,
        turns=[
            ('you', 'Show me invoice PSL-INV-2026-0099.'),
            ('ai', [
                ('p', 'I can’t find an invoice with that number.'),
                ('stop', 'Numbers are only given when an invoice is issued, so a draft has none. I’d rather say so than guess. '
                         'The closest I have is <b>PSL-INV-2026-0001</b>, Harbourline’s Contract signed invoice.'),
                ('replies', ['Show PSL-INV-2026-0001', 'Search by client instead']),
            ]),
            ('you', 'Never mind. What did Harbourline pay this month?'),
            ('ai', [
                ('p', 'I can’t reach QuickBooks right now, so I can’t check it for payments that haven’t been recorded yet.'),
                ('wait', 'I can still show what Finance has <b>recorded</b>, as of <b>Tue 20 Apr, 10:42</b>. Anything in QuickBooks that nobody has recorded won’t appear.'),
                ('table', ['DATE', 'AMOUNT', 'HOW', 'RECORDED BY'], [
                    ['Tue 20 Apr 2027', '₦11,440,000', 'Bank transfer', 'Ada Okafor · 10:42'],
                ]),
                ('p', 'This may be incomplete. Shall I try QuickBooks again in a few minutes?'),
                ('replies', ['Try again', 'Not now']),
            ]),
        ]),
]
