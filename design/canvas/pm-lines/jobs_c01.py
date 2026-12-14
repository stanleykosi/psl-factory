"""C01 · Chidi: Invoicing (finance-jobs/part-a.md, group C1)."""
from assistant_kit import USERS

USERS['ada'] = ('Ada Okafor', 'Finance Lead')
USERS['bisi'] = ('Bisi Ade', 'Finance')

ASSISTANT = 'chidi'
GROUP = 'C1 · Chidi: Invoicing'

CHATS = {
    'ada': [('TODAY', [('Approve the Harbourline invoice', 'Harbourline Fleet Tracker'),
                       ('Send the Harbourline invoice', 'Harbourline Fleet Tracker'),
                       ('Correct the Harbourline invoice', 'Harbourline Fleet Tracker'),
                       ('Harbourline progress for April', 'Harbourline Fleet Tracker'),
                       ('Which clients are not billed?', 'Billing coverage')]),
            ('EARLIER', [('Lendora invoice', 'Lendora Planning portal'),
                         ('What is overdue?', '2 invoices')])],
    'bisi': [('TODAY', [('Prepare the Harbourline invoice', 'Harbourline Fleet Tracker'),
                        ('I sent the Ibadan invoice myself', 'Ibadan Dairies stock app'),
                        ('Approve the Harbourline invoice', 'Harbourline Fleet Tracker'),
                        ('What is waiting on me?', '3 things')]),
             ('EARLIER', [('Lagos Clinics invoice', 'Lagos Clinics booking'),
                          ('Record a payment', 'Ngozi Clinics booking pilot')])],
}

PROJECT = 'Harbourline Fleet Tracker'

