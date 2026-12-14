"""C02 · Chidi: Receivables and collections (finance-jobs/part-a.md, group C2)."""
from assistant_kit import USERS

USERS['ada'] = ('Ada Okafor', 'Finance Lead')
USERS['bisi'] = ('Bisi Ade', 'Finance')

ASSISTANT = 'chidi'
GROUP = 'C2 · Chidi: Receivables and collections'

CHATS = {
    'ada': [('TODAY', [('Who should we chase first?', 'Overdue invoices'),
                       ('Remind Harbourline', 'Harbourline Fleet Tracker'),
                       ('Harbourline paid Pilot live', 'Harbourline Fleet Tracker')]),
            ('EARLIER', [('Approve the Harbourline invoice', 'Harbourline Fleet Tracker'),
                         ('What is overdue?', '2 invoices')])],
    'bisi': [('TODAY', [('Harbourline part payment', 'Harbourline Fleet Tracker'),
                        ('Ibadan Dairies say it is wrong', 'Ibadan Dairies stock app'),
                        ('What is waiting on me?', '3 things')]),
             ('EARLIER', [('Prepare the Harbourline invoice', 'Harbourline Fleet Tracker'),
                          ('Record a payment', 'Ngozi Clinics booking pilot')])],
}

CHATS['camala'] = [('TODAY', [('Mark Pilot live as paid', 'Harbourline Fleet Tracker'),
                              ('Is Pilot live invoiced?', 'Harbourline Fleet Tracker')]),
                   ('EARLIER', [('Complete Pilot live', 'Harbourline Fleet Tracker')])]

PROJECT = 'Harbourline Fleet Tracker'
ADVICE = ('Harbourline-payment-advice-20-Apr.pdf', 'PDF · 96 KB')

