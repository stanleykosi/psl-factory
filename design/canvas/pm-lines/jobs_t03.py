"""T03 · Engagement (ASSISTANT-PM-JOBS.md section 3)."""

GROUP = 'T3 · Tola: Engagement'

PROJECT = 'Harbourline Fleet Tracker'

JOBS = [
    dict(
        id='T03-1-details', title='Confirm the project details', user='camala',
        chat='Confirm the Harbourline project details', project=PROJECT, tag=('ok', 'DETAILS SAVED'),
        turns=[
            ('you', 'Confirm the Harbourline project details. Planned start is 11 January.'),
            ('ai', [
                ('steps', [('Read the signed SOW', 'Harbourline Fresh Foods Ltd · ₦28,600,000'),
                           ('Check the Costing estimate', 'About 12 weeks · 8 roles'),
                           ('Fill the project details', '7 of 8 fields found'),
                           ('Check the project ID', 'No format set yet')]),
                ('p', 'The SOW names two contacts. Which one is the main contact for this project?'),
                ('replies', ['Adaora Nwosu', 'Chinedu Eze', 'Someone new']),
            ]),
            ('you', 'Adaora Nwosu.'),
            ('ai', [
                ('card', dict(title='Project details', k='CHECK IT, THEN CONFIRM', rows=[
                    ('Project name', 'Harbourline Fleet Tracker', 'SIGNED SOW'),
                    ('Client', 'Harbourline Fresh Foods Ltd', 'SIGNED SOW'),
                    ('Contract value', '₦28,600,000, billed in three stages', 'SIGNED SOW'),
                    ('Planned start', '11 Jan 2027 · Changed, was 4 Jan 2027', 'FROM YOU',
                     'You said the start is 11 January. Tola had 4 January from the Costing estimate. “Planned start is 11 January.”'),
                    ('Pilot go-live', 'Apr 2027', 'SIGNED SOW'),
                    ('Full rollout', 'May 2027', 'SIGNED SOW'),
                    ('Primary contact', 'Adaora Nwosu, Operations Director', 'FROM YOU'),
                    ('Project ID', 'PSL to confirm format', ''),
                ], buttons=[('pri', 'Confirm project details'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time when you confirm. Nothing to upload: the signed SOW is the proof.')),
            ]),
            ('sys', 'YOU PRESSED CONFIRM PROJECT DETAILS · 16:20'),
            ('ai', [
                ('done', '<b>Details saved.</b> Harbourline Fleet Tracker starts on 11 Jan 2027.', 'Go to the engagement'),
                ('p', 'Next, Kosisochukwu Eze, PMO Lead, checks who runs the project. I’ve told them it’s ready.'),
            ]),
        ]),
    dict(
        id='T03-2-pm', title='Keep or change the project manager', user='kosi',
        chat='Who runs Harbourline?', project=PROJECT, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Assign the project manager for Harbourline.'),
            ('ai', [
                ('steps', [('Check the project details', 'Confirmed by Camala Chelsea, 9 Dec 16:20'),
                           ('Check who Costing named', 'Camala Chelsea, PM/BA · 60 days')]),
                ('p', 'Costing already names <b>Camala Chelsea</b> as the project manager. Keep her? If not, tell me who and why.'),
                ('replies', ['Keep Camala', 'Choose someone else']),
            ]),
            ('you', 'Keep Camala.'),
            ('ai', [
                ('card', dict(title='Project manager', k='CHECK IT, THEN CONFIRM', rows=[
                    ('Role', 'Project manager for Planning and delivery', 'PMO RULE'),
                    ('Project manager', 'Camala Chelsea', 'NAMED BY COSTING',
                     'Costing names one PM/BA for this bid, so I skipped asking you to pick. You can still change it. “PM/BA × 1 · 60 days each”'),
                    ('Reason', 'Not needed: the PM is not changing', 'YOU'),
                ], buttons=[('pri', 'Keep Camala as PM'), ('sec', 'Choose someone else')],
                    note='Records Kosisochukwu Eze and the time. Nothing to upload.')),
            ]),
            ('sys', 'YOU PRESSED KEEP CAMALA AS PM · 16:35'),
            ('ai', [
                ('done', '<b>Camala Chelsea runs Harbourline Fleet Tracker.</b> She, you and the Costing team have been told in My work.', 'Go to the engagement'),
                ('p', 'Next, the project can be registered, and that is yours too. Shall I prepare it?'),
                ('replies', ['Yes, prepare it', 'Not now']),
            ]),
        ]),
    dict(
        id='T03-3-register', title='Register the project', user='kosi',
        chat='Register Harbourline', project=PROJECT, tag=('ok', 'REGISTERED'),
        turns=[
            ('you', 'Start Planning on Harbourline.'),
            ('ai', [
                ('steps', [('Check the project details', 'Confirmed 9 Dec 16:20'),
                           ('Check who runs it', 'Camala Chelsea, kept 9 Dec 16:35'),
                           ('Check the signed SOW', 'Signed · ₦28,600,000')]),
                ('p', 'All three checks passed. Starting Planning means registering the project first. Here is what I’ll register.'),
                ('card', dict(title='Register the project', k='CHECK IT, THEN REGISTER', rows=[
                    ('Project reference', 'HFF-FLEET-2026 · format PSL to confirm', 'PROJECT DETAILS',
                     'The details step holds this reference, but PSL has not set the format. Nothing else is guessed. “Project ID: PSL to confirm format”'),
                    ('Planned start', '11 Jan 2027', 'PROJECT DETAILS'),
                    ('Brief', 'Driver app and dispatch dashboard for Harbourline Fresh Foods. About 12 weeks, pilot in Apr 2027, rollout in May 2027.', 'SIGNED SOW'),
                ], buttons=[('pri', 'Register the project'), ('sec', 'Change something')],
                    note='Registers the project and starts Planning for Camala.')),
            ]),
            ('sys', 'YOU PRESSED REGISTER THE PROJECT · 16:41'),
            ('ai', [
                ('done', '<b>Registered.</b> Planning has started for Camala Chelsea.', 'Go to the engagement'),
                ('p', 'The project record and client contact are saved. I’m reading the Costing estimate now and drafting the plan for Camala.'),
            ]),
        ]),
    dict(
        id='T03-91-cant', title='Can’t: someone without the role asks', user='camala',
        chat='Register Harbourline', project=PROJECT, tag=None,
        turns=[
            ('you', 'Register the Harbourline project.'),
            ('ai', [
                ('p', 'You can’t register Harbourline Fleet Tracker. <b>Kosisochukwu Eze</b>, PMO Lead, does.'),
                ('box', dict(icon='lock', k='REGISTER A PROJECT · NOT YOURS TO DO', title='Harbourline Fleet Tracker',
                             lines=[('', 'Details confirmed · you are named as the project manager'),
                                    ('', '<span class="tag t-wait">WAITING ON KOSISOCHUKWU EZE</span>')],
                             buttons=[('sec', 'Let Kosisochukwu know'), ('link', 'Go to the engagement')])),
                ('p', 'Shall I let them know it’s ready? It sends them an internal reminder only.'),
            ]),
            ('you', 'Show me how the Kano Agro project was registered.'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you the projects you manage. Want the list?'),
                ('replies', ['My projects']),
            ]),
        ]),
]
