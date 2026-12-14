"""T10 · Completing a milestone, and controlling work (ASSISTANT-PM-JOBS.md section 10)."""

GROUP = 'T10 · Tola: Milestones and control'

JOBS = [
    dict(
        id='T10-1-milestone', title='Complete a milestone', user='camala',
        chat='The pilot is live, record it', project='Harbourline Fleet Tracker', tag=('ok', 'DONE'),
        turns=[
            ('you', 'The pilot is live, record it.'),
            ('ai', [
                ('steps', [('Check the signed baseline', 'Agreed with Harbourline'),
                           ('Find the milestone in the plan', 'Pilot live · due Mon 12 Apr 2027'),
                           ('Check its billing stage', 'Pilot live · 40% of the SOW')]),
                ('p', 'This milestone bills a stage, so I need proof. Is there a project record that shows it, or do you have a PDF from Harbourline?'),
                ('replies', ['I have a PDF', 'There’s a project record']),
            ]),
            ('you', 'Here’s Adaora’s sign-off.', [('harbourline-pilot-signoff.pdf', 'PDF · 1 page')]),
            ('ai', [
                ('steps', [('Read the PDF', '1 page, signed by Adaora Nwosu'),
                           ('Match it to Pilot live', 'Dated 12 Apr 2027')]),
                ('p', 'That matches. Check it, then mark it complete.'),
                ('card', dict(title='Complete a milestone', k='CHECK IT, THEN COMPLETE', rows=[
                    ('Milestone', 'Pilot live', 'THE PLAN'),
                    ('Planned date', 'Mon 12 Apr 2027', 'THE PLAN'),
                    ('Billing stage', 'Pilot live · 40% of the SOW', 'THE SOW',
                     '“Pilot live · 40%.” (the billing split in the plan). The signed SOW splits billing into three stages; this is the second.'),
                    ('Evidence', 'harbourline-pilot-signoff.pdf, signed by Adaora Nwosu', 'YOUR UPLOAD',
                     'Harbourline’s own sign-off comes from outside PSL, so the PDF is the proof.'),
                ], buttons=[('pri', 'Mark it complete'), ('sec', 'Change something')],
                    note='Records completion and queues the handoff to Finance. Invoicing stays separate.')),
            ]),
            ('sys', 'YOU PRESSED MARK IT COMPLETE · 15:20'),
            ('ai', [
                ('done', '<b>Complete.</b> Pilot live is marked done on Harbourline Fleet Tracker.', 'Show my work'),
                ('p', 'Finance has been told this milestone bills a stage. They prepare and decide the invoice themselves.'),
                ('p', 'Next milestone: full rollout, due Fri 21 May 2027.'),
            ]),
        ]),
    dict(
        id='T10-2-pause', title='Pause a piece of work', user='camala',
        chat='Pause the weekly report', project='Harbourline Fleet Tracker', tag=('wait', 'PAUSED'),
        turns=[
            ('you', 'Pause the weekly report.'),
            ('ai', [
                ('p', 'You have two weekly reports in progress. Which one?'),
                ('opts', [('HF', 'Harbourline Fleet Tracker', 'Week of 7 to 11 Dec · The update, with you', False, 'Choose Harbourline'),
                          ('OF', 'Ogun Fresh Farms · Pilot', 'Week of 7 to 11 Dec · With the PMO Lead for review', False, 'Choose Ogun')]),
            ]),
            ('you', 'Harbourline. The client has asked us to wait.'),
            ('ai', [
                ('p', 'Pause it? Anything already done stays recorded.'),
                ('card', dict(title='Pause work', k='CHECK IT, THEN PAUSE', rows=[
                    ('Work', 'Harbourline weekly report · week of 7 to 11 Dec', 'YOUR WORK',
                     '“Pause the weekly report.” You are the PM who owns this work.'),
                    ('Action', 'Pause', 'FROM YOU'),
                ], buttons=[('pri', 'Pause it'), ('sec', 'Change something')],
                    note='Pauses background steps. Nothing already recorded is undone.')),
            ]),
            ('sys', 'YOU PRESSED PAUSE IT · 10:15'),
            ('ai', [
                ('done', '<b>Paused.</b> The Harbourline weekly report is on hold at The update.', 'Open the work'),
                ('p', 'You can resume it any time. Say “Resume it” and I’ll bring it back.'),
            ]),
        ]),
    dict(
        id='T10-91-cant', title='Can’t: the PMO Lead asks to complete a milestone', user='kosi',
        chat='Mark Pilot live as complete', project='Harbourline Fleet Tracker', tag=None,
        turns=[
            ('you', 'Mark Pilot live as complete on Harbourline.'),
            ('ai', [
                ('p', 'You can’t mark milestones complete on Harbourline Fleet Tracker. <b>Camala Chelsea</b>, the project’s PM, does.'),
                ('box', dict(icon='lock', k='COMPLETE A MILESTONE · NOT YOURS TO DO', title='Pilot live · due Mon 12 Apr 2027',
                             lines=[('', 'Billing stage: Pilot live · 40% of the SOW'),
                                    ('', '<span class="tag t-wait">WAITING ON CAMALA CHELSEA</span>')],
                             buttons=[('sec', 'Let Camala know'), ('link', 'Open the milestone')])),
                ('p', 'Shall I let her know it’s ready? It sends her an internal reminder only.'),
            ]),
            ('you', 'Show me the Kano Agro board paper.'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you the milestones on Harbourline. Want that list?'),
                ('replies', ['Harbourline milestones']),
            ]),
        ]),
]