JOBS = [
    dict(
        id='C01-1-prepare', title='Prepare the invoice for a completed milestone', user='bisi',
        chat='Prepare the Harbourline invoice', project=PROJECT, tag=('wait', 'WAITING ON ADA OKAFOR'),
        turns=[
            ('sys', 'FINANCE ALERTED · WED 14 APR, 11:20 · CAMALA CHELSEA COMPLETED PILOT LIVE'),
            ('you', 'Camala completed Pilot live. Please prepare the invoice.'),
            ('ai', [
                ('steps', [('Find the milestone', 'Pilot live · completed 14 Apr, 11:20 by Camala Chelsea'),
                           ('Check the signed SOW', 'Harbourline Fresh Foods Ltd · ₦28,600,000'),
                           ('Check the billing stage', 'Pilot live · 40% of the fee'),
                           ('Work out the amount', '40% of ₦28,600,000'),
                           ('Work out the due date', 'Pilot live planned end · Fri 16 Apr')]),
                ('p', 'It’s all filled in except one thing. PSL’s bank details for client payments aren’t set yet. '
                      'Shall I leave the payment instructions as <b>PSL to confirm</b>?'),
                ('replies', ['Yes, leave it', 'Wait until PSL sets them']),
            ]),
            ('you', 'Yes, leave it.'),
            ('ai', [
                ('p', 'Here’s the draft. Check it, then send it to Ada to approve.'),
                ('card', dict(title='Invoice for Pilot live', k='CHECK IT, THEN SEND FOR APPROVAL', rows=[
                    ('Client', 'Harbourline Fresh Foods Ltd', 'THE SIGNED SOW'),
                    ('Contact', 'Adaora Nwosu, Operations Director', 'THE SIGNED SOW',
                     'The signed SOW names Adaora Nwosu for invoices and notices.'),
                    ('Stage', 'Pilot live · 40% of the fee', 'BILLING RECORD',
                     'The billing record was made when Harbourline signed the SOW. This is the second of three stages.'),
                    ('Milestone', 'Pilot live · completed Wed 14 Apr 2027 by Camala Chelsea, PM', 'THE PLAN',
                     'Proof: Adaora Nwosu’s pilot sign-off email, attached to the milestone by Camala.'),
                    ('Line on the invoice', 'Harbourline Fleet Tracker: Pilot live, 40% of the fee under the signed SOW HFF-SOW-2026-014', 'THE SIGNED SOW'),
                    ('Amount', '₦11,440,000', 'THE SIGNED SOW',
                     '40% of the signed SOW’s ₦28,600,000.'),
                    ('Tax', 'Tax: not applied', 'PSL RULE'),
                    ('Due date', 'Fri 16 Apr 2027, or the day it’s sent if that’s later', 'THE PLAN',
                     'Pilot live is planned to end Fri 16 Apr 2027. Sent after that, it’s due the day it’s sent. There is no payment window.'),
                    ('Invoice number', 'Given when Ada approves', 'PSL RULE'),
                    ('Payment instructions', 'PSL to confirm', 'FROM YOU',
                     'PSL’s bank details aren’t set yet. You chose to leave them as PSL to confirm.'),
                ], buttons=[('pri', 'Send to Ada to approve'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Gives no number and sends nothing to Harbourline. Ada Okafor, Finance Lead, approves next.')),
            ]),
            ('sys', 'YOU PRESSED SEND TO ADA TO APPROVE · 14:42'),
            ('ai', [
                ('done', '<b>Prepared.</b> The Pilot live invoice for Harbourline is waiting for Ada Okafor to approve.', 'Open the invoice'),
                ('p', 'I’ve told Ada. Nothing goes to Harbourline until she approves it and one of you sends it.'),
            ]),
        ]),
    dict(
        id='C01-2-approve', title='Approve an invoice', user='ada',
        chat='Approve the Harbourline invoice', project=PROJECT, tag=('ok', 'APPROVED'),
        turns=[
            ('you', 'What’s waiting for my approval?'),
            ('ai', [
                ('p', 'One invoice. Bisi Ade prepared it at 14:42 and didn’t change anything from my draft.'),
                ('card', dict(title='Invoice for Pilot live', k='CHECK IT, THEN DECIDE', rows=[
                    ('Client', 'Harbourline Fresh Foods Ltd · Adaora Nwosu', 'THE SIGNED SOW'),
                    ('What it’s for', 'Pilot live · 40% of the fee', 'BILLING RECORD'),
                    ('Amount', '₦11,440,000', 'THE SIGNED SOW', '40% of the signed SOW’s ₦28,600,000.'),
                    ('Tax', 'Tax: not applied', 'PSL RULE'),
                    ('Due date', 'Fri 16 Apr 2027, or the day it’s sent if later', 'THE PLAN'),
                    ('Contract so far', 'Invoiced ₦8,580,000 · this invoice ₦11,440,000 · left to invoice ₦8,580,000', 'THE BILLING RECORD'),
                    ('Payment instructions', 'PSL to confirm', 'PSL TO CONFIRM'),
                    ('Number', 'The next in PSL’s order: PSL-INV-2027-0001', 'PSL RULE',
                     'The number is given only when you approve, and is never used twice.'),
                ], buttons=[('ok', 'Approve invoice'), ('ret', 'Send back to Bisi')],
                    note='Records Ada Okafor and the time and gives the invoice its number. You can approve it even if you prepared it yourself.')),
                ('note', 'I show you what’s there. The decision is yours.'),
            ]),
            ('sys', 'YOU PRESSED APPROVE INVOICE · 15:10'),
            ('ai', [
                ('done', '<b>Approved.</b> The invoice is <b>PSL-INV-2027-0001</b>, ₦11,440,000, due Fri 16 Apr.', 'Open the invoice'),
                ('p', 'It’s ready to send. Want me to draft the email to Adaora Nwosu?'),
                ('replies', ['Draft the email', 'Not now']),
            ]),
        ]),
    dict(
        id='C01-3-send', title='Send the invoice from PSL Factory', user='ada',
        chat='Send the Harbourline invoice', project=PROJECT, tag=('wait', 'DUE FRI 16 APR'),
        turns=[
            ('you', 'Send the Harbourline invoice to Adaora.'),
            ('ai', [
                ('steps', [('Check the invoice is approved', 'PSL-INV-2027-0001 · approved by you, Wed 14 Apr'),
                           ('Check email sending', 'Ready'),
                           ('Draft the email to Adaora Nwosu', 'Subject and short note'),
                           ('Attach the PDF', 'PSL-INV-2027-0001.pdf · 2 pages')]),
                ('p', 'I’d copy Camala Chelsea, the project’s PM. Is that right?'),
                ('replies', ['Yes, copy Camala', 'No copy']),
            ]),
            ('you', 'Yes, copy Camala.'),
            ('ai', [
                ('card', dict(title='Send PSL-INV-2027-0001', k='CHECK IT, THEN SEND', rows=[
                    ('To', 'Adaora Nwosu, Operations Director', 'THE SIGNED SOW'),
                    ('Copy', 'Camala Chelsea, PM', 'FROM YOU'),
                    ('Subject', 'Invoice PSL-INV-2027-0001 · Harbourline Fleet Tracker · Pilot live', 'CHIDI'),
                    ('Note', 'Dear Adaora, please find attached invoice PSL-INV-2027-0001 for ₦11,440,000, the Pilot live stage of Harbourline Fleet Tracker.', 'CHIDI',
                     'Full note: “It is due on Friday 16 April 2027. Please tell me if anything on it needs correcting.” You can edit it before you send.'),
                    ('Attached', 'PSL-INV-2027-0001.pdf', 'THE INVOICE'),
                    ('Due', 'Fri 16 Apr 2027', 'THE PLAN', 'Pilot live’s planned end. Sent today, Thu 15 Apr, it keeps that date.'),
                ], buttons=[('pri', 'Send from PSL Factory'), ('sec', 'I sent it myself'), ('link', 'Download PDF')],
                    note='Emails Adaora Nwosu with the PDF and records Ada Okafor, the time and who it went to.')),
            ]),
            ('sys', 'YOU PRESSED SEND FROM PSL FACTORY · THU 15 APR, 09:32'),
            ('ai', [
                ('done', '<b>Sent.</b> PSL-INV-2027-0001 went to Adaora Nwosu. It reads Sent · due Fri 16 Apr.', 'Open the invoice'),
                ('p', 'If it isn’t marked paid by then, it turns red on Sat 17 Apr and I alert you and Bisi once. '
                      'I won’t send any reminder myself.'),
            ]),
        ]),
    dict(
        id='C01-4-sent-myself', title='Record that you sent it yourself', user='bisi',
        chat='I sent the Ibadan invoice myself', project='Ibadan Dairies stock app', tag=('wait', 'SENT · DUE FRI 23 APR'),
        turns=[
            ('you', 'I sent the Ibadan Dairies invoice myself, from my own email.'),
            ('ai', [
                ('steps', [('Find the invoice', 'Ibadan Dairies stock app · Staff trained · ₦2,100,000'),
                           ('Check it’s approved', 'Approved by Ada Okafor'),
                           ('Check email sending from here', 'Not set up yet')]),
                ('p', 'Understood. That’s fine, nothing is sent from here. Who did you send it to?'),
                ('replies', ['Their accounts team', 'Someone else']),
            ]),
            ('you', 'Their accounts team, by email. Friday 16 April, about 11.'),
            ('ai', [
                ('p', 'The signed SOW doesn’t name an invoice contact for Ibadan Dairies yet, so I’ve noted that as <b>[CLIENT TO CONFIRM]</b>.'),
                ('card', dict(title='Invoice sent', k='CHECK IT, THEN RECORD', rows=[
                    ('Invoice', 'Ibadan Dairies stock app · Staff trained · ₦2,100,000', 'THE INVOICE'),
                    ('How it went', 'By email, from your own mailbox', 'FROM YOU'),
                    ('Sent to', 'Ibadan Dairies accounts team', 'FROM YOU',
                     'You said “their accounts team, by email”. The signed SOW names no invoice contact yet: [CLIENT TO CONFIRM].'),
                    ('Sent on', 'Fri 16 Apr 2027, 11:00', 'FROM YOU'),
                    ('Due', 'Fri 23 Apr 2027', 'THE PLAN', 'Staff trained’s planned end. Sent before it, the due date stays Fri 23 Apr.'),
                ], buttons=[('pri', 'Record as sent'), ('sec', 'Change something')],
                    note='Records Bisi Ade, how it went, to whom and when. Nothing goes to Ibadan Dairies from here.')),
            ]),
            ('sys', 'YOU PRESSED RECORD AS SENT · 11:12'),
            ('ai', [
                ('done', '<b>Recorded.</b> The invoice reads Sent · due Fri 23 Apr.', 'Open the invoice'),
                ('p', 'Download PDF is always there if you need to send it again. A re-send is a copy of the same invoice with the same number.'),
            ]),
        ]),
    dict(
        id='C01-5-correct', title='Correct a sent invoice', user='ada',
        chat='Correct the Harbourline invoice', project=PROJECT, tag=('work', 'WORKING'),
        turns=[
            ('you', 'Harbourline’s finance team want their purchase order number on the invoice. Correct PSL-INV-2027-0001. Here’s Adaora’s email.',
             [('Adaora-PO-request-19-Apr.pdf', 'PDF · 1 page')]),
            ('ai', [
                ('steps', [('Find the invoice', 'PSL-INV-2027-0001 · Pilot live · sent Thu 15 Apr'),
                           ('Check it isn’t paid', 'Nothing recorded as received · overdue 3 days'),
                           ('Read the email', 'Asks for PO number HFF/PO/0417 (sample)')]),
                ('p', 'A correction voids the old invoice and prepares a replacement that names it. '
                      'The ₦11,440,000 still owed carries over. Check it.'),
                ('card', dict(title='Correct PSL-INV-2027-0001', k='NOTHING CHANGES UNTIL YOU APPROVE', rows=[
                    ('Invoice', 'PSL-INV-2027-0001 · Pilot live · ₦11,440,000 · sent 15 Apr', 'THE INVOICE'),
                    ('Reason', 'Harbourline’s finance team asked for their purchase order number on the invoice. Adaora Nwosu emailed on Mon 19 Apr.', 'YOUR UPLOAD',
                     'Required, and kept with the voided invoice and the replacement. From Adaora’s email.'),
                    ('Old invoice', 'Voided. It stays in history with your reason, who approved and when.', 'PSL RULE'),
                    ('Replacement', 'PSL-INV-2027-0002 · replaces PSL-INV-2027-0001 · number given when approved', 'PSL RULE',
                     'Same stage and same amount, with the PO number added.'),
                    ('Still owed', '₦11,440,000 carries over to the replacement', 'THE INVOICE',
                     'Voiding doesn’t clear what Harbourline owes.'),
                    ('Who approves the void', 'You, Ada Okafor, Finance Lead', 'PSL RULE',
                     'You may approve it even though you are the one asking for it.'),
                ], buttons=[('pri', 'Approve void and prepare replacement'), ('sec', 'Change something')],
                    note='Records Ada Okafor, the time and your reason. Nothing goes to Harbourline until the replacement is sent.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE VOID AND PREPARE REPLACEMENT · MON 19 APR, 10:05'),
            ('ai', [
                ('done', '<b>Voided.</b> PSL-INV-2027-0001 stays in history. I’m preparing the replacement now.', 'Open the invoice'),
                ('p', 'It comes back to you to approve and send. Until then Harbourline sees nothing new.'),
            ]),
            ('you', 'What if it had already been paid?'),
            ('ai', [
                ('p', 'Then I couldn’t correct it here. Voiding a paid invoice is <b>PSL to confirm</b>, and the option isn’t offered on a paid invoice.'),
            ]),
        ]),
    dict(
        id='C01-6-progress', title='Gather project progress for a Finance review', user='ada',
        chat='Harbourline progress for April', project=PROJECT, tag=('wait', 'WAITING ON CAMALA CHELSEA'),
        turns=[
            ('you', 'Get Harbourline’s progress for the April review.'),
            ('ai', [
                ('steps', [('Read the signed SOW', '₦28,600,000 · 3 billing stages'),
                           ('Read the plan', 'Version 1 · Rollout complete planned Fri 21 May'),
                           ('Check milestones', '2 of 3 complete'),
                           ('Find the PM’s last progress statement', 'Camala Chelsea · 14 Apr')]),
                ('p', 'Two things are missing. Camala’s statement is from 14 Apr and says nothing about Full rollout since. '
                      'And I have no Finance rule for how progress turns into revenue, so I won’t guess one.'),
                ('p', 'Shall I ask Camala to confirm progress as at 30 Apr?'),
                ('replies', ['Yes, ask Camala', 'Not now']),
            ]),
            ('you', 'Yes, ask Camala.'),
            ('ai', [
                ('card', dict(title='Harbourline progress packet', k='CHECK IT, THEN ASK', rows=[
                    ('Contract', 'Signed SOW HFF-SOW-2026-014 · ₦28,600,000', 'THE SIGNED SOW'),
                    ('Milestones done', 'Contract signed (7 Dec 2026), Pilot live (14 Apr 2027)', 'THE PLAN'),
                    ('Still to do', 'Full rollout · planned end Fri 21 May 2027', 'THE PLAN'),
                    ('PM’s statement', 'Camala Chelsea, 14 Apr 2027: Pilot live complete, rollout on plan (sample)', 'THE PM',
                     'The last progress statement on file. It does not cover work since 14 Apr.'),
                    ('Missing', 'Progress on Full rollout since 14 Apr', 'CHIDI'),
                    ('Revenue rule', 'PSL to confirm', 'PSL TO CONFIRM',
                     'Finance’s rule for recognising revenue from progress isn’t set. Finance decides what the packet means.'),
                ], buttons=[('pri', 'Ask Camala to confirm'), ('sec', 'Change something')],
                    note='Records Ada Okafor and the time. Sends Camala an internal request only. Nothing goes to the client.')),
            ]),
            ('sys', 'YOU PRESSED ASK CAMALA TO CONFIRM · 11:20'),
            ('ai', [
                ('done', '<b>Packet saved and Camala asked.</b> The review stays with you.', 'Open the packet'),
                ('p', 'When Camala answers I’ll add her statement and tell you.'),
            ]),
        ]),
    dict(
        id='C01-7-coverage', title='Check client and service billing coverage', user='ada',
        chat='Which clients are not billed?', project=None, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Which service clients haven’t been billed for March?'),
            ('ai', [
                ('steps', [('Read the client and service list', '4 clients · kept by IT'),
                           ('Read the contracts and cadence', '3 of 4 have a cadence'),
                           ('Match periods to invoices', 'Feb to Mar')]),
                ('p', 'Here is what I found. This is sample data until the real list is connected.'),
                ('table', ['CLIENT', 'HOW OFTEN', 'MARCH', 'STATE'], [
                    ['Ibadan Dairies', 'Monthly', 'Not invoiced', 'Gap'],
                    ['Lagos Clinics', 'Quarterly', 'Q1 invoiced 12 Apr', 'Covered'],
                    ['Lendora', 'Monthly support, build by milestone', 'Invoiced', 'Covered'],
                    ['Ngozi Clinics', '[CLIENT TO CONFIRM]', 'Unknown', 'No cadence'],
                ]),
                ('p', 'I can ask the list’s owner to confirm Ngozi Clinics’ cadence. March for Ibadan Dairies I can prepare once you say.'),
                ('card', dict(title='Ask for the fixes', k='CHECK IT, THEN ASK', rows=[
                    ('Ibadan Dairies', 'March has no invoice', 'THE REGISTER'),
                    ('Ngozi Clinics', 'Cadence: [CLIENT TO CONFIRM]', 'THE REGISTER'),
                    ('Ask', 'The list’s owner. Who that is: PSL to confirm', 'PSL TO CONFIRM'),
                ], buttons=[('pri', 'Ask for the fixes'), ('sec', 'Change something')],
                    note='Records Ada Okafor and the time. Asks for the gaps to be fixed. Creates no invoice.')),
            ]),
            ('sys', 'YOU PRESSED ASK FOR THE FIXES · 09:48'),
            ('ai', [
                ('done', '<b>Asked.</b> 2 gaps sent as fix requests.', 'Open the coverage view'),
                ('p', 'Shall I prepare the March invoice for Ibadan Dairies?'),
                ('replies', ['Prepare it', 'Not yet']),
            ]),
        ]),
    dict(
        id='C01-91-cant', title='Can’t: Finance member asks to approve an invoice', user='bisi',
        chat='Approve the Harbourline invoice', project=PROJECT, tag=None,
        turns=[
            ('you', 'Approve the Harbourline invoice.'),
            ('ai', [
                ('p', 'You can’t approve invoices. <b>Ada Okafor</b>, Finance Lead, does.'),
                ('box', dict(icon='lock', k='APPROVE AN INVOICE · NOT YOURS TO DO', title='Pilot live · ₦11,440,000',
                             lines=[('', 'Prepared by you · 14:42'),
                                    ('', '<span class="tag t-wait">WAITING ON ADA OKAFOR</span>')],
                             buttons=[('sec', 'Let Ada know'), ('link', 'Open the invoice')])),
                ('p', 'Shall I let her know it’s ready? It sends her an internal reminder only.'),
            ]),
            ('you', 'Show me October’s payroll for the Finance team.'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'Payroll is for HR only. I can show you the business-unit totals that Finance sees. Want those?'),
                ('replies', ['Business-unit totals']),
            ]),
        ]),
]
