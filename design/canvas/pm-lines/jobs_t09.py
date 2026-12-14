"""T09 · Weekly report (ASSISTANT-PM-JOBS.md section 9)."""

GROUP = 'T9 · Tola: Weekly report'

JOBS = [
    dict(
        id='T09-1-start', title='Start the weekly report', user='camala',
        chat='Weekly report', project='Harbourline Fleet Tracker', tag=('work', 'WRITING'),
        turns=[
            ('you', 'Start this week’s report.'),
            ('ai', [
                ('p', 'Sure. Which project is it for?'),
                ('opts', [('HF', 'Harbourline Fleet Tracker', 'Your project · Planning', True, 'Choose Harbourline'),
                          ('OF', 'Ogun Fresh Farms · Pilot', 'Your project · Pilot', False, 'Choose Ogun')]),
            ]),
            ('you', 'Harbourline.'),
            ('ai', [
                ('steps', [('Read this week’s meetings', '1 meeting: steering call, Tue 8 Dec'),
                           ('Read the actions', '6 open, 1 changed'),
                           ('Read the plan and milestones', '1 late: driver app screens signed off'),
                           ('Read issues and changes', '1 issue closed, 1 open, CR-001 waiting'),
                           ('Read the risks', '1 on the list')]),
                ('p', 'I have what I need. Check the week, then start the report.'),
                ('card', dict(title='Start the weekly report', k='CHECK IT, THEN START', rows=[
                    ('Project', 'Harbourline Fleet Tracker', 'FROM YOU',
                     '“Harbourline.” You chose it from your two projects that have a weekly report.'),
                    ('Reporting week', 'Mon 7 to Fri 11 Dec 2026', 'THIS WEEK'),
                ], buttons=[('pri', 'Start the report'), ('sec', 'Change something')],
                    note='Gathers this project’s records for the weekly update. The client report still needs review.')),
            ]),
            ('sys', 'YOU PRESSED START THE REPORT · 09:05'),
            ('ai', [
                ('done', '<b>Started.</b> I’m writing the update for the week of 7 to 11 Dec.', 'Open work'),
                ('p', 'I’ll show it here when it’s ready, so you can change anything.'),
            ]),
        ]),
    dict(
        id='T09-2-update', title='Adjust the update', user='camala',
        chat='Show me the weekly update', project='Harbourline Fleet Tracker', tag=('wait', 'WAITING ON PMO LEAD'),
        turns=[
            ('you', 'Show me the weekly update.'),
            ('ai', [
                ('p', 'It’s ready. Schedule is <b>Amber</b> and the other four areas are <b>Green</b>. '
                      'Under Client engagement I wrote Amber: sign-off is five days late and three emails have had no reply.'),
                ('p', 'Do you see Client engagement as Amber or Red? And anything to add or remove from next week?'),
                ('replies', ['Amber', 'Red']),
            ]),
            ('you', 'Red. Add that we’re asking for a response by 14 December.'),
            ('ai', [
                ('card', dict(title='Weekly update · 7 to 11 Dec', k='CHECK IT, THEN SEND FOR REVIEW', rows=[
                    ('Schedule', '<b>Amber</b> · Login screens done 9 Dec. Dashboard wireframes move from 11 to 14 Dec.', 'PLAN'),
                    ('Scope', '<b>Green</b> · No scope changes. CR-001 waits for Harbourline.', 'CHANGES'),
                    ('Client engagement', '<b>Red</b>, was Amber · Sign-off is five days late and three emails have had no reply. We are asking for a response by 14 December.', 'FROM YOU',
                     '“Sent 27 Nov, 1 Dec and 4 Dec, no replies.” (mail log). You moved it to Red and added the date.'),
                    ('Quality', '<b>Green</b> · One issue closed. API access issue is open with Harbourline.', 'ISSUES'),
                    ('Budget', '<b>Green</b> · In line with the SOW of ₦28,600,000.', 'SOW'),
                    ('Overall', '<b>Red</b> · Worst of the five. How PSL works out the overall colour: PSL to confirm.', 'TOLA'),
                    ('Next week', '2 items: start the dashboard build Mon 14 Dec if the screens are signed off; agree the pilot depot by Fri 18 Dec', 'PLAN'),
                ], buttons=[('pri', 'Send for review'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time. Sends it to the PMO Lead for review.')),
            ]),
            ('sys', 'YOU PRESSED SEND FOR REVIEW · 09:40'),
            ('ai', [
                ('done', '<b>Sent for review.</b> Nothing has gone to Harbourline.', 'Open the report'),
                ('p', 'Kosisochukwu Eze, PMO Lead, is next. I’ve told them it’s ready.'),
            ]),
        ]),
    dict(
        id='T09-3-review', title='Review the weekly report', user='kosi',
        chat='Approve the Harbourline weekly report', project='Harbourline Fleet Tracker', tag=('ok', 'APPROVED'),
        turns=[
            ('you', 'Approve the Harbourline weekly report.'),
            ('ai', [
                ('steps', [('Check the report against its sources', 'Plan, mail log, issues: all as when it was written'),
                           ('Compare with Tola’s draft', '2 changes by Camala')]),
                ('table', ['AREA', 'TOLA WROTE', 'CAMALA CHANGED TO'], [
                    ['Client engagement colour', 'Amber', 'Red'],
                    ['Client engagement words', 'Five days late, three emails with no reply, response asked by 14 Dec', 'Five days late. We are following up with the client.'],
                ]),
                ('p', 'The overall colour now reads <b>Red</b>. A red report goes to the client as written. What did you check, and why are you deciding this?'),
            ]),
            ('you', 'Red matches the three unanswered emails, and the budget agrees with the SOW. Approving.'),
            ('ai', [
                ('card', dict(title='Weekly update · Harbourline · 7 to 11 Dec', k='CHECK IT, THEN DECIDE', rows=[
                    ('Schedule', 'Amber · Dashboard wireframes move to 14 Dec', 'TOLA'),
                    ('Scope', 'Green · No scope changes; CR-001 waits for Harbourline', 'TOLA'),
                    ('Client engagement', 'Red · Five days late. We are following up with the client.', 'CAMALA CHANGED',
                     '“Sent 27 Nov, 1 Dec and 4 Dec, no replies.” (mail log). Red is Camala’s change from Amber.'),
                    ('Quality and budget', 'Both Green · Budget in line with the SOW of ₦28,600,000', 'TOLA'),
                    ('Next week', 'Start the dashboard build 14 Dec; agree the pilot depot by 18 Dec', 'TOLA'),
                    ('Source checks', '3 of 3 unchanged since the draft', 'PROJECT RECORDS'),
                    ('Your reason', 'Red matches the unanswered emails; budget agrees with the SOW.', 'FROM YOU'),
                ], buttons=[('ok', 'Approve'), ('ret', 'Return with a reason')],
                    note='Records Kosisochukwu Eze and the time.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE · 10:12'),
            ('ai', [
                ('done', '<b>Approved.</b> Camala Chelsea can now send the weekly update to Harbourline.', 'Open the report'),
                ('p', 'She sends it herself and records it. I’ve told her.'),
            ]),
        ]),
    dict(
        id='T09-4-sent', title='Record that the weekly report was sent', user='camala',
        chat='I sent the weekly update', project='Harbourline Fleet Tracker', tag=('ok', 'SENT'),
        turns=[
            ('you', 'I sent the weekly update to Adaora.'),
            ('ai', [
                ('p', 'Thanks. The project contacts are Adaora Nwosu (main contact) and Emeka Obi (pilot lead), with Kosisochukwu Eze as the PSL copy. '
                      'Did it go to all three, and how?'),
                ('replies', ['Email to all three', 'Email, just Adaora', 'WhatsApp']),
            ]),
            ('you', 'Email to all three, on Friday.'),
            ('ai', [
                ('card', dict(title='Weekly update sent', k='CHECK IT, THEN RECORD', rows=[
                    ('Sent to', 'Adaora Nwosu, Emeka Obi (Harbourline) · Kosisochukwu Eze (PSL copy)', 'PROJECT CONTACTS',
                     '“Email to all three.” These are the contacts on the project.'),
                    ('Channel', 'Email', 'FROM YOU'),
                    ('Date', 'Fri 11 Dec 2026', 'FROM YOU'),
                    ('Status', 'Sent, approved by Kosisochukwu Eze', 'THE REVIEW'),
                ], buttons=[('pri', 'Record the send'), ('sec', 'Change something')],
                    note='Records Camala Chelsea, the time and who it went to. This step sends no message.')),
            ]),
            ('sys', 'YOU PRESSED RECORD THE SEND · 11:20'),
            ('ai', [
                ('done', '<b>Recorded.</b> The week of 7 to 11 Dec is closed, with its receipt.', 'Go to the report'),
                ('p', 'If Adaora replies, tell me and I’ll record what she said.'),
            ]),
        ]),
    dict(
        id='T09-91-cant', title='Can’t: a PM asks to approve the report', user='camala',
        chat='Approve the weekly report', project='Harbourline Fleet Tracker', tag=None,
        turns=[
            ('you', 'Approve my weekly report for Harbourline.'),
            ('ai', [
                ('p', 'You can’t review the weekly report on Harbourline Fleet Tracker. <b>Kosisochukwu Eze</b>, PMO Lead, does.'),
                ('box', dict(icon='lock', k='REVIEW THE WEEKLY REPORT · NOT YOURS TO DO', title='Harbourline · 7 to 11 Dec',
                             lines=[('', 'Sent for review by you · Fri 11 Dec'),
                                    ('', '<span class="tag t-wait">WAITING ON KOSISOCHUKWU EZE</span>')],
                             buttons=[('sec', 'Let Kosisochukwu know'), ('link', 'Open the report')])),
                ('p', 'Shall I let them know it’s ready? It sends them an internal reminder only.'),
            ]),
            ('you', 'Show me the Kano Agro budget.'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you the weekly reports on projects you manage. Want that list?'),
                ('replies', ['My weekly reports']),
            ]),
        ]),
]
