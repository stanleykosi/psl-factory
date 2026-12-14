"""T08 · Escalation (ASSISTANT-PM-JOBS.md section 8)."""
from assistant_kit import USERS

USERS['ngozi'] = ('Ngozi Okafor', 'PM')

GROUP = 'T8 · Tola: Escalation'

WHO = 'Who reviews escalations: PSL to confirm (PMO Lead or CTO).'

JOBS = [
    dict(
        id='T08-1-raise', title='Raise an escalation', user='camala',
        chat='Escalate the Harbourline sign-off', project='Harbourline Fleet Tracker', tag=('wait', 'WAITING ON PMO LEAD'),
        turns=[
            ('you', 'Harbourline have gone quiet on the sign-off, escalate.'),
            ('ai', [
                ('steps', [('Check the plan', 'Driver app screens sign-off due Fri 4 Dec, still open'),
                           ('Check the mail', '3 emails to Adaora, no reply since 26 Nov'),
                           ('Check changes and issues', '1 change waiting, 1 issue open'),
                           ('Check the minutes', 'Steering call on 8 Dec, no sign-off given')]),
                ('p', 'I found <b>5 things</b> that support this. What is at risk if it waits?'),
                ('replies', ['The April pilot', 'The budget', 'Something else']),
            ]),
            ('you', 'The April pilot. Leave out the 8 Dec meeting, it didn’t change anything.'),
            ('ai', [
                ('card', dict(title='Raise an escalation', k='CHECK IT, THEN SEND', rows=[
                    ('The problem', 'Harbourline has not signed off the driver app screens. It was due on 4 December and three emails have had no reply.', 'FROM YOU'),
                    ('Evidence kept', '4 of 5 found. Left out: the 8 Dec meeting.', 'PROJECT RECORDS',
                     '“Dashboard build starts after driver app sign-off, Mon 14 Dec.” (the plan). Without the sign-off, the build cannot start.'),
                    ('Days late', '5 days (due Fri 4 Dec, open on 9 Dec)', 'PLAN'),
                    ('Days since a reply', '13 days (last reply 26 Nov)', 'MAIL'),
                    ('Pilot at risk', 'April 2027 holds only if sign-off arrives by Fri 18 Dec', 'YOU + PLAN'),
                ], buttons=[('pri', 'Ask the PMO Lead to decide'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time when you send it. Tola’s evidence goes with it. Nothing to upload.')),
            ]),
            ('sys', 'YOU PRESSED ASK THE PMO LEAD TO DECIDE · 09:14'),
            ('ai', [
                ('done', '<b>Raised.</b> The sign-off delay is with Kosisochukwu Eze, PMO Lead, to decide.', 'Open the escalation'),
                ('p', 'This sends nothing to Harbourline. I’ll tell you when the PMO Lead decides.'),
            ]),
        ]),
    dict(
        id='T08-2-decide', title='Decide whether to escalate', user='kosi',
        chat='What escalations are waiting for me?', project='Harbourline Fleet Tracker', tag=('ok', 'DECIDED'),
        turns=[
            ('you', 'What escalations are waiting for me?'),
            ('ai', [
                ('p', 'One. Camala raised the Harbourline <b>sign-off delay</b> this morning: 5 days late, no reply for 13 days. '
                      'Harbourline has no senior sponsor named yet: <b>[CLIENT TO CONFIRM]</b>. Who should it go to?'),
                ('opts', [('AN', 'Adaora Nwosu', 'Operations Director, Harbourline · the person who has gone quiet', False, 'Choose Adaora'),
                          ('OO', 'Ojowa Odunayo', 'CEO, PSL · has not written to Harbourline on this yet', True, 'Choose Ojowa'),
                          ('?', 'Someone else', 'Search all contacts')]),
                ('note', 'I suggest, you choose. The three earlier emails were from Camala.'),
            ]),
            ('you', 'Adaora first, with Ojowa copied. Soon, and ask for a reply by Monday.'),
            ('ai', [
                ('card', dict(title='Escalate the sign-off delay', k='CHECK IT, THEN DECIDE', rows=[
                    ('To', 'Adaora Nwosu, Operations Director, Harbourline', 'FROM YOU'),
                    ('Urgency', 'Soon', 'FROM YOU',
                     '“Five days late is past the point of a reminder, and the dashboard build starts on 14 December.” Tola suggested Soon; you agreed.'),
                    ('Reply needed by', 'Mon 14 Dec', 'FROM YOU'),
                    ('Copied', 'Ojowa Odunayo, Camala Chelsea', 'FROM YOU'),
                    ('Evidence included', '4 items from Camala’s escalation', 'THE ESCALATION'),
                    ('Decision', 'Escalate', 'FROM YOU'),
                ], buttons=[('pri', 'Escalate and let Tola draft'), ('sec', 'Don’t escalate, keep watching')],
                    note='Records Kosisochukwu Eze and the time. Or choose not to escalate: Camala is told and the problem stays on watch.')),
            ]),
            ('sys', 'YOU PRESSED ESCALATE AND LET TOLA DRAFT · 09:31'),
            ('ai', [
                ('done', '<b>Decided: escalate.</b> I’m drafting the message to Adaora now.', 'Open the escalation'),
                ('p', 'Camala can edit the draft, then sends it for review.'),
            ]),
        ]),
    dict(
        id='T08-3-review', title='Review the escalation message', user='kosi',
        chat='Show me the escalation message', project='Harbourline Fleet Tracker', tag=('ok', 'APPROVED'),
        turns=[
            ('you', 'Show me the escalation message.'),
            ('ai', [
                ('p', 'Camala sent the draft for review. She changed <b>1 paragraph</b>: under “What we have tried” she named the 8 December call. '
                      'Everything else is as I wrote it.'),
                ('note', WHO),
                ('p', 'What did you check, and why are you deciding this?'),
            ]),
            ('you', 'The dates match the mail log and the tone is firm but polite. It’s ready to go.'),
            ('ai', [
                ('card', dict(title='Driver app sign-off needed by 14 December', k='CHECK IT, THEN DECIDE', rows=[
                    ('To', 'Adaora Nwosu, Operations Director, Harbourline', 'THE DECISION'),
                    ('Copies', 'Ojowa Odunayo, Camala Chelsea', 'THE DECISION'),
                    ('What is at stake', 'The dashboard build starts 14 December. Beyond 18 December the April pilot is at risk.', 'THE PLAN'),
                    ('What we have tried', 'Emails on 27 Nov, 1 Dec and 4 Dec, and the 8 Dec call. CR-001 waiting since 27 Nov.', 'CAMALA CHANGED',
                     '“Camala emailed on 27 November, 1 December and 4 December.” (mail log). No replies.'),
                    ('What we ask', 'Confirm the screens, or tell us what is holding them back, by Mon 14 Dec', 'TOLA'),
                    ('Your reason', 'Dates match the mail log. Firm but polite.', 'FROM YOU'),
                ], buttons=[('ok', 'Approve'), ('ret', 'Return with a reason')],
                    note='Records Kosisochukwu Eze and the time.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE · 10:02'),
            ('ai', [
                ('done', '<b>Approved.</b> Camala Chelsea can now send the message to Adaora.', 'Open the message'),
                ('p', 'She sends it herself and records it. I’ve told her.'),
            ]),
        ]),
    dict(
        id='T08-4-sent', title='Record that the escalation was sent', user='camala',
        chat='I sent the escalation to Adaora', project='Harbourline Fleet Tracker', tag=('wait', 'WAITING ON CLIENT'),
        turns=[
            ('you', 'I sent the escalation to Adaora.'),
            ('ai', [
                ('p', 'Thanks. The approved message was to Adaora Nwosu, with Ojowa Odunayo copied. How did you send it?'),
                ('replies', ['Email', 'WhatsApp', 'Both']),
            ]),
            ('you', 'Email, Wednesday at half past two. Ojowa got his copy, Adaora hasn’t confirmed yet.'),
            ('ai', [
                ('card', dict(title='Escalation sent', k='CHECK IT, THEN RECORD', rows=[
                    ('Sent by', 'Camala Chelsea', 'YOU'),
                    ('Date', 'Wed 9 Dec 2026, 14:30', 'FROM YOU'),
                    ('Received by', 'Ojowa Odunayo: yes · Adaora Nwosu: not confirmed yet', 'FROM YOU',
                     'You said: “Ojowa got his copy, Adaora hasn’t confirmed yet.” Adaora’s address is the one in the project contacts.'),
                    ('Follow up on', 'Mon 14 Dec', 'THE DECISION'),
                ], buttons=[('pri', 'Record the send'), ('sec', 'Change something')],
                    note='Records Camala Chelsea, the time and who received it.')),
            ]),
            ('sys', 'YOU PRESSED RECORD THE SEND · 14:41'),
            ('ai', [
                ('done', '<b>Recorded.</b> Waiting for Adaora’s reply. I’ll remind you on Mon 14 Dec.', 'Open the escalation'),
                ('wait', 'Follow-up set for <b>Mon 14 Dec</b>. The problem closes only when you confirm the sign-off arrived.'),
                ('p', 'When Adaora replies, attach her email here as proof.'),
            ]),
        ]),
    dict(
        id='T08-91-cant', title='Can’t: a PM asks to approve the message', user='camala',
        chat='Approve the escalation message', project='Harbourline Fleet Tracker', tag=None,
        turns=[
            ('you', 'Approve the escalation message to Adaora.'),
            ('ai', [
                ('p', 'You can’t approve this message on Harbourline Fleet Tracker. <b>Kosisochukwu Eze</b>, PMO Lead, does.'),
                ('note', WHO),
                ('box', dict(icon='lock', k='APPROVE AN ESCALATION · NOT YOURS TO DO', title='Driver app sign-off needed by 14 December',
                             lines=[('', 'Sent for review by you · Wed 9 Dec'),
                                    ('', '<span class="tag t-wait">WAITING ON KOSISOCHUKWU EZE</span>')],
                             buttons=[('sec', 'Let Kosisochukwu know'), ('link', 'Open the message')])),
                ('p', 'Shall I let them know it’s ready? It sends them an internal reminder only.'),
            ]),
            ('you', 'What did Kano Agro’s steering committee say about us?'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you escalations on projects you manage. Want that list?'),
                ('replies', ['My escalations']),
            ]),
        ]),
]
