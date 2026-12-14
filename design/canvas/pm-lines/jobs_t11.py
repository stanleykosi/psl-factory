"""T11 · Questions Tola answers (ASSISTANT-PM-JOBS.md "Questions Tola answers" and "General rules")."""

GROUP = 'T11 · Tola: Questions'

JOBS = [
    dict(
        id='T11-1-waiting', title='What’s waiting on me, and what am I waiting on', user='camala',
        chat='What’s waiting on me?', project=None, tag=None,
        turns=[
            ('you', 'What’s waiting on me?'),
            ('ai', [
                ('p', 'Three things are in your hands, on two projects. Nothing is blocked.'),
                ('table', ['PROJECT', 'WHAT', 'STATE'], [
                    ['Harbourline Fleet Tracker', 'Confirm the plan', 'Your turn'],
                    ['Harbourline Fleet Tracker', 'Follow up Adaora on the escalation', 'Your turn · due Mon 14 Dec'],
                    ['Ogun Fresh Farms · Pilot', 'Record the minutes send', 'Your turn'],
                ]),
                ('p', '<a href="#" class="lnk">Open My work</a>'),
            ]),
            ('you', 'And what am I waiting on?'),
            ('ai', [
                ('p', 'Three things are with other people:'),
                ('table', ['WAITING ON', 'FOR', 'SINCE'], [
                    ['Adaora Nwosu · Harbourline', 'Reply to the sign-off escalation', 'Wed 9 Dec'],
                    ['Adaora Nwosu · Harbourline', 'Answer on change request CR-001', 'Fri 27 Nov'],
                    ['Kosisochukwu Eze · PMO Lead', 'Review of the Ogun weekly report', 'Fri 11 Dec'],
                ]),
                ('p', '<a href="#" class="lnk">Open waiting on others</a>'),
            ]),
        ]),
    dict(
        id='T11-2-where', title='Where is it, and what’s late', user='camala',
        chat='Where is the escalation?', project=None, tag=None,
        turns=[
            ('you', 'Where is the Harbourline escalation?'),
            ('ai', [
                ('box', dict(icon='flag', k='HARBOURLINE ESCALATION · SIGN-OFF DELAY', title='Send and confirm',
                             lines=[('Now', 'Sent Wed 9 Dec. Waiting for Adaora’s reply.'),
                                    ('Next', 'You, Camala Chelsea: follow up on Mon 14 Dec'),
                                    ('Done', 'Raised · Decided · Drafted · Reviewed')],
                             buttons=[('link', 'Open the escalation')])),
            ]),
            ('you', 'What’s late on Harbourline?'),
            ('ai', [
                ('p', 'Four things, as of Mon 14 Dec:'),
                ('table', ['WHAT', 'LATE BECAUSE', 'DATE'], [
                    ['Milestone: Driver app screens signed off', 'Open, 10 days late', 'Due Fri 4 Dec'],
                    ['Action: send updated screens to Adaora', 'Not marked done', 'Due Fri 11 Dec'],
                    ['Issue: API access for the dispatch system', 'Open, owned by Seyi Okafor', 'Since Wed 2 Dec'],
                    ['Change request CR-001', 'No answer from Harbourline', 'Since Fri 27 Nov'],
                ]),
                ('p', '<a href="#" class="lnk">Open Harbourline Fleet Tracker</a>'),
            ]),
        ]),
    dict(
        id='T11-3-agreed', title='What did the client agree last meeting', user='camala',
        chat='What did Adaora agree on Tuesday?', project=None, tag=None,
        turns=[
            ('you', 'What did Adaora agree on Tuesday?'),
            ('ai', [
                ('p', 'From the confirmed minutes of the steering call, Tue 8 Dec, the meeting agreed:'),
                ('box', dict(icon='notes', k='DECISIONS · 3', title='Steering call · Tue 8 Dec',
                             lines=[('', 'The pilot stays in April 2027, with full rollout in May 2027.'),
                                    ('', 'The driver app is built first, the dashboard second.'),
                                    ('', 'Drivers use their own Android phones, so no tablets are bought.')])),
                ('p', 'Harbourline owns these actions:'),
                ('table', ['OWNER', 'ACTION', 'DUE'], [
                    ['Adaora Nwosu', 'Confirm which depot hosts the April pilot', 'Fri 18 Dec'],
                    ['Emeka Obi', 'Send the tracker device numbers for the 42 pilot vehicles', 'Wed 16 Dec'],
                    ['Seyi Okafor', 'Name who is responsible for dispatch system access', 'Fri 18 Dec'],
                ]),
                ('p', '<a href="#" class="lnk">Open the minutes</a>'),
            ]),
        ]),
    dict(
        id='T11-4-bids', title='Which bids close soon, and show the bid', user='kosi',
        chat='Which bids are due this week?', project=None, tag=None,
        turns=[
            ('you', 'Which bids are due this week?'),
            ('ai', [
                ('p', 'Two bids close this week:'),
                ('table', ['BID', 'CLOSES', 'PM'], [
                    ['Harbourline Fleet Tracker<br>Costing', 'Fri\u00a018\u00a0Dec, 17:00', 'Camala Chelsea'],
                    ['Lagos Metro Pharmacies<br>Costing', 'Thu\u00a017\u00a0Dec, 12:00', 'Ngozi Okafor'],
                ]),
                ('p', '<a href="#" class="lnk">Open the bids</a>'),
            ]),
            ('you', 'Show me the Harbourline bid document.'),
            ('ai', [
                ('box', dict(icon='doc', k='RECEIVED BID', title='Harbourline Fleet Tracker',
                             lines=[('Reference', 'HFF-RFP-2026-014'),
                                    ('Deadline', 'Fri 18 Dec 2026, 17:00 Lagos time'),
                                    ('File', 'HFF-RFP-2026-014.pdf · PDF · 22 pages')],
                             buttons=[('sec', 'Download the RFP'), ('link', 'Open the bid')])),
            ]),
        ]),
    dict(
        id='T11-5-fails', title='When it goes wrong: record changed, reader down', user='camala',
        chat='Weekly update, then a transcript', project='Harbourline Fleet Tracker', tag=None,
        turns=[
            ('you', 'Send the weekly update for review.'),
            ('sys', 'YOU PRESSED SEND FOR REVIEW · 09:40'),
            ('ai', [
                ('stop', 'Nothing was recorded. Someone changed this while we were talking.'),
                ('p', 'Harbourline answered change request CR-001 this morning, so the Scope line is different. Here is the new version. Do you still want to confirm?'),
                ('card', dict(title='Weekly update · 7 to 11 Dec', k='CHANGED SINCE I LAST SHOWED IT', rows=[
                    ('Scope', '<b>Green</b> · No scope changes. CR-001 was answered by Harbourline on Fri 11 Dec.', 'CHANGES',
                     '“CR-001: answered by Harbourline.” (changes, Fri 11 Dec). Before, it said the change was still waiting.'),
                    ('Everything else', 'As you confirmed it: Schedule Amber, Client engagement Red, Quality and Budget Green', 'AS BEFORE'),
                ], buttons=[('pri', 'Yes, send for review'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time. Sends it to the PMO Lead for review.')),
            ]),
            ('you', 'Yes. Also, add the transcript from the 11 Dec call.', [('harbourline-call-11dec.docx', 'Word · 4 pages')]),
            ('ai', [
                ('stop', 'I can’t read the document right now.'),
                ('p', 'You can type the details and I’ll still record them. I won’t guess anything from the file. Who was there, and what was decided?'),
                ('replies', ['Type the details', 'Try again later']),
            ]),
        ]),
]
