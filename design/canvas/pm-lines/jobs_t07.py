"""T07 · Meeting minutes (ASSISTANT-PM-JOBS.md section 7)."""
from assistant_kit import USERS

USERS['ngozi'] = ('Ngozi Okafor', 'PM')

GROUP = 'T7 · Tola: Meeting minutes'

TRANSCRIPT = ('harbourline-steering-call-8dec.docx', 'Word · 6 pages')

JOBS = [
    dict(
        id='T07-1-transcript', title='Start minutes from a transcript', user='camala',
        chat='Minutes of the steering call', project='Harbourline Fleet Tracker', tag=('work', 'READING'),
        turns=[
            ('you', 'Can you draft the minutes of the steering call? Here’s the transcript.', [TRANSCRIPT]),
            ('ai', [
                ('steps', [('Read the transcript', '6 pages, 41 minutes'),
                           ('Match it to the meeting invite', 'Steering call · Tue 8 Dec 2026'),
                           ('Find who was there', '2 from PSL, 2 from Harbourline')]),
                ('p', 'Got it. Are these minutes going to Harbourline, or are they for PSL only?'),
                ('replies', ['For Harbourline', 'PSL only']),
            ]),
            ('you', 'For Harbourline.'),
            ('ai', [
                ('p', 'Thanks. Here is what I’ll start from. Check it, then start the minutes.'),
                ('card', dict(title='Start the minutes', k='CHECK IT, THEN START', rows=[
                    ('Meeting', 'Steering call · Tue 8 Dec 2026', 'INVITE'),
                    ('Source file', 'harbourline-steering-call-8dec.docx', 'YOUR UPLOAD'),
                    ('Length', '6 pages · 41 minutes', 'THE FILE'),
                    ('From PSL', 'Camala Chelsea, Kosisochukwu Eze', 'TRANSCRIPT'),
                    ('From Harbourline', 'Adaora Nwosu, Emeka Obi', 'TRANSCRIPT',
                     '“Adaora Nwosu and Emeka Obi joined from Harbourline.” (transcript, page 1, 00:00:41)'),
                    ('Who they are for', 'Harbourline', 'FROM YOU'),
                ], buttons=[('pri', 'Start the minutes'), ('sec', 'Change something')],
                    note='Nothing is recorded until you confirm the next station.')),
            ]),
            ('sys', 'YOU PRESSED START THE MINUTES · 09:02'),
            ('ai', [
                ('done', '<b>Started.</b> I’m reading the transcript for decisions and actions.', 'Open work'),
                ('p', 'I’ll tell you here when my suggestions are ready. Then you confirm what the meeting agreed.'),
            ]),
        ]),
    dict(
        id='T07-2-actions', title='Confirm decisions and actions', user='camala',
        chat='What did Tola find in the steering call?', project='Harbourline Fleet Tracker', tag=('work', 'DRAFTING'),
        turns=[
            ('you', 'What did Tola find in the steering call?'),
            ('ai', [
                ('p', 'The meeting agreed <b>3 decisions</b>: the pilot stays in April 2027, the driver app is built first, '
                      'and drivers use their own Android phones. I found <b>7 actions</b>:'),
                ('table', ['ACTION', 'OWNER', 'DUE'], [
                    ['Send the updated driver app screens to Adaora for sign-off', 'UI/UX Designer · PSL', 'Fri 11 Dec'],
                    ['Update the plan with the revised dashboard dates', 'Camala Chelsea · PSL', 'Thu 10 Dec'],
                    ['Send the tracker device numbers for the 42 pilot vehicles', 'Emeka Obi · Harbourline', 'Wed 16 Dec'],
                    ['Confirm which depot hosts the April pilot', 'Adaora Nwosu · Harbourline', 'Fri 18 Dec'],
                    ['Book the April pilot slot', 'Infrastructure Engineer · PSL', 'Mon 14 Dec'],
                    ['Name who is responsible for dispatch system access', '<b>No owner yet</b>', 'Fri 18 Dec'],
                    ['Order tablets for the drivers', 'Nobody took this on', '—'],
                ]),
                ('p', 'Who owns <b>dispatch system access</b>? Nobody was named at the meeting.'),
                ('replies', ['Seyi Okafor · Harbourline', 'Someone at PSL', 'Leave it open']),
            ]),
            ('you', 'Seyi Okafor, he runs their IT. And drop the tablets, nobody took them on.'),
            ('ai', [
                ('card', dict(title='Confirm the meeting', k='CHECK IT, THEN CONFIRM', rows=[
                    ('Meeting', 'Steering call · Tue 8 Dec 2026', 'TRANSCRIPT'),
                    ('Decisions', '3: pilot stays in April 2027 · driver app first · drivers use own phones', 'TRANSCRIPT'),
                    ('Actions kept', '6, each with an owner and a due date', 'TRANSCRIPT'),
                    ('Dropped', '“Order tablets for the drivers”', 'FROM YOU'),
                    ('Owned by PSL', '3', 'TRANSCRIPT'),
                    ('Owned by Harbourline', '3, including Seyi Okafor for dispatch access', 'TRANSCRIPT',
                     'You said: “Seyi Okafor, he runs their IT.” Nobody at the meeting took this on, so the owner is yours to name.'),
                ], buttons=[('pri', 'Confirm decisions and actions'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time and creates the listed actions.')),
            ]),
            ('sys', 'YOU PRESSED CONFIRM DECISIONS AND ACTIONS · 09:21'),
            ('ai', [
                ('done', '<b>Recorded.</b> 3 decisions and 6 actions are on Harbourline Fleet Tracker.', 'Open the actions'),
                ('p', 'Next I draft the minutes for you to edit. Then Kosisochukwu Eze, PMO Lead, reviews them.'),
            ]),
        ]),
    dict(
        id='T07-3-review', title='Review the minutes', user='kosi',
        chat='Harbourline steering minutes', project='Harbourline Fleet Tracker', tag=('ok', 'APPROVED'),
        turns=[
            ('you', 'Show me the Harbourline steering minutes.'),
            ('ai', [
                ('p', 'Camala sent these for review at 09:05. She made <b>2 changes</b> to my draft. The rest is as I wrote it.'),
                ('table', ['SECTION', 'WHAT CHANGED'], [
                    ['Pilot plan', 'Tola wrote “Harbourline will confirm the pilot depot soon”. Camala made it “by 18 December”.'],
                    ['Update the plan (due)', 'Tola wrote Fri 11 Dec. Camala made it Thu 10 Dec.'],
                ]),
                ('p', 'What did you check, and why are you deciding this?'),
            ]),
            ('you', 'I checked the dates and owner names against the transcript. They match, so I’m approving.'),
            ('ai', [
                ('card', dict(title='Steering call minutes · Tue 8 Dec', k='CHECK IT, THEN DECIDE', rows=[
                    ('Attendees', 'Camala Chelsea, Kosisochukwu Eze (PSL); Adaora Nwosu, Emeka Obi (Harbourline)', 'TOLA'),
                    ('Design sign-off', 'Screens close to final; larger delivery buttons to come on Fri 11 Dec', 'TOLA'),
                    ('Pilot plan', 'Pilot stays in April 2027; depot confirmed by 18 December', 'CAMALA CHANGED',
                     'Adaora, 00:36:40: “Give me until the eighteenth to confirm the depot.”'),
                    ('Decisions', '3, as confirmed', 'MINUTES STATION'),
                    ('Actions', '6: 3 for PSL, 3 for Harbourline', 'MINUTES STATION'),
                    ('Your reason', 'Dates and owners match the transcript.', 'FROM YOU'),
                ], buttons=[('ok', 'Approve'), ('ret', 'Return with a reason')],
                    note='Records Kosisochukwu Eze and the time. Return goes back to Camala with your reason.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE · 09:48'),
            ('ai', [
                ('done', '<b>Approved.</b> Camala Chelsea can now send the minutes to Harbourline.', 'Open the minutes'),
                ('p', 'Camala sends them herself, then records who got them. I’ve told her.'),
            ]),
        ]),
    dict(
        id='T07-4-sent', title='Record that the minutes were sent', user='camala',
        chat='I’ve sent the minutes', project='Harbourline Fleet Tracker', tag=('ok', 'SENT'),
        turns=[
            ('you', 'I’ve sent the minutes to Adaora.'),
            ('ai', [
                ('p', 'Thanks. For the record, I have these people down. Tell me if anyone is missing.'),
                ('table', ['PERSON', 'WHY'], [
                    ['Adaora Nwosu · Harbourline', 'Attended'],
                    ['Emeka Obi · Harbourline', 'Attended; owns 1 action'],
                    ['Seyi Okafor · Harbourline', 'Owns 1 action; not at the meeting'],
                    ['Kosisochukwu Eze · PSL', 'Reviewed the minutes'],
                ]),
                ('p', 'How did you send them?'),
                ('replies', ['Email', 'WhatsApp', 'Both']),
            ]),
            ('you', 'Email, this morning, 9 Dec. All of them.'),
            ('ai', [
                ('card', dict(title='Minutes sent', k='CHECK IT, THEN RECORD', rows=[
                    ('Sent to', 'Adaora Nwosu, Emeka Obi, Seyi Okafor (Harbourline) · Kosisochukwu Eze (PSL copy)', 'ATTENDEES',
                     'Tola chose the attendees and each client action owner. You said: “All of them.”'),
                    ('Channel', 'Email', 'FROM YOU'),
                    ('Address', 'Each person’s address from the project contacts', 'CONTACTS'),
                    ('Date', 'Wed 9 Dec 2026', 'FROM YOU'),
                ], buttons=[('pri', 'Record the send'), ('sec', 'Change something')],
                    note='Records Camala Chelsea, the time and who it went to. This step sends no message.')),
            ]),
            ('sys', 'YOU PRESSED RECORD THE SEND · 10:06'),
            ('ai', [
                ('done', '<b>Recorded.</b> The minutes went to 3 people at Harbourline on Wed 9 Dec. The actions have started their clocks.', 'Go to the minutes'),
                ('p', 'First due is Emeka Obi’s tracker list on Wed 16 Dec. If Adaora replies to the minutes, tell me and I’ll record what she said.'),
            ]),
        ]),
    dict(
        id='T07-91-cant', title='Can’t: another PM asks to record a meeting', user='ngozi',
        chat='Add a transcript to Harbourline', project=None, tag=None,
        turns=[
            ('you', 'Draft the minutes of Tuesday’s call on Harbourline, here are the notes.'),
            ('ai', [
                ('p', 'You can’t record meetings on Harbourline Fleet Tracker. <b>Camala Chelsea</b>, the project’s PM, does.'),
                ('box', dict(icon='lock', k='RECORD A MEETING · NOT YOURS TO DO', title='Harbourline Fleet Tracker',
                             lines=[('', 'Steering call · Tue 8 Dec 2026'),
                                    ('', '<span class="tag t-wait">WAITING ON CAMALA CHELSEA</span>')],
                             buttons=[('sec', 'Let Camala know'), ('link', 'Open the project')])),
                ('p', 'Shall I let her know it’s ready? It sends her an internal reminder only.'),
            ]),
            ('you', 'Show me the minutes from the Kano Agro call last month.'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you the minutes on projects you manage. Want the list?'),
                ('replies', ['My projects’ minutes']),
            ]),
        ]),
]
