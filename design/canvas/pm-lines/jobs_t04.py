"""T04 · Planning (ASSISTANT-PM-JOBS.md section 4)."""

GROUP = 'T4 · Tola: Planning'

PROJECT = 'Harbourline Fleet Tracker'
EMAIL = ('Re-Plan-agreed-Adaora-Nwosu.pdf', 'PDF · 84 KB')

JOBS = [
    dict(
        id='T04-1-plan', title='Change and confirm the plan', user='camala',
        chat='Make the core build 6 weeks', project=PROJECT, tag=('ok', 'PLAN CONFIRMED'),
        turns=[
            ('you', 'Make the core build 6 weeks.'),
            ('ai', [
                ('steps', [('Open the Harbourline plan', '5 phases · 6 milestones'),
                           ('Change the core build', '5 weeks to 6 weeks'),
                           ('Move the dates after it', 'Each later phase starts one week later'),
                           ('Check the billing stages against the SOW', '3 of 3 · ₦28,600,000')]),
                ('p', 'The pilot moves one week later, to <b>12 Apr 2027</b>. It is still in April. Anything else to change before you confirm?'),
                ('replies', ['No, that’s all', 'Change another phase']),
            ]),
            ('you', 'No, that’s all.'),
            ('ai', [
                ('card', dict(title='Harbourline plan', k='CHECK IT, THEN CONFIRM', rows=[
                    ('Design and setup', '2 weeks · starts 11 Jan · Designs approved, due 22 Jan · no billing stage', 'COSTING ESTIMATE'),
                    ('Core build: app and dashboard', '6 weeks · starts 25 Jan · App and dashboard working, due 5 Mar · no billing stage · Changed, was 5 weeks',
                     'FROM YOU',
                     'Tola gave the core build 5 weeks because the Developer and Senior Developer hold 110 of the 243 team days. You made it 6, and the dates after it move one week. “Senior Developer 1 × 50 days · Developer 1 × 60 days”'),
                    ('Integrations and alerts', '3 weeks · starts 8 Mar · Integrations and alerts tested, due 26 Mar · no billing stage', 'COSTING ESTIMATE'),
                    ('Test and pilot readiness', '2 weeks · starts 29 Mar · Ready for pilot, due 9 Apr · no billing stage', 'COSTING ESTIMATE'),
                    ('Pilot with the first depots', '4 weeks · starts 12 Apr · Pilot live, due 12 Apr · Pilot live, 40%', 'SIGNED SOW'),
                    ('Full rollout', '2 weeks · starts 10 May · Rollout complete, due 21 May · Full rollout, 30%', 'SIGNED SOW'),
                    ('Build length', '13 weeks · Costing said about 12', 'COSTING ESTIMATE'),
                    ('Pilot go-live', '12 Apr 2027 · Changed, was 5 Apr 2027', 'FROM YOU'),
                    ('Full rollout date', '21 May 2027 · Changed, was 14 May 2027', 'FROM YOU'),
                    ('Billing stages vs SOW', '3 of 3 · Contract signed 30%, Pilot live 40%, Full rollout 30% · matches ₦28,600,000', 'SIGNED SOW'),
                ], buttons=[('pri', 'Confirm plan'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time when you confirm. Nothing to upload.')),
            ]),
            ('sys', 'YOU PRESSED CONFIRM PLAN · 15:30'),
            ('ai', [
                ('done', '<b>Plan confirmed.</b> Six milestones are created from it, the first being Designs approved on 22 Jan 2027.', 'Go to the plan'),
                ('p', 'Next, the client needs to agree the plan. Record their answer when you have it, and attach their email or signed copy.'),
            ]),
        ]),
    dict(
        id='T04-2-baseline', title='Record the client’s agreement', user='camala',
        chat='Adaora agreed the plan', project=PROJECT, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Adaora agreed the plan by email. Here it is.', [EMAIL]),
            ('ai', [
                ('steps', [('Read the email', '1 page · from Adaora Nwosu'),
                           ('Match it to the plan', 'Version 1 · 6 milestones'),
                           ('Check who signed the SOW', 'Adaora Nwosu, Operations Director'),
                           ('Find the date', 'None I can read')]),
                ('p', 'The email agrees the plan but shows no date I can read. What date did Adaora agree it?'),
                ('replies', ['9 Dec 2026', 'Another date']),
            ]),
            ('you', '9 Dec 2026'),
            ('ai', [
                ('card', dict(title='Client agreed the baseline', k='CHECK IT, THEN RECORD', rows=[
                    ('Plan version', 'Version 1 · 6 milestones · confirmed by Camala Chelsea, 9 Dec', 'THE PLAN'),
                    ('Pilot go-live', '12 Apr 2027', 'THE PLAN'),
                    ('Full rollout', '21 May 2027', 'THE PLAN'),
                    ('Agreed by', 'Adaora Nwosu, Operations Director · by email · 9 Dec 2026', 'EMAIL + YOU',
                     'Adaora is the person who signed the SOW, and the email is written in her name. You gave the date. “Thanks Camala, the plan and the dates look fine to us.”'),
                    ('Proof', 'Re-Plan-agreed-Adaora-Nwosu.pdf · 1 file', 'EMAIL'),
                ], buttons=[('pri', 'Record baseline agreed'), ('sec', 'The client asked for changes')],
                    note='Records Camala Chelsea, the time, Adaora Nwosu as who agreed, and the uploaded email.')),
            ]),
            ('sys', 'YOU PRESSED RECORD BASELINE AGREED · 16:02'),
            ('ai', [
                ('done', '<b>Baseline recorded.</b> Version 1 of the plan is locked, agreed by Adaora Nwosu by email.', 'Go to the plan'),
                ('p', 'Next, the plan can be handed to delivery. Shall I check it’s ready?'),
                ('replies', ['Yes, check it', 'Not now']),
            ]),
        ]),
    dict(
        id='T04-3-handoff', title='Hand the plan to delivery', user='camala',
        chat='Is Planning ready to hand off?', project=PROJECT, tag=('ok', 'HANDED OFF'),
        turns=[
            ('you', 'Is Planning ready to hand off?'),
            ('ai', [
                ('steps', [('Check the plan', 'Version 1 · confirmed'),
                           ('Check the baseline', 'Agreed by Adaora Nwosu by email, 9 Dec'),
                           ('Check the milestones', '6 with dates'),
                           ('Check the billing stages', '3 of 3 · match the SOW'),
                           ('Find the delivery record', 'Pilot release, due 12 Apr 2027')]),
                ('p', 'Yes, everything is ready. Here is what handing off will do.'),
                ('card', dict(title='Hand the plan to delivery', k='CHECK IT, THEN HAND OFF', rows=[
                    ('Readiness result', 'Ready · 5 of 5 checks passed', 'THE CHECKS ABOVE',
                     'The plan is confirmed, the client agreed it, and the dates and billing stages all agree with the SOW. “Baseline: version 1, agreed 9 Dec 2026”'),
                    ('Delivery record', 'Pilot release, due 12 Apr 2027', 'THE PLAN'),
                ], buttons=[('pri', 'Hand to delivery'), ('sec', 'Change something')],
                    note='Links this exact readiness check to the delivery record. Release work is created.')),
            ]),
            ('sys', 'YOU PRESSED HAND TO DELIVERY · 16:03'),
            ('ai', [
                ('done', '<b>Handed off.</b> Release work is created for the pilot, owned by you.', 'Go to delivery'),
                ('p', 'The 6 milestones are ready for you to complete as each one is reached, and Finance has the 3 billing stages. The team is told. Design starts on 11 Jan 2027. The first date to watch is Designs approved on 22 Jan.'),
            ]),
        ]),
    dict(
        id='T04-91-cant', title='Can’t: someone without the role asks', user='kosi',
        chat='Change the Harbourline plan', project=PROJECT, tag=None,
        turns=[
            ('you', 'Make the pilot with the first depots 3 weeks.'),
            ('ai', [
                ('p', 'You can’t change the plan on Harbourline Fleet Tracker. <b>Camala Chelsea</b>, the project’s PM, does.'),
                ('box', dict(icon='lock', k='CHANGE THE PLAN · NOT YOURS TO DO', title='Harbourline Fleet Tracker',
                             lines=[('', 'Version 1 · pilot go-live 12 Apr 2027'),
                                    ('', '<span class="tag t-wait">WAITING ON CAMALA CHELSEA</span>')],
                             buttons=[('sec', 'Let Camala know'), ('link', 'Go to the plan')])),
                ('p', 'Shall I let her know you’d like the pilot phase shorter? It sends her an internal reminder only.'),
            ]),
            ('you', 'Show me the plan for the Kano Agro project.'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you the plans for projects you work on. Want the list?'),
                ('replies', ['Plans I can see']),
            ]),
        ]),
]