JOBS = [
    dict(
        id='C02-1-paid', title='Record a payment in full', user='ada',
        chat='Harbourline paid Pilot live', project=PROJECT, tag=('ok', 'PAID IN FULL'),
        turns=[
            ('you', 'Harbourline paid Pilot live. Here’s their payment advice.', [ADVICE]),
            ('ai', [
                ('steps', [('Find the invoice', 'PSL-INV-2027-0001 · Pilot live · ₦11,440,000 · due Fri 16 Apr'),
                           ('Read the payment advice', '₦11,440,000 · Tue 20 Apr 2027'),
                           ('Look in QuickBooks', 'A matching ₦11,440,000 on 20 Apr')]),
                ('p', 'QuickBooks shows the money, but only you can record it as paid. How was it paid, and what is the bank reference as it appears on our statement?'),
                ('replies', ['Bank transfer', 'Cheque', 'Other']),
            ]),
            ('you', 'Bank transfer. TRF-0420-558213.'),
            ('ai', [
                ('card', dict(title='Record a payment', k='CHECK IT, THEN RECORD', rows=[
                    ('Invoice', 'PSL-INV-2027-0001 · Pilot live · ₦11,440,000', 'THE INVOICE'),
                    ('Amount received', '₦11,440,000', 'PAYMENT ADVICE',
                     'The advice and QuickBooks agree. The invoice was ₦11,440,000, so this is Paid in full. Less than that would be Part-paid.'),
                    ('Date received', 'Tue 20 Apr 2027', 'PAYMENT ADVICE'),
                    ('How it was paid', 'Bank transfer', 'FROM YOU'),
                    ('Bank reference', 'TRF-0420-558213', 'FROM YOU'),
                    ('Client’s payment advice', 'Harbourline-payment-advice-20-Apr.pdf', 'YOUR UPLOAD',
                     'Optional outside proof from Harbourline. Not needed to mark it paid.'),
                    ('Result', 'Paid in full · ₦0 still owed', 'CALCULATED'),
                ], buttons=[('ok', 'Record as paid in full'), ('sec', 'Change something')],
                    note='Records Ada Okafor and the time. The invoice reads Paid in full. Nothing is sent to Harbourline.')),
            ]),
            ('sys', 'YOU PRESSED RECORD AS PAID IN FULL · 10:42'),
            ('ai', [
                ('done', '<b>Recorded.</b> PSL-INV-2027-0001 is paid in full. ₦11,440,000, bank transfer, Tue 20 Apr.', 'Open the invoice'),
                ('p', 'Harbourline’s Money tab now shows Pilot live as Paid. The last stage, Full rollout (₦8,580,000), is ready to prepare when Camala completes Rollout complete, planned for Fri 21 May.'),
            ]),
        ]),
    dict(
        id='C02-2-part-paid', title='Record a part payment', user='bisi',
        chat='Harbourline part payment', project=PROJECT, tag=('wait', 'PART-PAID · BALANCE OVERDUE'),
        turns=[
            ('you', 'Harbourline sent ₦5,000,000 today, by bank transfer. Reference TRF-0420-558213.'),
            ('ai', [
                ('steps', [('Find the invoice', 'PSL-INV-2027-0001 · ₦11,440,000 · overdue 4 days'),
                           ('Check earlier payments', 'None recorded'),
                           ('Look in QuickBooks', '₦5,000,000 on 20 Apr')]),
                ('p', 'That is less than the invoice, so it will read <b>Part-paid</b>. The rest stays owed and stays red because it is past due. Here is the record.'),
                ('card', dict(title='Record a payment', k='CHECK IT, THEN RECORD', rows=[
                    ('Invoice', 'PSL-INV-2027-0001 · Pilot live · ₦11,440,000', 'THE INVOICE'),
                    ('Amount received', '₦5,000,000', 'FROM YOU'),
                    ('Date received', 'Tue 20 Apr 2027', 'QUICKBOOKS', 'QuickBooks shows ₦5,000,000 landing on 20 Apr.'),
                    ('How it was paid', 'Bank transfer', 'FROM YOU'),
                    ('Bank reference', 'TRF-0420-558213', 'FROM YOU'),
                    ('Received so far', '₦5,000,000 · 1 payment', 'CALCULATED'),
                    ('Still owed', '₦6,440,000 · overdue 4 days', 'CALCULATED',
                     'Due Fri 16 Apr. ₦11,440,000 less ₦5,000,000. The balance stays red until it is paid.'),
                ], buttons=[('pri', 'Record the part payment'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. The invoice stays open until the payments add up to ₦11,440,000.')),
            ]),
            ('sys', 'YOU PRESSED RECORD THE PART PAYMENT · 10:42'),
            ('ai', [
                ('done', '<b>Recorded.</b> Part-paid. ₦6,440,000 is still owed.', 'Open the invoice'),
                ('p', 'Record another payment when the next one arrives. Shall I draft a reminder to Adaora Nwosu for the balance?'),
                ('replies', ['Draft a reminder', 'Not now']),
            ]),
        ]),
    dict(
        id='C02-3-priorities', title='Prepare the follow-up list for management', user='ada',
        chat='Who should we chase first?', project=None, tag=('wait', 'FOR MANAGEMENT'),
        turns=[
            ('you', 'Who should we chase first?'),
            ('ai', [
                ('steps', [('Read the open invoices', '9 invoices · 2 overdue'),
                           ('Check payments and reminders', 'No payments · no reminders sent'),
                           ('Order them', 'Oldest first, then the largest')]),
                ('p', 'Two invoices are overdue, ₦17,640,000 in all. This order is my suggestion. You decide.'),
                ('table', ['ORDER', 'CLIENT', 'STILL OWED', 'OVERDUE', 'REMINDERS'], [
                    ['1', 'Ibadan Dairies · Counts live', '₦6,200,000', '10 days', 'None'],
                    ['2', 'Harbourline · Pilot live', '₦11,440,000', '3 days', 'None'],
                ]),
                ('p', 'Who from Finance should follow each one up?'),
                ('replies', ['Bisi Ade for both', 'I’ll take Harbourline']),
            ]),
            ('you', 'I’ll take Harbourline. Bisi takes Ibadan.'),
            ('ai', [
                ('card', dict(title='Follow-up list', k='CHECK IT, THEN SAVE', rows=[
                    ('1 · Ibadan Dairies', '₦6,200,000 · overdue 10 days · follow-up: Bisi Ade', 'FROM YOU',
                     'Oldest overdue invoice. Due Fri 9 Apr, sent 7 Apr.'),
                    ('2 · Harbourline', '₦11,440,000 · overdue 3 days · follow-up: Ada Okafor', 'FROM YOU',
                     'Due Fri 16 Apr, sent 15 Apr. Adaora Nwosu is the contact.'),
                    ('Decides the order', 'Management. Who exactly: PSL to confirm', 'PSL TO CONFIRM'),
                ], buttons=[('pri', 'Save for management'), ('sec', 'Change something')],
                    note='Records Ada Okafor and the time. Sends nothing to any client.')),
            ]),
            ('sys', 'YOU PRESSED SAVE FOR MANAGEMENT · 09:55'),
            ('ai', [
                ('done', '<b>Saved.</b> The list is with management for their decision. Follow-ups are assigned.', 'Open the list'),
                ('p', 'Shall I draft a reminder for each one? You check and send them.'),
                ('replies', ['Draft both', 'Not now']),
            ]),
        ]),
    dict(
        id='C02-4-reminder', title='Draft a payment reminder', user='ada',
        chat='Remind Harbourline', project=PROJECT, tag=('ok', 'SENT'),
        turns=[
            ('you', 'Draft a reminder to Harbourline.'),
            ('ai', [
                ('steps', [('Find the invoice', 'PSL-INV-2027-0001 · ₦11,440,000 · overdue 3 days'),
                           ('Check reminders', 'None sent'),
                           ('Draft the note', 'To Adaora Nwosu, copy Camala Chelsea')]),
                ('p', 'Here is a first draft. It sends nothing. Tell me if you want it softer or firmer.'),
            ]),
            ('you', 'Softer. They’ve been good payers so far.'),
            ('ai', [
                ('card', dict(title='Payment reminder', k='CHECK IT, THEN SEND', rows=[
                    ('To', 'Adaora Nwosu, Operations Director', 'THE SIGNED SOW'),
                    ('Copy', 'Camala Chelsea, PM', 'CHIDI'),
                    ('Subject', 'A reminder: invoice PSL-INV-2027-0001 for Pilot live', 'CHIDI'),
                    ('Note', 'Dear Adaora, a gentle reminder that invoice PSL-INV-2027-0001 for ₦11,440,000 was due on Friday 16 April. '
                             'If you have already paid, please send us the payment reference so we can match it. If anything is holding it up, reply and we will help.',
                     'CHIDI',
                     'Softer, as you asked. Harbourline paid the Contract signed invoice in full on 19 Dec.'),
                    ('Attached', 'PSL-INV-2027-0001.pdf', 'THE INVOICE'),
                    ('Reminders sent so far', 'None', 'THE INVOICE'),
                ], buttons=[('pri', 'Send reminder'), ('sec', 'Edit'), ('link', 'Not now')],
                    note='Nothing is sent until you press Send. Records Ada Okafor, the time and who it went to.')),
            ]),
            ('sys', 'YOU PRESSED SEND REMINDER · 11:02'),
            ('ai', [
                ('done', '<b>Sent.</b> The reminder went to Adaora Nwosu. It is recorded as reminder 1.', 'Open the invoice'),
                ('p', 'I’ll check it was delivered. If there is no reply in 7 days I’ll draft a second one for you to check.'),
            ]),
        ]),
    dict(
        id='C02-5-dispute', title='Record a client dispute or collection note', user='bisi',
        chat='Ibadan Dairies say it is wrong', project='Ibadan Dairies stock app', tag=('wait', 'OVERDUE · 10 DAYS'),
        turns=[
            ('you', 'Ibadan Dairies called. They say the Counts live invoice is wrong.'),
            ('ai', [
                ('steps', [('Find the invoice', 'Counts live · ₦6,200,000 · due Fri 9 Apr'),
                           ('Check its state', 'Sent 7 Apr · overdue 10 days · nothing received')]),
                ('p', 'I’ll add a note. First, what did they say is wrong, and who said it?'),
            ]),
            ('you', 'Their accounts officer said the amount doesn’t match their purchase order. I haven’t seen anything in writing.'),
            ('ai', [
                ('p', 'Noted. I won’t change the invoice or what is owed. A credit note or a changed amount needs PSL’s rules, and those are <b>PSL to confirm</b>.'),
                ('card', dict(title='Collection note', k='CHECK IT, THEN RECORD', rows=[
                    ('Invoice', 'Ibadan Dairies stock app · Counts live · ₦6,200,000', 'THE INVOICE'),
                    ('What they said', 'The amount doesn’t match their purchase order', 'FROM YOU'),
                    ('Said by', 'Their accounts officer, by phone (name: [CLIENT TO CONFIRM])', 'FROM YOU'),
                    ('Date', 'Mon 19 Apr 2027', 'FROM YOU'),
                    ('In writing', 'No. The client’s email can be added later', 'FROM YOU'),
                    ('What happens next', 'Ask them for their purchase order. The invoice stays overdue and owed in full.', 'CHIDI'),
                ], buttons=[('pri', 'Record the note'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. A note only: it doesn’t change what is owed or stop the invoice being overdue.')),
            ]),
            ('sys', 'YOU PRESSED RECORD THE NOTE · 14:20'),
            ('ai', [
                ('done', '<b>Recorded.</b> The note is on the invoice and in the follow-up list.', 'Open the invoice'),
                ('p', 'Shall I draft a message asking Ibadan Dairies for their purchase order? You check and send it.'),
                ('replies', ['Draft it', 'Not now']),
            ]),
        ]),
    dict(
        id='C02-91-cant', title='Can’t: the PM asks to mark an invoice paid', user='camala',
        chat='Mark Pilot live as paid', project=PROJECT, tag=None,
        turns=[
            ('you', 'Mark Pilot live as paid on Harbourline. Adaora said she paid.'),
            ('ai', [
                ('p', 'You can’t record payments. <b>Ada Okafor</b> or <b>Bisi Ade</b>, Finance, do.'),
                ('box', dict(icon='lock', k='RECORD A PAYMENT · NOT YOURS TO DO', title='Pilot live · ₦11,440,000',
                             lines=[('', 'Due Fri 16 Apr · nothing recorded yet'),
                                    ('', '<span class="tag t-wait">WAITING ON FINANCE</span>')],
                             buttons=[('sec', 'Let Finance know'), ('link', 'Open the Money tab')])),
                ('p', 'Shall I tell them Adaora says she paid? It sends an internal reminder only.'),
            ]),
            ('you', 'What has Ibadan Dairies paid us?'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you the Money tab for Harbourline, the project you manage. Want that?'),
                ('replies', ['Harbourline’s Money tab']),
            ]),
        ]),
]
