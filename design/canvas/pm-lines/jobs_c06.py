"""C06 · Chidi: Payroll costs (finance-jobs/part-c.md, C6)."""
from assistant_kit import USERS

USERS['ada'] = ('Ada Okafor', 'Finance Lead')
USERS['bisi'] = ('Bisi Ade', 'Finance')
USERS['adaeze'] = ('Adaeze Nwosu', 'Payroll reviewer')

ASSISTANT = 'chidi'
GROUP = 'C6 · Chidi: Payroll costs'

PROJECT = 'Payroll · November 2026'

CHATS = {
    'bisi': [('TODAY', [('Combine the November payroll files', PROJECT),
                        ('Match payroll to HR', PROJECT),
                        ('What is waiting on me?', '2 things')]),
             ('EARLIER', [('Record week 1 actuals', 'Cash forecast'),
                          ('Prepare the Harbourline invoice', 'Harbourline Fleet Tracker')])],
    'ada': [('TODAY', [('Staff costs into the BU report', PROJECT),
                       ('Share the other staff costs', PROJECT),
                       ('What is waiting for my approval?', '3 things')]),
            ('EARLIER', [('Approve the Harbourline invoice', 'Harbourline Fleet Tracker'),
                         ('Management accounts, October', 'Month-end')])],
    'adaeze': [('TODAY', [('What is waiting for me on payroll?', PROJECT),
                          ('Review the cash forecast', 'Cash forecast')]),
               ('EARLIER', [('Review the BU totals, October', 'Business unit totals'),
                            ('Payroll totals, October', 'Payroll')])],
}

PAY = ('payroll_nov_pay-tax.csv', 'CSV · 98 rows')
PENSION = ('payroll_nov_pension.csv', 'CSV · 97 rows')

