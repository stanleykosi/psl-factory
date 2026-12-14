"""T06 · Change requests (ASSISTANT-PM-JOBS.md section 6)."""

GROUP = 'T6 · Tola: Change requests'

PROJECT = 'Harbourline Fleet Tracker'
CR = 'CR-001 Yoruba and Pidgin for the driver app'
CR_EMAIL = ('Re-Yoruba-and-Pidgin-driver-app.pdf', 'PDF · 1 page')
SIGNED = ('CR-001-change-signed.pdf', 'PDF · 410 KB')

JOBS = [
    dict(
        id='T06-1-log', title='Log a change request', user='camala',
        chat='Adaora wants Yoruba and Pidgin', project=PROJECT, tag=('wait', 'WAITING ON THE TEAMS'),
        turns=[
            ('you', 'Adaora wants Yoruba and Pidgin in the driver app. Her email is attached.', [CR_EMAIL]),
            ('ai', [
                ('steps', [('Read the email', '1 page · from Adaora Nwosu, 1 Feb'),
                           ('Check the signed SOW', 'Driver app lists no other language'),
                           ('Check for a matching change', 'None open'),
                           ('Draft the change', '5 fields')]),
                ('p', 'The email doesn’t say whether the dispatcher dashboard should change too. Should it stay in English?'),
                ('replies', ['Yes, it stays in English', 'Translate it too']),
            ]),
            ('you', 'Yes, it stays in English.'),
            ('ai', [
                ('card', dict(title='New change request', k='CHECK IT, THEN LOG', rows=[
                    ('Change title', 'Yoruba and Pidgin for the driver app', 'CLIENT EMAIL'),
                    ('Module', 'Driver app', 'CLIENT EMAIL'),
                    ('Category', 'New feature', 'SIGNED SOW'),
                    ('What changes', 'Delivery, proof-of-delivery and alert screens show in English, Yoruba or Pidgin. The driver picks on first sign-in. The dispatcher dashboard stays in English.',
                     'EMAIL + YOU'),
                    ('Requested by', 'Adaora Nwosu, Operations Director', 'CLIENT EMAIL'),
                    ('Added work, not in the SOW', 'Yes', 'SIGNED SOW',
                     'The signed SOW lists the driver app with no other language, so this is added work, not a fix. “Driver mobile app — Android, offline sync, proof of delivery”'),
                ], buttons=[('pri', 'Log the change'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time when you confirm. The email is the source. Nothing to upload.')),
            ]),
            ('sys', 'YOU PRESSED LOG THE CHANGE · 1 FEB 10:20'),
            ('ai', [
                ('done', '<b>CR-001 registered.</b> The signed scope stays in force until the change is authorised.', 'Go to the change'),
                ('p', 'I’ve asked Engineering, QA, Infrastructure and Security to assess it. Each team’s days will show here as they come in.'),
            ]),
        ]),
    dict(
        id='T06-2-impact', title='Confirm the teams’ impact', user='camala',
        chat='Impact on the Yoruba change', project=PROJECT, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Show the impact on the Yoruba change.'),
            ('ai', [
                ('p', 'Two teams have confirmed. Infrastructure and Security have not.'),
                ('table', ['Team', 'Days', 'Status'],
                 [['Engineering', '6', 'Confirmed by the Senior Developer, 2 Feb 11:20'],
                  ['QA', '2', 'Confirmed by the QA Tester, 2 Feb 14:05'],
                  ['Infrastructure', 'Not confirmed', 'No login · waiting for the Infrastructure Engineer’s answer'],
                  ['Security', 'Not confirmed', 'No login · waiting for the Security Engineer’s answer']]),
                ('p', 'Neither team has a login, so you can record their rows for them. Did each tell you how many days?'),
                ('replies', ['Both said no extra work', 'Not heard yet']),
            ]),
            ('you', 'Both said no extra work.'),
            ('ai', [
                ('card', dict(title=CR, k='CHECK IT, THEN CONFIRM', rows=[
                    ('Engineering', '6 days · confirmed by the Senior Developer', 'THE TEAM'),
                    ('QA', '2 days · confirmed by the QA Tester', 'THE TEAM'),
                    ('Infrastructure', '0 days · Recorded by Camala Chelsea for the Infrastructure Engineer', 'FROM YOU',
                     'You told me neither team has extra work, so I record 0 days for each. “Both said no extra work.”'),
                    ('Security', '0 days · Recorded by Camala Chelsea for the Security Engineer', 'FROM YOU'),
                    ('Total effort', '8 days', 'THE FOUR ROWS'),
                    ('Adds cost', 'Yes, Engineering and QA', 'THE TEAMS'),
                    ('Moves the go-live', 'Yes · pilot 12 Apr to 15 Apr 2027', 'THE PLAN + THE TEAMS'),
                    ('Client has to act', 'Yes, check the wording', 'THE TEAMS'),
                    ('Rows confirmed', '4 of 4 once you confirm (2 of 4 now)', 'THE FOUR ROWS'),
                ], buttons=[('pri', 'Confirm both rows'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time, shown as “Recorded by Camala Chelsea for” each team. Nothing to upload.')),
            ]),
            ('sys', 'YOU PRESSED CONFIRM BOTH ROWS · 2 FEB 15:02'),
            ('ai', [
                ('done', '<b>All four teams are confirmed.</b> The change is ready for a decision.', 'Go to the change'),
                ('p', 'One decision covers every team. Kosisochukwu Eze, PMO Lead, decides, or you can as the PM. Shall I let Kosisochukwu know it’s ready?'),
                ('replies', ['Yes, let them know', 'Not now']),
            ]),
        ]),
    dict(
        id='T06-3-decide', title='Approve or return the change', user='kosi',
        chat='What changes are waiting for me?', project=PROJECT, tag=('ok', 'APPROVED'),
        turns=[
            ('you', 'What changes are waiting for me?'),
            ('ai', [
                ('steps', [('Look for changes waiting on you', '1 found'),
                           ('Check every team’s row', '4 of 4 confirmed'),
                           ('Compare with Tola’s first version', '2 differences')]),
                ('p', 'One: <b>CR-001</b> on Harbourline Fleet Tracker. Here is what you’re deciding. The decision is yours, not mine.'),
                ('card', dict(title=CR, k='YOUR DECISION', rows=[
                    ('The change', 'Yoruba and Pidgin on the driver app screens. The dashboard stays in English. Changed from Tola', 'CAMALA CHELSEA'),
                    ('Engineering', '6 days · Changed, was 5 days', 'SENIOR DEVELOPER',
                     'The Senior Developer made it 6 days after counting 3 screens and 2 languages, plus the language picker. “Can the driver app offer both on the delivery screens?”'),
                    ('QA', '2 days · Same as Tola', 'QA TESTER'),
                    ('Infrastructure', '0 days · Same as Tola', 'CAMALA CHELSEA'),
                    ('Security', '0 days · Same as Tola', 'CAMALA CHELSEA'),
                    ('Go-live', 'Pilot 12 Apr to 15 Apr 2027 · Same as Tola', 'THE PLAN'),
                    ('Price', 'PSL to confirm', ''),
                ], buttons=[('ok', 'Approve'), ('ret', 'Return with a reason')],
                    note='Records Kosisochukwu Eze and the time. Return goes back to Camala with your reason.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE · 2 FEB 16:30'),
            ('ai', [
                ('done', '<b>Approved.</b> CR-001 moves to Authorise.', 'Go to the change'),
                ('p', 'Authorising is held until PSL sets how changes are re-priced. I’ll show you what’s needed when you open it.'),
            ]),
        ]),
    dict(
        id='T06-4-authorise', title='Why a change can’t be authorised yet', user='kosi',
        chat='Why can’t CR-001 be authorised?', project=PROJECT, tag=('wait', 'HELD · WAITING ON PSL'),
        turns=[
            ('you', 'Why can’t CR-001 be authorised?'),
            ('ai', [
                ('steps', [('Check the decision', 'Approved by you, 2 Feb 16:30'),
                           ('Check effort and go-live', '8 days · pilot 15 Apr 2027'),
                           ('Check the price', 'Adds cost · no re-pricing rule set')]),
                ('p', 'The change adds cost, and PSL hasn’t set how changes are re-priced. I won’t make up a fee, so this step is held.'),
                ('card', dict(title='Authorise ' + CR, k='HELD · PRICE RULE NEEDED', tag=('wait', 'HELD'), rows=[
                    ('Approved on', '2 Feb 2027 by Kosisochukwu Eze', 'THE DECISION'),
                    ('Effort', '8 days: Engineering 6, QA 2', 'THE TEAMS'),
                    ('Go-live', 'Pilot 15 Apr 2027', 'THE PLAN'),
                    ('Extra fee', 'PSL to confirm', '',
                     'Engineering and QA both marked this as adding cost, so a re-pricing rule is needed. “Adds cost: Yes (Engineering), Yes (QA).”'),
                    ('SOW total', '₦28,600,000, unchanged', 'SIGNED SOW'),
                ], buttons=[('sec', 'Ask PSL to set the re-pricing rule'), ('link', 'Go to the change')],
                    note='Held. Records Kosisochukwu Eze and the time once the rule exists and you authorise.')),
                ('p', 'Shall I ask PSL to set the rule?'),
                ('replies', ['Yes, ask PSL', 'Not now']),
            ]),
            ('you', 'Yes, ask PSL.'),
            ('ai', [
                ('wait', '<b>Asked.</b> PSL has been asked to set the re-pricing rule in Setup. Only this step is held. I’m already drafting the change notice so it is ready.'),
            ]),
        ]),
    dict(
        id='T06-5-notice', title='Review the change notice', user='kosi',
        chat='Approve the notice for CR-001', project=PROJECT, tag=('wait', 'WAITING ON CAMALA CHELSEA'),
        turns=[
            ('you', 'Approve the notice for CR-001.'),
            ('ai', [
                ('steps', [('Read the notice', '4 parts · to Adaora Nwosu'),
                           ('Check it against the decision', 'Change, effort and go-live match'),
                           ('Check the authorisation', 'Authorised 5 Feb 10:05'),
                           ('Check the price line', 'Amount not filled')]),
                ('p', 'The notice matches the decision. The price line still waits for PSL’s rule. What did you check, and why are you approving it?'),
            ]),
            ('you', 'Dates and effort match the decision. The amount is for PSL to fill.'),
            ('ai', [
                ('card', dict(title='Change notice · ' + CR, k='YOUR DECISION', rows=[
                    ('What you asked for', 'The driver app offers Yoruba and Pidgin on the delivery, proof-of-delivery and alert screens, as well as English.', 'CLIENT EMAIL, 1 FEB'),
                    ('What we will do', 'Add both languages to those 3 screens. Drivers choose on first sign-in. The dashboard stays in English. 8 days across Engineering and QA.', 'THE CHANGE + IMPACT'),
                    ('Effect on the date', 'The pilot moves 3 working days, from 12 Apr to 15 Apr 2027. Full rollout in May 2027 is not affected.', 'THE PLAN',
                     'The pilot date comes from the baseline Adaora agreed, plus 3 working days from the Engineering and QA effort. “Pilot live, 12 Apr 2027 · Full rollout, 21 May 2027”'),
                    ('Price and next step', 'PSL to confirm the amount. Please check the wording by 12 February and agree in writing.', 'RE-PRICING RULE'),
                    ('Your check', 'Dates and effort match the decision. The amount is for PSL to fill.', 'FROM YOU'),
                ], buttons=[('ok', 'Approve'), ('ret', 'Return with a reason'), ('link', 'Download PDF')],
                    note='Records Kosisochukwu Eze and the time. Return goes back to Tola with your note. Nothing is sent to the client.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE · 5 FEB 10:40'),
            ('ai', [
                ('done', '<b>Notice approved.</b> It is ready to go to Adaora Nwosu.', 'Go to the change'),
                ('p', 'Next, Camala Chelsea sends the notice and records that she sent it. Execution starts after that.'),
            ]),
        ]),
    dict(
        id='T06-6-close', title='Record the work and close the change', user='camala',
        chat='Close CR-001, both signed', project=PROJECT, tag=('ok', 'CLOSED'),
        turns=[
            ('you', 'Close CR-001. The client has signed. Here’s the signed copy.', [SIGNED]),
            ('ai', [
                ('steps', [('Read the signed copy', 'Adaora Nwosu, Operations Director · 16 Apr'),
                           ('Check the evidence', '4 of 5 found'),
                           ('Check the go-live', 'Version 1.3 on 15 Apr · matches the approved date')]),
                ('p', 'The Infrastructure release note is still missing. Close with it flagged, or wait for it?'),
                ('replies', ['Close, leave it flagged', 'Wait for the note']),
            ]),
            ('you', 'Close, leave it flagged.'),
            ('ai', [
                ('p', 'I can’t sign for you, and a chat Yes doesn’t count as your signature. Sign off that the work is done as the notice says.'),
                ('box', dict(icon='lock', k='YOUR OWN SIGN-OFF', title=CR,
                             lines=[('', 'Yoruba and Pidgin on 3 driver screens · 8 of 8 days used')],
                             buttons=[('pri', 'Sign as Camala Chelsea')])),
            ]),
            ('sys', 'YOU SIGNED AS CAMALA CHELSEA · 16 APR 11:02'),
            ('ai', [
                ('card', dict(title='Close ' + CR, k='CHECK IT, THEN CLOSE', rows=[
                    ('Implemented at', '15 Apr 2027, the same day as the pilot', 'RELEASE RECORD'),
                    ('Evidence', '4 of 5 · Infrastructure release note missing, left flagged', 'EVIDENCE LIST'),
                    ('PM signature', 'Camala Chelsea · 16 Apr, 11:02', 'YOUR OWN SIGN-OFF'),
                    ('Client signature', 'Adaora Nwosu, Operations Director · 16 Apr 2027', 'UPLOADED COPY',
                     'The signed copy names the signer and the date. “Signed for Harbourline Fresh Foods Ltd: Adaora Nwosu, Operations Director, 16 April 2027.”'),
                ], buttons=[('pri', 'Close the change'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time. The signed copy is kept as proof.')),
            ]),
            ('sys', 'YOU PRESSED CLOSE THE CHANGE · 16 APR 11:03'),
            ('ai', [
                ('done', '<b>CR-001 closed.</b> It is kept in the project history and will show in the next weekly report.', 'Go to the change'),
            ]),
        ]),
    dict(
        id='T06-91-cant', title='Can’t: someone without the role asks', user='camala',
        chat='Authorise CR-001', project=PROJECT, tag=None,
        turns=[
            ('you', 'Authorise CR-001.'),
            ('ai', [
                ('p', 'You can’t authorise this change. <b>Kosisochukwu Eze</b>, PMO Lead, does.'),
                ('box', dict(icon='lock', k='AUTHORISE A CHANGE · NOT YOURS TO DO', title=CR,
                             lines=[('', 'Approved 2 Feb · held until PSL sets how changes are re-priced'),
                                    ('', '<span class="tag t-wait">WAITING ON KOSISOCHUKWU EZE</span>')],
                             buttons=[('sec', 'Let Kosisochukwu know'), ('link', 'Go to the change')])),
                ('p', 'Shall I let them know? It sends them an internal reminder only.'),
            ]),
            ('you', 'Show me CR-004 on the Kano Agro project.'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you the changes on projects you work on. Want the list?'),
                ('replies', ['Changes I can see']),
            ]),
        ]),
]
