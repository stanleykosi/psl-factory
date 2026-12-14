"""T01 · Bid and project intake (ASSISTANT-PM-JOBS.md section 1)."""

GROUP = 'T1 · Tola: Bid and project intake'

RFP = ('HFF-RFP-2026-014.pdf', 'PDF · 22 pages')

JOBS = [
    dict(
        id='T01-1-log-bid', title='Log a received bid', user='camala',
        chat='Log the Harbourline bid', project=None, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'We just got an RFP from Harbourline, here it is.', [RFP]),
            ('ai', [
                ('p', 'Thanks. I’ll read it and fill in the bid for you.'),
                ('steps', [('Read the RFP', '22 pages'),
                           ('Check it isn’t already logged', 'No Harbourline bid yet'),
                           ('Pull out the client, deadline, contacts and requirements', '5 requirements, 1 of 2 contacts'),
                           ('Check what the RFP doesn’t say', 'Budget and the deadline’s time')]),
                ('p', 'The RFP says the bid closes on <b>Thu 10 Dec</b> but gives no time. What time is it due in Lagos?'),
                ('replies', ['5 pm', '12 noon', 'Not stated']),
            ]),
            ('you', '5 pm'),
            ('ai', [
                ('p', 'Got it. Here’s the bid. Check it, then log it.'),
                ('card', dict(title='New bid', k='CHECK IT, THEN LOG IT', rows=[
                    ('Client', 'Harbourline Fresh Foods Ltd', 'RFP P.1'),
                    ('Bid title', 'Harbourline Fleet Tracker: driver app and dispatch dashboard', 'RFP P.1'),
                    ('Reference', 'HFF-RFP-2026-014', 'RFP COVER'),
                    ('Deadline', 'Thu 10 Dec 2026, 17:00 Lagos time', 'RFP P.3 + YOU',
                     '“Proposals must be received no later than 10 December 2026.” (page 3). You gave the time, 5 pm, at 10:12.'),
                    ('Contacts found', '1 of 2: Adaora Nwosu, Operations Director', 'RFP P.4'),
                    ('Requirements kept', '5 of 5', 'RFP P.6–9'),
                    ('Not in the RFP', 'Budget: [CLIENT TO CONFIRM]', ''),
                ], buttons=[('pri', 'Log the bid'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time when you confirm. The RFP is kept as the bid receipt.')),
            ]),
            ('sys', 'YOU PRESSED LOG THE BID · 10:13'),
            ('ai', [
                ('done', '<b>Logged.</b> Harbourline Fleet Tracker is on the Bid line, closing Thu 10 Dec at 17:00.', 'Open bid'),
                ('p', 'Next, the bid needs a manager to cost it. Kosisochukwu Eze, PMO Lead, assigns one. Shall I let them know it’s ready?'),
                ('replies', ['Yes, let them know', 'Not now']),
            ]),
        ]),
    dict(
        id='T01-2-assign-manager', title='Assign the bid’s manager', user='kosi',
        chat='Who costs the Harbourline bid?', project='Harbourline Fleet Tracker', tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Who should cost the Harbourline bid?'),
            ('ai', [
                ('p', 'Harbourline Fleet Tracker closes on <b>Thu 10 Dec at 17:00</b> and has no manager yet. '
                      'These PMs can take it:'),
                ('opts', [('CC', 'Camala Chelsea', '2 open projects · logged this bid', False, 'Choose Camala'),
                          ('NO', 'Ngozi Okafor', '4 open projects', False, 'Choose Ngozi'),
                          ('?', 'Someone else', 'Search all PMs')]),
                ('note', 'I list who is free to take it. You choose; I don’t pick for you.'),
            ]),
            ('you', 'Camala. She logged it and knows the client.'),
            ('ai', [
                ('card', dict(title='Assign the bid', k='CHECK IT, THEN ASSIGN', rows=[
                    ('Bid', 'Harbourline Fleet Tracker · HFF-RFP-2026-014', 'THE BID'),
                    ('Deadline', 'Thu 10 Dec 2026, 17:00', 'THE BID'),
                    ('Role', 'Project manager, from Costing onwards', 'PMO RULE'),
                    ('Project manager', 'Camala Chelsea', 'FROM YOU'),
                    ('Reason', 'She logged it and knows the client.', 'FROM YOU'),
                ], buttons=[('pri', 'Assign Camala'), ('sec', 'Change something')],
                    note='Assigns the bid, gives Camala access to the project and asks her to start Costing.')),
            ]),
            ('sys', 'YOU PRESSED ASSIGN CAMALA · 10:31'),
            ('ai', [
                ('done', '<b>Assigned.</b> Camala Chelsea manages Harbourline Fleet Tracker. Costing is in her My work.', 'Open the work'),
                ('p', 'I’ve told Camala. Next, she checks the bid and starts Costing.'),
            ]),
        ]),
    dict(
        id='T01-3-start-costing', title='Confirm the bid and start Costing', user='camala',
        chat='Start Costing for Harbourline', project='Harbourline Fleet Tracker', tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'The bid looks right, go ahead and start costing.'),
            ('ai', [
                ('steps', [('Check the client and reference', 'Harbourline Fresh Foods Ltd · HFF-RFP-2026-014'),
                           ('Check the deadline', 'Thu 10 Dec, 17:00 · closes tomorrow'),
                           ('Check the requirements', '5 of 5 kept'),
                           ('Check the main contact', 'Adaora Nwosu'),
                           ('Check what the bid doesn’t say', '2 things')]),
                ('p', 'One check didn’t pass: the RFP names a second contact for technical questions, but not who it is. '
                      'Start Costing anyway? I’ll mark it <b>[CLIENT TO CONFIRM]</b>.'),
                ('replies', ['Yes, start anyway', 'I’ll ask the client first']),
            ]),
            ('you', 'Yes, start anyway. And remind me tomorrow morning.'),
            ('ai', [
                ('card', dict(title='Start Costing', k='CHECK IT, THEN START', rows=[
                    ('Costing will read', 'Client and reference · deadline · 5 requirements · main contact · 2 open questions', 'THE BID'),
                    ('Costing owner', 'Camala Chelsea', 'ASSIGNED 10:31'),
                    ('Deadline reminder', 'On · Thu 10 Dec, 09:00', 'FROM YOU'),
                    ('Open questions', 'Technical contact: [CLIENT TO CONFIRM] · Budget: [CLIENT TO CONFIRM]', 'THE BID'),
                ], buttons=[('pri', 'Start Costing'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time. Creates the Costing work for Harbourline Fleet Tracker. Nothing to upload.')),
            ]),
            ('sys', 'YOU PRESSED START COSTING · 10:40'),
            ('ai', [
                ('done', '<b>Costing started.</b> Scope is the first station.', 'Open Costing'),
                ('p', 'I’m drafting the scope from the RFP now. I’ll show it to you here when it’s ready.'),
            ]),
        ]),
    dict(
        id='T01-9-cant', title='Can’t: someone without the role asks', user='camala',
        chat='Assign the Harbourline bid', project='Harbourline Fleet Tracker', tag=None,
        turns=[
            ('you', 'Assign Camala to the Harbourline bid.'),
            ('ai', [
                ('p', 'You can’t assign a manager to this bid. <b>Kosisochukwu Eze</b>, PMO Lead, does.'),
                ('box', dict(icon='lock', k='ASSIGN A BID MANAGER · NOT YOURS TO DO', title='Harbourline Fleet Tracker',
                             lines=[('', 'Closes Thu 10 Dec, 17:00 · no manager yet'),
                                    ('', '<span class="tag t-wait">WAITING ON KOSISOCHUKWU EZE</span>')],
                             buttons=[('sec', 'Let Kosisochukwu know'), ('link', 'Open the bid')])),
                ('p', 'Shall I let them know it’s ready? It sends them an internal reminder only.'),
            ]),
            ('you', 'What did we quote Kano Agro last year?'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you the bids you work on. Want the list of bids closing this month?'),
                ('replies', ['Bids closing this month']),
            ]),
        ]),
]