JOBS = [
    dict(
        id='C06-1-inputs', title='Combine the two payroll files', user='bisi',
        chat='Combine the November payroll files', project=PROJECT, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Here are the November payroll files from the two providers.', [PAY, PENSION]),
            ('ai', [
                ('p', 'Thanks. Payroll is restricted, so I’ll show you rows by number, not by name.'),
                ('steps', [('Read the pay and tax file', '98 rows'),
                           ('Read the pension file', '97 rows'),
                           ('Check both are for November 2026', 'Pay dates match'),
                           ('Check each file against its own control total', 'Both match'),
                           ('Line the two files up by staff number', '1 row has no pension line')]),
                ('table', ['Check', 'Result', 'Rows'],
                 [['Pay and tax file', 'Control total matches', '98 of 98'],
                  ['Pension file', 'Control total matches', '97 of 97'],
                  ['Staff in both files', 'One person has no pension line', '97 of 98'],
                  ['Duplicates', 'None', '0']]),
                ('p', 'Row 61 of the pay file has no pension line. I’ve held that row. Its pension amount shows as <b>Unknown</b>, not 0, and the row stays out of every total until it is fixed.'),
                ('card', dict(title='Combine the November payroll files', k='CHECK IT, THEN COMBINE', rows=[
                    ('Period', 'November 2026', 'BOTH FILES',
                     'Every row in both files has a pay date in November 2026. “Pay date 25 Nov 2026” is the most common value.'),
                    ('Pay and tax file', '98 people · control total matches', 'THE FILE'),
                    ('Pension file', '97 people · control total matches', 'THE FILE'),
                    ('Combined sheet', '98 people · 97 complete · 1 held', 'CHIDI'),
                    ('Held row', 'Row 61 · pension amount Unknown, not 0', 'CHIDI',
                     'The pay file has the person; the pension file does not. I won’t guess the amount.'),
                    ('Who can open rows by person', 'Adaeze Nwosu, Payroll reviewer. You and Ada Okafor see totals only.', 'PAYROLL ACCESS'),
                ], buttons=[('pri', 'Combine the files'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Both original files are kept as received. Adaeze Nwosu, Payroll reviewer, reviews the combined sheet next.')),
            ]),
            ('sys', 'YOU PRESSED COMBINE THE FILES · 8 DEC 09:20'),
            ('ai', [
                ('done', '<b>Combined.</b> 98 people on the sheet, 1 row held for the missing pension line.', 'Open the payroll run'),
                ('p', 'The pension provider needs to send row 61 again. I can draft a note asking for it. You send it. Shall I draft it?'),
                ('replies', ['Yes, draft the note', 'Not now']),
            ]),
        ]),
    dict(
        id='C06-2-match', title='Match payroll to HR staff', user='bisi',
        chat='Match payroll to HR', project=PROJECT, tag=('wait', 'WAITING ON HR'),
        turns=[
            ('you', 'Match the November payroll to HR.'),
            ('ai', [
                ('steps', [('Find HR’s November staff snapshot', 'Sent by HR 3 Dec · 100 people'),
                           ('Check it only has the agreed fields', 'Staff number, business unit, start and leave dates'),
                           ('Match by staff number', '96 of 98 matched'),
                           ('Check each matched person has one business unit', 'All 96 do'),
                           ('Check start and leave dates against November', '1 left before November')]),
                ('p', 'First, HR’s snapshot. It carries one column that is not on HR’s agreed list (job grade). I’ve ignored it. Did you receive the snapshot from HR?'),
                ('replies', ['Yes, I received it', 'No, I didn’t']),
            ]),
            ('you', 'Yes, I received it.'),
            ('ai', [
                ('p', '<b>96 of 98</b> staff matched. 2 are held and stay out of the totals until HR answers.'),
                ('table', ['Held row', 'Why', 'Next'],
                 [['Row 12', 'No HR record for November', 'HR to confirm'],
                  ['Row 77', 'HR shows a leaving date before November', 'HR to confirm']]),
                ('p', 'HR owns staff facts, so I can’t fix either one. I can ask Ngozi Eze, HR Lead, to check both. The request names the two people to HR. You won’t see their names.'),
                ('card', dict(title='Ask HR to check 2 staff', k='CHECK IT, THEN ASK', rows=[
                    ('To', 'Ngozi Eze, HR Lead', 'HR OWNS STAFF FACTS'),
                    ('Staff to check', '2 · rows 12 and 77 of the November pay file', 'THE MATCH'),
                    ('What HR is asked', 'Was each person employed in November 2026, and in which business unit?', 'CHIDI'),
                    ('Fields I use', 'Staff number and business unit only', 'HR’S AGREED LIST',
                     'HR approved four fields for this use. Anything else in the snapshot is ignored.'),
                    ('Until HR answers', 'Both rows stay held. Their cost shows as Unknown, not 0.', 'RULE'),
                ], buttons=[('pri', 'Ask HR'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Sends an internal request only. HR makes any change in its own records.')),
            ]),
            ('sys', 'YOU PRESSED ASK HR · 9 DEC 10:05'),
            ('ai', [
                ('done', '<b>Asked.</b> Ngozi Eze has the request. Your receipt of HR’s snapshot is recorded.', 'Open the payroll run'),
                ('wait', 'The match goes to Adaeze Nwosu, Payroll reviewer, with the 2 rows still held. When HR answers I’ll tell you here and re-match those two.'),
            ]),
        ]),
    dict(
        id='C06-3-review', title='Review the match and the totals', user='adaeze',
        chat='What is waiting for me on payroll?', project=PROJECT, tag=('wait', 'WAITING ON TEMISAN AGBEYEGBE'),
        turns=[
            ('you', 'What is waiting for me on payroll?'),
            ('ai', [
                ('steps', [('Look for payroll reviews waiting on you', '2 found'),
                           ('Check you may read rows by person', 'Yes, you are an admitted reader')]),
                ('p', 'Two reviews, the staff match and then the totals. You can read rows by person, so I show the 2 held staff by name. Here is the match. The decision is yours, not mine.'),
                ('card', dict(title='Review the staff match · November 2026', k='YOUR DECISION', rows=[
                    ('Matched', '96 of 98 staff matched to HR', 'THE MATCH'),
                    ('Held · Chika Nwosu', 'P-0415 · no HR record for November', 'HR SNAPSHOT',
                     'HR’s snapshot has no line for staff number P-0415. Ngozi Eze has been asked to check.'),
                    ('Held · Sani Bello', 'P-0420 · HR shows he left on 30 Sep, and he was paid in November', 'HR SNAPSHOT',
                     'Paid ₦710,000 in November after the leaving date. I can’t decide whether that is right. HR confirms or corrects it.'),
                    ('Business unit', 'Every matched person has one', 'THE MATCH'),
                    ('Counted in totals', 'Held staff are not counted until HR confirms them', 'RULE'),
                ], buttons=[('ok', 'Approve the match'), ('ret', 'Return with a reason')],
                    note='Records Adaeze Nwosu and the time. Return goes back to Bisi Ade with your reason. There is no Reject.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE THE MATCH · 10 DEC 11:15'),
            ('ai', [
                ('p', 'Match approved. I’ve added up the totals for the 96 matched staff.'),
                ('card', dict(title='Review the totals · November 2026', k='YOUR DECISION', rows=[
                    ('Studio', '₦11,900,000 · 34 staff', 'APPROVED MATCH'),
                    ('Product', '₦9,800,000 · 28 staff', 'APPROVED MATCH'),
                    ('Advisory', '₦4,900,000 · 14 staff', 'APPROVED MATCH'),
                    ('Platform', '₦7,000,000 · 20 staff', 'APPROVED MATCH'),
                    ('All four units', '₦33,600,000 · 96 staff', 'THE FOUR ROWS'),
                    ('Held staff', '2 people · Unknown, shown separately, not 0', 'RULE'),
                ], buttons=[('ok', 'Approve the totals'), ('ret', 'Return with a reason')],
                    note='Records Adaeze Nwosu and the time. Publishing is Temisan Agbeyegbe’s step. Only totals go out: no names or salaries. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE THE TOTALS · 10 DEC 11:22'),
            ('ai', [
                ('done', '<b>Totals approved.</b> Payroll totals by business unit, November 2026.', 'Open the payroll run'),
                ('p', 'Next, Temisan Agbeyegbe, Finance, publishes the totals to the CEO, Finance Lead and 4 BU leads. Shall I let them know it’s ready?'),
                ('replies', ['Yes, let them know', 'Not now']),
            ]),
        ]),
    dict(
        id='C06-4-bu-report', title='Bring staff costs into the BU report', user='ada',
        chat='Staff costs into the BU report', project=PROJECT, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Bring the November staff costs into the BU report.'),
            ('ai', [
                ('steps', [('Check the payroll totals', 'Approved by Adaeze Nwosu, 10 Dec'),
                           ('Check the pay components', 'Gross pay as approved'),
                           ('Check the business units', '4 units · totals match the approved totals'),
                           ('Check the held staff', '2 people, cost Unknown')]),
                ('p', 'You see totals only. Individual pay stays restricted. Two things I can’t settle:'),
                ('table', ['Open point', 'Where it stands', 'Who sets it'],
                 [['Which pay components count as staff cost', 'No list is set', 'PSL to confirm'],
                  ['Rule for small teams', 'No threshold is set', 'PSL to confirm']]),
                ('p', 'The payroll totals are approved but not yet published. Use them now, or wait for publishing?'),
                ('replies', ['Use the approved totals', 'Wait for publishing']),
            ]),
            ('you', 'Use the approved totals. Keep it inside Finance for now.'),
            ('ai', [
                ('card', dict(title='Staff costs · BU report draft, November 2026', k='CHECK IT, THEN ADD', rows=[
                    ('Studio', '₦11,900,000 · 34 staff', 'APPROVED TOTALS'),
                    ('Product', '₦9,800,000 · 28 staff', 'APPROVED TOTALS'),
                    ('Advisory', '₦4,900,000 · 14 staff', 'APPROVED TOTALS'),
                    ('Platform', '₦7,000,000 · 20 staff', 'APPROVED TOTALS'),
                    ('Not yet allocated', '2 staff · Unknown, waiting for HR', 'THE MATCH'),
                    ('Components counted', 'Gross pay as approved · PSL to confirm which components count', 'APPROVED TOTALS'),
                    ('Who sees it', 'Finance only until the small-team rule is set', 'FROM YOU'),
                ], buttons=[('pri', 'Add to the BU report draft'), ('sec', 'Change something')],
                    note='Records Ada Okafor and the time. Adds staff cost to the draft BU report. Nothing is published. Adaeze Nwosu reviews the BU report next. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED ADD TO THE BU REPORT DRAFT · 11 DEC 14:02'),
            ('ai', [
                ('done', '<b>Added.</b> Staff cost is in the November BU report draft for 4 units. 2 staff are shown as Unknown.', 'Open the BU report'),
                ('p', 'If HR confirms the 2 held staff, I’ll update the Unknown row and tell you. Shall I ask PSL to set the pay-component list?'),
                ('replies', ['Yes, ask PSL', 'Not now']),
            ]),
        ]),
    dict(
        id='C06-5-allocate', title='Share the other staff costs', user='ada',
        chat='Share the other staff costs', project=PROJECT, tag=('wait', 'HELD · WAITING ON PSL'),
        turns=[
            ('you', 'Share the other staff costs across the business units.'),
            ('ai', [
                ('steps', [('Find the pool of other staff costs', '₦6,000,000 for November'),
                           ('Read HR’s headcount', '96 matched staff · 4 units'),
                           ('Check the headcount rule', 'No rule for held staff or rounding'),
                           ('Check shared-service staff', 'No standard ratio set'),
                           ('Check exceptions', '1 person outside the standard pool')]),
                ('p', 'Headcount is the key you asked for. I split the pool by matched staff. The rule for the 2 held staff is not set, so this is a draft.'),
                ('table', ['Business unit', 'Staff', 'Share of ₦6,000,000'],
                 [['Studio', '34', '₦2,125,000'],
                  ['Product', '28', '₦1,750,000'],
                  ['Advisory', '14', '₦875,000'],
                  ['Platform', '20', '₦1,250,000'],
                  ['Total', '96', '₦6,000,000 · nothing left over']]),
                ('card', dict(title='Other staff costs by headcount · draft', k='CHECK IT, THEN SAVE', tag=('wait', 'DRAFT'), rows=[
                    ('Pool', '₦6,000,000 · November 2026', 'THE LEDGER EXTRACT'),
                    ('Headcount used', '96 matched staff', 'HR SNAPSHOT'),
                    ('Held staff (2)', 'Not counted · PSL to confirm if they count once HR confirms', ''),
                    ('Rounding and leftovers', 'PSL to confirm', ''),
                    ('Adds up', 'Yes, to the pool exactly', 'CHECK'),
                ], buttons=[('pri', 'Save as a draft'), ('sec', 'Ask PSL to set the rule')],
                    note='Records Ada Okafor and the time. A draft only. It can’t enter the BU report until PSL sets the headcount rule. Sample figures.')),
                ('p', 'Two more pools can’t be shared yet.'),
                ('box', dict(icon='lock', k='SHARED-SERVICE STAFF · HELD', title='No standard ratio is set',
                             lines=[('Standard pool', 'Shown as Unknown. I haven’t shared it, and I haven’t used 0.'),
                                    ('Who sets it', 'PSL to confirm')],
                             buttons=[('sec', 'Ask PSL to set the ratio')])),
                ('box', dict(icon='lock', k='ONE EXECUTIVE · RESTRICTED', title='Outside the standard pool',
                             lines=[('What you see', 'A total only. Names and pay stay restricted.'),
                                    ('Rule on file', 'No named exception rule. PSL to confirm.'),
                                    ('Until then', 'Not allocated · Unknown')],
                             buttons=[('sec', 'Ask PSL for the exception rule')])),
            ]),
            ('you', 'Save the headcount one as a draft and ask PSL for all three.'),
            ('ai', [
                ('done', '<b>Draft saved.</b> The headcount split is a draft and is not in the BU report.', 'Open the draft'),
                ('wait', '<b>Asked.</b> PSL has been asked to set the headcount rule, the standard shared-service ratio and the executive exception rule. Only these three are held. I’ll tell you here when each is set.'),
            ]),
        ]),
    dict(
        id='C06-91-cant', title='Can’t: someone without the role asks', user='bisi',
        chat='Approve the payroll match', project=PROJECT, tag=None,
        turns=[
            ('you', 'Approve the November payroll match.'),
            ('ai', [
                ('p', 'You can’t approve the payroll match. <b>Adaeze Nwosu</b>, Payroll reviewer, does.'),
                ('box', dict(icon='lock', k='APPROVE THE PAYROLL MATCH · NOT YOURS TO DO', title='Payroll · November 2026',
                             lines=[('', '96 of 98 matched · 2 held for HR'),
                                    ('', '<span class="tag t-wait">WAITING ON ADAEZE NWOSU</span>')],
                             buttons=[('sec', 'Let Adaeze know'), ('link', 'Open the payroll run')])),
                ('p', 'Shall I let her know it’s ready? It sends her an internal reminder only.'),
            ]),
            ('you', 'What does Chika Nwosu earn?'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'Pay by person is restricted to admitted readers. I can show you staff cost by business unit. Want the totals?'),
                ('replies', ['Staff cost by business unit']),
            ]),
        ]),
]
