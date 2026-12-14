"""T02 · Costing and its approvals (ASSISTANT-PM-JOBS.md section 2)."""
from assistant_kit import USERS

GROUP = 'T2 · Tola: Costing and approvals'

HFF = 'Harbourline Fleet Tracker'
AWARD = ('Harbourline-award-letter.pdf', 'PDF · 184 KB')
SENT = ('SOW-sent-email-16-Dec.pdf', 'PDF · 96 KB')
SIGNED = ('Harbourline-Fleet-Tracker-SOW-signed.pdf', 'PDF · 1.2 MB')

JOBS = [
    dict(
        id='T02-1-scope', title='Confirm the scope', user='camala',
        chat='Harbourline scope', project=HFF, tag=('ok', 'DONE'),
        turns=[
            ('you', 'Change customer tracking to SMS/WhatsApp link, then save the scope.'),
            ('ai', [
                ('steps', [('Read the bid’s requirements', 'RFP sections 3 to 5'),
                           ('Draft the design and development deliverables', '2 + 4 lines'),
                           ('List the core modules and what is out of scope', '5 + 3 lines'),
                           ('Apply your change', 'Customer delivery tracking · 1 line')]),
                ('p', 'Here is the scope with your change. Nothing else moved. Check it, then confirm.'),
                ('card', dict(title='Scope', k='CHECK IT, THEN CONFIRM', rows=[
                    ('Design deliverables', '2 lines: Driver app screens · Dispatcher dashboard screens', 'RFP §3'),
                    ('Development deliverables', '4 lines, 1 changed: Customer delivery tracking — SMS/WhatsApp link, ETA',
                     'RFP §4 + YOU', 'Changed · was “SMS link, ETA”. You asked for an SMS/WhatsApp link at 09:38. '
                                     'The RFP says “customers receive a tracking link” (§4).'),
                    ('Core modules', '5 lines: Routing and dispatch · Proof of delivery · Temperature monitoring · Notifications · Reporting', 'RFP §4'),
                    ('Out of scope', '3 lines: Replacing the order system · Buying GPS trackers and sensors · iPhone driver app in phase 1', 'RFP §5'),
                ], buttons=[('pri', 'Confirm scope'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time when you confirm. Nothing to upload.')),
            ]),
            ('sys', 'YOU PRESSED CONFIRM SCOPE · 09:41'),
            ('ai', [
                ('done', '<b>Scope recorded</b> as a new version. 2 design lines, 4 development lines, 5 modules, 3 out of scope.', 'Go to the scope'),
                ('p', 'Next are the estimates. I’ll draft the team and days from this scope. A changed scope needs fresh estimates, so I won’t reuse the old ones.'),
            ]),
        ]),
    dict(
        id='T02-2-estimates', title='Confirm the estimates and milestones', user='camala',
        chat='Harbourline estimate', project=HFF, tag=('ok', 'DONE'),
        turns=[
            ('you', 'Propose the estimate. Make it one developer for 60 days.'),
            ('ai', [
                ('steps', [('Read the confirmed scope', '4 development lines · 5 modules'),
                           ('Match roles to the rate card', '7 roles'),
                           ('Draft days for each role', 'Developer changed to 1 × 60'),
                           ('Check the running costs', 'Hosting and messaging found')]),
                ('p', 'The team is ready. I have not drafted milestones yet. Add your own, or shall I plan them from the scope?'),
                ('replies', ['Plan them for me', 'I’ll add my own']),
            ]),
            ('you', 'Plan them for me.'),
            ('ai', [
                ('card', dict(title='Estimate', k='CHECK IT, THEN CONFIRM', rows=[
                    ('Team', 'PM/BA 1 × 60 = 60 d · Senior Developer 1 × 50 = 50 d · Developer 1 × 60 = 60 d (was 2 × 40) · '
                             'UI/UX 1 × 25 = 25 d · QA Tester 1 × 30 = 30 d · Infrastructure 1 × 10 = 10 d · Security 1 × 8 = 8 d',
                     'SCOPE + YOU'),
                    ('Running costs', 'Cloud hosting ₦450,000 · SMS/WhatsApp ₦300,000', 'RATE CARD'),
                    ('Milestones', 'Design and setup, weeks 1–2 · Core build, weeks 3–7 · Integrations and alerts, weeks 8–10 · '
                                   'Test and pilot readiness, weeks 11–12', 'TOLA’S PLAN'),
                    ('Team days', '243 days, was 263', 'CALCULATED'),
                    ('Team cost', '₦20,490,000 + running costs ₦750,000 = ₦21,240,000', 'RATE CARD'),
                    ('Length', 'About 12 weeks', 'ESTIMATE',
                     'Longest role is 60 days; a week is 5 working days. One developer for 60 days builds the app and the '
                     'dashboard one after the other, so the length stays at about 12 weeks.'),
                ], buttons=[('pri', 'Confirm estimate'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time when you confirm. Nothing to upload.')),
            ]),
            ('sys', 'YOU PRESSED CONFIRM ESTIMATE · 11:05'),
            ('ai', [
                ('done', '<b>Estimate saved.</b> Costing is working out the cost from the rate card.', 'Go to the estimates'),
                ('p', 'Next, you choose the price and the billing split. I’ll show the three price levels when the cost is ready.'),
            ]),
        ]),
    dict(
        id='T02-3-price-split', title='Choose the price and billing split', user='camala',
        chat='Send the price for approval', project=HFF, tag=('ok', 'SENT FOR APPROVAL'),
        turns=[
            ('you', 'Send the price for approval.'),
            ('ai', [
                ('steps', [('Check Costing is done', 'Total cost ₦23,289,000'),
                           ('Work out the three price levels', 'From PSL’s costing rule'),
                           ('Look for a billing template', 'None set up')]),
                ('p', 'Costing is done. The total cost is <b>₦23,289,000</b>. Which price level do you want to offer?'),
                ('table', ['Level', 'Margin on cost', 'Price'],
                 [['Standard', '20%', '₦27,946,800'], ['Baseline', '15%', '₦26,782,350'], ['Floor', '10%', '₦25,617,900']]),
                ('replies', ['Standard', 'Baseline', 'Floor']),
            ]),
            ('you', 'Standard'),
            ('ai', [
                ('p', 'Standard it is. PSL has no billing template, so the split is PSL to confirm. What share does each stage get? '
                      'They must add to 100%: contract signed, pilot live, full rollout.'),
            ]),
            ('you', '30, 40, 30'),
            ('ai', [
                ('card', dict(title='Price and billing split', k='CHECK IT, THEN SEND', rows=[
                    ('Price', 'Standard · ₦27,946,800', 'YOU', 'You chose Standard at 11:32. Baseline and Floor are lower prices, not chosen.'),
                    ('Billing stages', 'Contract signed 30% ₦8,384,040 · Pilot live (April 2027) 40% ₦11,178,720 · '
                                       'Full rollout (May 2027) 30% ₦8,384,040', 'YOU'),
                    ('Total', '100% · ₦27,946,800', 'CHECKED'),
                    ('Internal, never shown to the client', 'Total cost ₦23,289,000 · margin ₦4,657,800 (20% on cost)', 'COSTING'),
                ], buttons=[('pri', 'Send for approval'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time. Goes to the approvers in turn.')),
            ]),
            ('sys', 'YOU PRESSED SEND FOR APPROVAL · 11:34'),
            ('ai', [
                ('done', '<b>Sent for approval.</b> Standard price ₦27,946,800, billed 30 / 40 / 30.', 'Go to the billing split'),
                ('p', 'It goes to the PMO Lead, then Finance, then the CEO. Kosisochukwu Eze, PMO Lead, is first. I’ve told them it’s ready.'),
            ]),
        ]),
    dict(
        id='T02-4-approve-price', title='Approve the price and billing split', user='kosi',
        chat='Approvals waiting', project=HFF, tag=('ok', 'APPROVED'),
        turns=[
            ('you', 'What’s waiting for my approval?'),
            ('ai', [
                ('p', 'One thing: the <b>price and billing split</b> on Harbourline Fleet Tracker, proposed by Camala Chelsea. '
                      'It is your turn as PMO Lead.'),
                ('p', 'Before I show it: what did you check, and why are you deciding this? A note is needed.'),
            ]),
            ('you', 'I checked the margin against the costing rule and the 30/40/30 split adds to 100. Standard price is within what we offer.'),
            ('ai', [
                ('p', 'Thanks. Here is what you would be approving. I make no recommendation. The decision is yours.'),
                ('card', dict(title='Approve the price and billing split', k='YOUR APPROVAL IS NEEDED', rows=[
                    ('Price', 'Standard · +20% · ₦27,946,800', 'PROPOSAL'),
                    ('Billing split', 'Contract signed 30% · Pilot live (April 2027) 40% · Full rollout (May 2027) 30%', 'PROPOSAL'),
                    ('Total cost', '₦23,289,000 (team ₦20,490,000, running ₦750,000, contingency ₦2,049,000)', 'COSTING',
                     'Contingency is 10% of team cost: ₦2,049,000. Internal, never reaches the client.'),
                    ('Margin', '₦4,657,800 · 20% on cost', 'COSTING'),
                    ('Team days', '243 days. Camala changed Developer from 2 × 40 to 1 × 60.', 'ESTIMATE'),
                    ('Length', 'About 12 weeks', 'ESTIMATE'),
                    ('Approvals so far', 'PM Camala Chelsea proposed · PMO Lead you · then Finance, then CEO', 'APPROVAL TRAIL'),
                    ('Your note', 'Checked margin against the costing rule; split adds to 100%.', 'FROM YOU'),
                ], buttons=[('ok', 'Approve'), ('ret', 'Return with a reason')],
                    note='Records Kosisochukwu Eze and the time. Return goes back to Camala with your reason.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE · 14:12'),
            ('ai', [
                ('done', '<b>Approved</b> by Kosisochukwu Eze, PMO Lead, Wed 9 Dec at 14:12.', 'Go to the approval'),
                ('p', 'Next is Finance, Temisan Agbeyegbe. I’ve told them it’s their turn. The CEO, Ojowa Odunayo, follows.'),
            ]),
        ]),
    dict(
        id='T02-5-bid-outcome', title='Record the bid outcome', user='camala',
        chat='We won Harbourline', project=HFF, tag=('ok', 'DONE'),
        turns=[
            ('you', 'We won Harbourline.'),
            ('ai', [
                ('p', 'Good news. The approved price that was sent is <b>₦27,946,800</b>, billed 30 / 40 / 30, about 12 weeks. '
                      'The PMO Lead, Finance and the CEO have approved it.'),
                ('p', 'When did the client decide?'),
                ('replies', ['Fri 11 Dec', 'Another date']),
            ]),
            ('you', 'Fri 11 Dec'),
            ('ai', [('p', 'Please attach the award letter. It stays with the bid outcome.')]),
            ('you', 'Here it is.', [AWARD]),
            ('ai', [
                ('p', 'I’ve read the letter. It names Harbourline Fresh Foods Ltd and PSL, and matches the bid reference.'),
                ('card', dict(title='Bid outcome', k='CHECK IT, THEN RECORD', rows=[
                    ('Outcome', 'Won. The client chose PSL.', 'YOU'),
                    ('Date decided', 'Fri 11 Dec 2026', 'YOU'),
                    ('Award letter', 'Harbourline-award-letter.pdf · PDF · 184 KB', 'UPLOAD', 
                     '“We are pleased to confirm Harbourline Fresh Foods Ltd has chosen PSL for HFF-RFP-2026-014.” (page 1)'),
                    ('Note', 'None', 'YOU'),
                    ('Price that was sent', 'Standard ₦27,946,800 · 30 / 40 / 30 · about 12 weeks', 'APPROVALS'),
                    ('What happens next', 'The SOW opens. If it had been lost, the project would close with the reason.', 'BID OUTCOME STATION'),
                ], buttons=[('pri', 'Record outcome'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time. The choice and the award letter stay in the history.')),
            ]),
            ('sys', 'YOU PRESSED RECORD OUTCOME · 09:20'),
            ('ai', [
                ('done', '<b>Recorded as won.</b> The SOW is now open for Harbourline Fleet Tracker.', 'Go to the outcome'),
                ('p', 'Next, I draft the SOW from the scope, estimate, price and plan. You check it before the PMO Lead reviews it.'),
            ]),
        ]),
    dict(
        id='T02-6-sow-draft', title='Prepare the SOW overview', user='camala',
        chat='Draft the Harbourline SOW', project=HFF, tag=('ok', 'SENT TO REVIEW'),
        turns=[
            ('you', 'Draft the SOW.'),
            ('ai', [
                ('steps', [('Check the bid is recorded as won', 'Won on Fri 11 Dec'),
                           ('Draft the 12 sections in PSL’s layout', 'From scope, estimate, price, split and plan'),
                           ('Keep internal figures out', 'Cost, contingency and margin left out')]),
                ('p', 'The draft is ready. One thing is blank: what should the cover brief say? One or two lines is enough.'),
            ]),
            ('you', 'A fleet tracker for Harbourline: a driver app and a dispatch dashboard.'),
            ('ai', [
                ('card', dict(title='SOW draft', k='CHECK IT, THEN SEND TO REVIEW', rows=[
                    ('Brief', 'A fleet tracker for Harbourline: a driver app and a dispatch dashboard.', 'FROM YOU'),
                    ('Overview', 'Harbourline Fresh Foods Ltd moves chilled and frozen goods across Lagos and wants one place to see every vehicle. '
                                 'The Product Studio will build a fleet tracker with a live dispatcher map, an offline-ready Android driver app and a '
                                 'customer tracking link, with alerts when a chilled load runs warm.', 'RFP + SCOPE',
                     '“…one place to see every vehicle, and know when a chilled load runs warm.” (RFP §1)'),
                    ('Objectives', 'One live view of every vehicle · Offline-ready driver app · Alerts when a chilled load runs warm', 'SCOPE'),
                    ('Other sections', '9 drafted, none open: design, development, core modules, timeline, pricing and billing, '
                                       'governance, out of scope, acknowledgement, prepared by', 'SCOPE, ESTIMATE, PRICE, PLAN'),
                ], buttons=[('pri', 'Send to the PMO Lead'), ('link', 'Download PDF'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time. The PMO Lead reviews it next.')),
            ]),
            ('sys', 'YOU PRESSED SEND TO THE PMO LEAD · 10:02'),
            ('ai', [
                ('done', '<b>SOW draft saved</b> and sent for review. 12 sections, none open.', 'Go to the SOW'),
                ('p', 'Kosisochukwu Eze, PMO Lead, reviews it next. If they return it, their reason comes back to you here.'),
            ]),
        ]),
    dict(
        id='T02-7-sow-review', title='Review the SOW', user='kosi',
        chat='Review the SOW', project=HFF, tag=('ok', 'APPROVED'),
        turns=[
            ('you', 'Review the SOW for Harbourline.'),
            ('ai', [
                ('steps', [('Open the SOW draft', 'Sent by Camala Chelsea, Mon 14 Dec'),
                           ('Compare it with the approved price and split', 'Same figures'),
                           ('Look for internal figures', 'None in the SOW'),
                           ('Compare it with Tola’s first draft', '1 section changed')]),
                ('p', 'It is ready for you. What did you check, and why are you deciding this?'),
            ]),
            ('you', 'Read all 12 sections. Out of scope is clear and the price and split match what we approved.'),
            ('ai', [
                ('p', 'Thanks. I make no recommendation. Here is what you are reviewing.'),
                ('card', dict(title='Review the SOW', k='YOUR REVIEW IS NEEDED', rows=[
                    ('Sections', '12 in PSL’s layout, none open', 'SOW'),
                    ('Changed from Tola’s draft', '1 section: the cover brief, written by Camala (Tola left it blank)', 'SOW HISTORY'),
                    ('What the client will see', 'Price ₦27,946,800 · billed 30 / 40 / 30 · about 12 weeks', 'APPROVED PRICE',
                     '“The following are not part of this work: replacing Harbourline’s order system, buying GPS trackers or sensors, '
                     'and an iPhone driver app in phase 1.” (section 10, Out of scope)'),
                    ('Internal figures', 'None in the SOW', 'CHECKED'),
                    ('Your note', 'Read all 12 sections; out of scope clear; price and split match.', 'FROM YOU'),
                ], buttons=[('ok', 'Approve'), ('ret', 'Return with a reason'), ('link', 'Download PDF')],
                    note='Records Kosisochukwu Eze and the time. Return goes back to Camala with your reason.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE · 15:48'),
            ('ai', [
                ('done', '<b>SOW approved</b> by Kosisochukwu Eze, PMO Lead, Tue 15 Dec at 15:48.', 'Go to the SOW review'),
                ('p', 'Camala Chelsea can now send it to the client herself. I’ve told her it’s approved.'),
            ]),
        ]),
    dict(
        id='T02-8-sow-sent', title='Record that the SOW was sent', user='camala',
        chat='SOW sent to Adaora', project=HFF, tag=('wait', 'WAITING ON CLIENT'),
        turns=[
            ('you', 'I sent the SOW to Adaora.'),
            ('ai', [
                ('p', 'Thanks. I’ll record that you sent <b>SOW version 1</b>, the one the PMO Lead approved on Tue 15 Dec. '
                      'I send nothing myself.'),
                ('p', 'How did you send it?'),
                ('replies', ['Email', 'WhatsApp', 'In person']),
            ]),
            ('you', 'Email, to adaora.nwosu@harbourline-foods.example, this morning.'),
            ('ai', [
                ('p', 'Got it: email, Wed 16 Dec. Attach your copy of the send confirmation, or say skip.'),
            ]),
            ('you', 'Here is my sent email.', [SENT]),
            ('ai', [
                ('card', dict(title='SOW sent', k='CHECK IT, THEN RECORD', rows=[
                    ('SOW version', 'Version 1, approved by the PMO Lead on Tue 15 Dec', 'SOW REVIEW'),
                    ('Recipient', 'Adaora Nwosu, Operations Director, Harbourline Fresh Foods Ltd', 'CLIENT CONTACT'),
                    ('Sent by', 'Camala Chelsea', 'YOU'),
                    ('How', 'Email, to adaora.nwosu@harbourline-foods.example', 'YOU',
                     'You said “Email, to adaora.nwosu@harbourline-foods.example, this morning” at 10:41.'),
                    ('Date', 'Wed 16 Dec 2026', 'YOU'),
                    ('Proof', 'SOW-sent-email-16-Dec.pdf · PDF · 96 KB', 'UPLOAD'),
                ], buttons=[('pri', 'Record that I sent it'), ('sec', 'Change something')],
                    note='You’re confirming you already sent this exact version. Tola sends nothing.')),
            ]),
            ('sys', 'YOU PRESSED RECORD THAT I SENT IT · 10:44'),
            ('ai', [
                ('done', '<b>Send recorded.</b> Version 1 went to Adaora Nwosu on Wed 16 Dec.', 'Go to the client’s response'),
                ('p', 'The SOW is now waiting on the client. When Adaora answers, tell me and I’ll record it.'),
            ]),
        ]),
    dict(
        id='T02-9-sow-answer', title='Record the client’s answer to the SOW', user='camala',
        chat='Adaora signed the SOW', project=HFF, tag=('ok', 'SIGNED'),
        turns=[
            ('you', 'Adaora signed the SOW.'),
            ('ai', [
                ('p', 'Great. I have <b>SOW version 1</b> down as sent to Adaora Nwosu, Operations Director, on Wed 16 Dec. '
                      'It showed ₦27,946,800, billed 30 / 40 / 30, about 12 weeks.'),
                ('p', 'How did the signed copy reach you, and when?'),
                ('replies', ['Email', 'WhatsApp', 'In person']),
            ]),
            ('you', 'Email, Fri 18 Dec at 11:20.'),
            ('ai', [('p', 'Please attach the signed copy. It stays private to the project.')]),
            ('you', 'Here it is.', [SIGNED]),
            ('ai', [
                ('card', dict(title='Client’s answer', k='CHECK IT, THEN RECORD', rows=[
                    ('Signer', 'Adaora Nwosu, Operations Director', 'SENT RECORD'),
                    ('Answer', 'Signed', 'YOU'),
                    ('Received by', 'Camala Chelsea, by email', 'YOU'),
                    ('Time', 'Fri 18 Dec 2026, 11:20', 'YOU', 'You said “Email, Fri 18 Dec at 11:20” at 11:31.'),
                    ('Note', 'None', 'YOU'),
                    ('Proof', 'Harbourline-Fleet-Tracker-SOW-signed.pdf · PDF · 1.2 MB', 'UPLOAD'),
                    ('What each answer does', 'Signed starts the project. Changes goes back to Tola. Declined closes the project.', 'CLIENT SIGNS STATION'),
                ], buttons=[('pri', 'Record signature'), ('sec', 'Change something')],
                    note='Records Camala Chelsea and the time. The signed SOW stays in the project’s documents.')),
            ]),
            ('sys', 'YOU PRESSED RECORD SIGNATURE · 11:33'),
            ('ai', [
                ('done', '<b>Signed.</b> Harbourline Fleet Tracker moves to Engagement and Planning.', 'Go to the client’s response'),
                ('p', 'Finance now has the billing split: 30 / 40 / 30 of ₦27,946,800. Next, you confirm the project details.'),
            ]),
        ]),
    dict(
        id='T02-91-cant', title='Can’t: approving the price, and a hidden record', user='camala',
        chat='Approve the Harbourline price', project=HFF, tag=None,
        turns=[
            ('you', 'Approve the Harbourline price.'),
            ('ai', [
                ('p', 'You can’t approve the price on Harbourline. <b>Kosisochukwu Eze</b>, PMO Lead, approves it.'),
                ('box', dict(icon='lock', k='APPROVE THE PRICE · NOT YOURS TO DO', title='Harbourline Fleet Tracker',
                             lines=[('', 'Standard price ₦27,946,800 · billed 30 / 40 / 30'),
                                    ('', '<span class="tag t-wait">WAITING ON KOSISOCHUKWU EZE</span>')],
                             buttons=[('sec', 'Let Kosisochukwu know'), ('link', 'Open the proposal')])),
                ('p', 'Shall I let them know it’s ready? It sends them an internal reminder only.'),
            ]),
            ('you', 'What margin did we get on the Kano Agro job?'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show the price and margin on projects you work on. Want the Harbourline cost summary?'),
                ('replies', ['Harbourline cost summary']),
            ]),
        ]),
]
