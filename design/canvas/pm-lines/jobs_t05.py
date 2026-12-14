"""T05 · Issues (ASSISTANT-PM-JOBS.md section 5)."""

GROUP = 'T5 · Tola: Issues'

PROJECT = 'Harbourline Fleet Tracker'
ISSUE = 'Business Central test access not yet available'
CLIENT_EMAIL = ('Harbourline-BC-test-access-email.pdf', 'PDF · 1 page')
FIX_PROOF = ('Business-Central-test-company-ready.pdf', 'PDF · 1 page')

JOBS = [
    dict(
        id='T05-1-log', title='Log an issue from a client email', user='camala',
        chat='Log the Business Central issue', project=PROJECT, tag=('wait', 'WAITING ON TUNDE BAKARE'),
        turns=[
            ('you', 'Here’s an email from Adaora about Business Central, log it.', [CLIENT_EMAIL]),
            ('ai', [
                ('steps', [('Read the email', '1 page · from Adaora Nwosu'),
                           ('Check it isn’t already logged', 'No matching issue'),
                           ('Fill the title, severity, area and fix date', '4 of 4 filled'),
                           ('Check what it touches in the plan', 'Integrations and alerts tested, 26 Mar 2027')]),
                ('p', 'I’d call this <b>Low</b>, because the first integration work is in March. Who should own it: Tunde Bakare, the Senior Developer or the Infrastructure Engineer?'),
                ('replies', ['Tunde Bakare', 'Senior Developer', 'Infrastructure Engineer']),
            ]),
            ('you', 'Tunde. And make it Medium, the vendor date is open-ended.'),
            ('ai', [
                ('card', dict(title='New issue', k='CHECK IT, THEN LOG', rows=[
                    ('Title', ISSUE, 'CLIENT EMAIL'),
                    ('Severity', 'Medium · Changed, was Low', 'FROM YOU',
                     'Tola said Low. You raised it because the vendor date is open-ended, and integrations feed the alerts milestone. “Integrations and alerts tested is planned for 26 Mar 2027.”'),
                    ('Area', 'Integrations', 'CLIENT EMAIL'),
                    ('Owner', 'Tunde Bakare, CTO', 'FROM YOU'),
                    ('Fix needed by', '15 Jan 2027', 'EMAIL + TOLA'),
                    ('What it affects', 'Integrations and alerts tested, 26 Mar 2027', 'THE PLAN'),
                ], buttons=[('pri', 'Log the issue'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time. Asks Tunde Bakare to acknowledge. Nothing to upload; the email is the source.')),
            ]),
            ('sys', 'YOU PRESSED LOG THE ISSUE · 10:20'),
            ('ai', [
                ('done', '<b>Issue logged.</b> Medium · Integrations · fix needed by 15 Jan 2027.', 'Go to the issue'),
                ('p', 'I’ve asked Tunde Bakare to acknowledge it and say when it will be fixed. I’ll show you his answer here.'),
            ]),
        ]),
    dict(
        id='T05-2-owner', title='The owner reports the fix', user='tunde',
        chat='The access works now', project=PROJECT, tag=('wait', 'WAITING ON CAMALA CHELSEA'),
        turns=[
            ('you', 'The Business Central access works now, mark it resolved. Here’s the client’s email.', [FIX_PROOF]),
            ('ai', [
                ('steps', [('Find your issue', ISSUE),
                           ('Check you acknowledged it', 'Yes, on 10 Dec'),
                           ('Read the email', 'Test company ready · login attached')]),
                ('p', 'Did the test login work for the team?'),
                ('replies', ['Yes, the Senior Developer tried it', 'Not yet tested']),
            ]),
            ('you', 'Yes, the Senior Developer tried it.'),
            ('ai', [
                ('card', dict(title='Report the fix', k='CHECK IT, THEN RECORD', rows=[
                    ('Acknowledged', 'Yes · Tunde Bakare, 10 Dec', 'ALREADY RECORDED'),
                    ('Progress', 'The vendor set up the test company. Access was emailed to the team. Login confirmed by the Senior Developer.', 'EMAIL + YOU'),
                    ('Fix date', '14 Jan 2027 · 1 day before the 15 Jan target', 'EMAIL',
                     'The client’s email is dated 14 Jan and says the test company is ready. “Your Business Central test company is ready. Login details are attached.”'),
                    ('Proof', 'Business-Central-test-company-ready.pdf', 'UPLOADED'),
                ], buttons=[('pri', 'Report the fix'), ('sec', 'Change something')],
                    note='Records Tunde Bakare and the time. Camala Chelsea is asked to check it is resolved.')),
            ]),
            ('sys', 'YOU PRESSED REPORT THE FIX · 14 JAN 09:12'),
            ('ai', [
                ('done', '<b>Fix reported.</b> Your report and proof are with the issue.', 'Go to the issue'),
                ('p', 'Next, Camala Chelsea, the project’s PM, checks it is resolved and closes it.'),
            ]),
        ]),
    dict(
        id='T05-3-close', title='Close the issue', user='camala',
        chat='Close the Business Central issue', project=PROJECT, tag=('ok', 'CLOSED'),
        turns=[
            ('you', 'Close the Business Central issue.'),
            ('ai', [
                ('steps', [('Read Tunde’s report', 'Fix reported 14 Jan'),
                           ('Check it against the client’s email', 'They agree'),
                           ('Count the days open', '36 days'),
                           ('Check the milestone dates', 'Unchanged')]),
                ('p', 'Tunde says the test company is ready and the login works. Is it resolved?'),
                ('replies', ['Yes, it’s resolved', 'Not yet, send it back']),
            ]),
            ('you', 'Yes, it’s resolved.'),
            ('ai', [
                ('card', dict(title='Close the issue', k='CHECK IT, THEN CLOSE', rows=[
                    ('Timeline', 'Logged by Camala Chelsea, 9 Dec · acknowledged by Tunde Bakare, 10 Dec · fix reported, 14 Jan', 'ISSUE HISTORY'),
                    ('Verified', 'The owner’s report and the client’s email agree', 'EMAIL + REPORT',
                     'I compared Tunde’s report with the email already attached to the issue. “Your Business Central test company is ready. Login details are attached.”'),
                    ('Open for', '36 days', 'ISSUE HISTORY'),
                    ('Fixed on', '14 Jan 2027 · 1 day early', 'OWNER’S REPORT'),
                ], buttons=[('pri', 'Close the issue'), ('sec', 'Send it back to Tunde')],
                    note='Records Camala Chelsea and the time. The issue is closed and kept in the project history.')),
            ]),
            ('sys', 'YOU PRESSED CLOSE THE ISSUE · 14 JAN 10:05'),
            ('ai', [
                ('done', '<b>Closed.</b> The issue is kept in the project history. Milestone dates are unchanged.', 'Go to the issue'),
            ]),
        ]),
    dict(
        id='T05-91-cant', title='Can’t: someone without the role asks', user='kosi',
        chat='Resolve the Business Central issue', project=PROJECT, tag=None,
        turns=[
            ('you', 'The Business Central access works now, mark it resolved.'),
            ('ai', [
                ('p', 'You can’t report on this issue. <b>Tunde Bakare</b>, CTO, owns it.'),
                ('box', dict(icon='lock', k='REPORT ON AN ISSUE · NOT YOURS TO DO', title=ISSUE,
                             lines=[('', 'Medium · Integrations · fix needed by 15 Jan 2027'),
                                    ('', '<span class="tag t-wait">WAITING ON TUNDE BAKARE</span>')],
                             buttons=[('sec', 'Remind Tunde Bakare'), ('link', 'Go to the issue')])),
                ('p', 'Shall I remind him? It sends him an internal reminder only.'),
            ]),
            ('you', 'What issues are open on the Kano Agro project?'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you the open issues on projects you work on. Want the list?'),
                ('replies', ['Open issues I can see']),
            ]),
        ]),
]
