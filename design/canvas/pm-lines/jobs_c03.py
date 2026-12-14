"""C3 · Chidi: Ledger and transactions (F01, F02, F44). See delivery/connect/finance-jobs/part-b.md."""
from assistant_kit import USERS

USERS['ada'] = ('Ada Okafor', 'Finance Lead')
USERS['bisi'] = ('Bisi Ade', 'Finance')
USERS['adaeze'] = ('Adaeze Nwosu', 'Finance reviewer')

ASSISTANT = 'chidi'
GROUP = 'C3 · Chidi: Ledger and transactions'

CHATS = {
    'bisi': [('TODAY', [('Check ledger reference 2026-11-0457', 'Ledger reference'),
                        ('November trial balance', 'November 2026 accounts'),
                        ('Which unit is each cost?', 'Business unit totals')]),
             ('EARLIER', [('Line up the trial balance', 'November 2026 accounts'),
                          ('Asset schedule for November', 'Fixed assets'),
                          ('Income detail by client', 'November 2026 accounts')])],
    'adaeze': [('TODAY', [('What ledger references are waiting?', 'Ledger reference'),
                          ('Review the November accounts', 'November 2026 accounts'),
                          ('Approve the asset schedule', 'Fixed assets')]),
               ('EARLIER', [('Business unit totals check', 'Business unit totals'),
                            ('October accounts sign-off', 'October 2026 accounts')])],
    'ada': [('TODAY', [('Publish the November accounts', 'November 2026 accounts'),
                       ('Which schedules are missing?', 'Management accounts')]),
            ('EARLIER', [('Budget version 3', 'Budget 2026'),
                         ('October accounts published', 'October 2026 accounts')])],
}

BANK = ('Bank-advice-2026-11-0457.pdf', 'PDF · 1 page')
TB = ('TB-Nov-2026-QuickBooks.xlsx', 'Excel · 415 rows')
REF = 'Ledger reference 2026-11-0457'

JOBS = [
    dict(
        id='C03-1-post', title='Check a transaction against QuickBooks', user='bisi',
        chat='Check ledger reference 2026-11-0457', project='Ledger reference', tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Temisan sent me a ledger reference to check, 2026-11-0457. The bank advice is attached.', [BANK]),
            ('ai', [
                ('steps', [('Read the bank advice', '1 page · ₦2,350,000 · dated 28 Nov'),
                           ('Find who supplied the reference', 'Temisan Agbeyegbe, email of 2 Dec, 10:12'),
                           ('Check the same reference isn’t logged twice', 'No other record with this reference'),
                           ('Keep the original wording', 'Stored unchanged')]),
                ('p', 'I can’t see QuickBooks, so I can’t tell you whether it’s posted. Please look it up there. '
                      'Is <b>2026-11-0457</b> in QuickBooks, and what amount does it show?'),
                ('replies', ['Yes, posted 28 Nov, ₦2,350,000', 'Not found', 'It shows a different amount']),
            ]),
            ('you', 'Yes, posted 28 Nov, ₦2,350,000.'),
            ('ai', [
                ('p', 'Thanks. The amount in QuickBooks matches the bank advice. Check this, then confirm what you saw.'),
                ('card', dict(title=REF, k='CHECK IT, THEN CONFIRM', rows=[
                    ('Reference', '2026-11-0457', 'EMAIL, 2 DEC'),
                    ('Supplied by', 'Temisan Agbeyegbe · 2 Dec 2026, 10:12', 'EMAIL',
                     'The email names Temisan as the sender and gives the reference. The original wording is kept unchanged.'),
                    ('Found in QuickBooks', 'Yes, posted 28 Nov 2026', 'FROM YOU'),
                    ('Amount in QuickBooks', '₦2,350,000', 'FROM YOU'),
                    ('Amount on the bank advice', '₦2,350,000 · matches', 'BANK ADVICE'),
                    ('Account and treatment', 'Finance’s choice, not shown here', ''),
                ], buttons=[('pri', 'Confirm what I saw'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Nothing is posted or changed in QuickBooks. Nothing to upload.')),
            ]),
            ('sys', 'YOU PRESSED CONFIRM WHAT I SAW · 3 DEC 09:50'),
            ('ai', [
                ('done', '<b>Confirmed.</b> Reference 2026-11-0457 is recorded as seen in QuickBooks. Nothing was posted.', 'Open the reference'),
                ('p', 'Someone other than you has to review it. Adaeze Nwosu, Ledger reviewer, does. Shall I let her know it’s ready?'),
                ('replies', ['Yes, let her know', 'Not now']),
            ]),
        ]),
    dict(
        id='C03-2-review', title='Review a confirmed reference', user='adaeze',
        chat='What ledger references are waiting?', project='Ledger reference', tag=('ok', 'APPROVED'),
        turns=[
            ('you', 'What ledger references are waiting for me?'),
            ('ai', [
                ('steps', [('Look for references waiting on you', '1 found'),
                           ('Check who confirmed it', 'Bisi Ade, 3 Dec 09:50'),
                           ('Check you are not the one who confirmed it', 'You are a different person'),
                           ('Check the amounts', '₦2,350,000 in QuickBooks and on the bank advice')]),
                ('p', 'One: <b>2026-11-0457</b>. Here is what you’re reviewing. The decision is yours, not mine.'),
                ('card', dict(title=REF, k='YOUR DECISION', rows=[
                    ('Reference', '2026-11-0457 · as supplied', 'TEMISAN AGBEYEGBE'),
                    ('Observed by', 'Bisi Ade, 3 Dec 09:50 · Confirmed', 'BISI ADE',
                     'Bisi looked the reference up in QuickBooks and confirmed it was found. I haven’t seen QuickBooks myself.'),
                    ('Amount', '₦2,350,000 as seen · matches the bank advice', 'BISI ADE + BANK ADVICE'),
                    ('Independent', 'Yes · you are not the person who confirmed it', 'THE RECORD'),
                ], buttons=[('ok', 'Approve'), ('ret', 'Send back with a reason')],
                    note='Records Adaeze Nwosu and the time. Send back goes to Bisi Ade with your reason. Nothing is posted.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE · 3 DEC 11:15'),
            ('ai', [
                ('done', '<b>Approved.</b> The reference is recorded with who confirmed it, who reviewed it and when. Nothing was posted.', 'Open the reference'),
                ('p', 'The factory is checking the result now. I’ll tell you if anything doesn’t match.'),
            ]),
        ]),
    dict(
        id='C03-3-trial-balance', title='Read the QuickBooks trial balance', user='bisi',
        chat='November trial balance', project='November 2026 accounts', tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Here’s the November trial balance from QuickBooks.', [TB]),
            ('ai', [
                ('steps', [('Read the file', '415 rows · kept unchanged'),
                           ('Check the entity and period', 'PSL Group · to 30 Nov 2026'),
                           ('Check each row', '412 accounts · 3 rows are not accounts'),
                           ('Add up debits and credits', 'They are equal'),
                           ('Compare with the file’s own totals', 'They match')]),
                ('table', ['Total', 'In the file', 'I added up'],
                 [['Debits', '₦1,284,600,000', '₦1,284,600,000'],
                  ['Credits', '₦1,284,600,000', '₦1,284,600,000'],
                  ['Difference', '₦0', '₦0']]),
                ('p', 'The 3 rows I left out are two headings and a total line, with no account number. '
                      'The file doesn’t say when it was taken from QuickBooks. What time was it exported?'),
                ('replies', ['Today, 3 Dec, 08:40', 'I’m not sure']),
            ]),
            ('you', 'Today, 3 Dec, 08:40.'),
            ('ai', [
                ('card', dict(title='Trial balance snapshot', k='CHECK IT, THEN ACCEPT', rows=[
                    ('Company', 'PSL Group', 'THE FILE'),
                    ('Period', 'November 2026 · to 30 Nov', 'THE FILE'),
                    ('Exported from QuickBooks', '3 Dec 2026, 08:40', 'FROM YOU'),
                    ('Accounting basis', 'PSL to confirm', '',
                     'The file doesn’t say which basis it uses and I won’t guess.'),
                    ('Accounts accepted', '412 of 415 rows', 'THE FILE',
                     'Rows 1, 2 and 415 have no account number: two headings and a total line.'),
                    ('Totals', 'Debits ₦1,284,600,000 = credits ₦1,284,600,000', 'THE FILE + MY SUM'),
                    ('Original file', 'Kept unchanged · fingerprint recorded', 'THE FILE'),
                ], buttons=[('pri', 'Accept this extract'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Keeps the original file. Nothing is posted to QuickBooks.')),
            ]),
            ('sys', 'YOU PRESSED ACCEPT THIS EXTRACT · 3 DEC 08:52'),
            ('ai', [
                ('done', '<b>Extract accepted.</b> 412 accounts are ready to line up with the accounts workbook.', 'Open the extract'),
                ('p', 'Next, I match each account to a report line. Shall I start?'),
                ('replies', ['Yes, line them up', 'Not now']),
            ]),
        ]),
    dict(
        id='C03-4-attribution', title='Attribute costs to business units', user='bisi',
        chat='Which unit is each cost?', project='Business unit totals', tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Which business unit does each November cost belong to?'),
            ('ai', [
                ('steps', [('Read the business unit list', '5 units · 4 share common costs'),
                           ('Sort each November transaction', '1,846 · 1,201 direct, 598 shared, 47 with no unit'),
                           ('Apply the shared-cost shares', 'Studio 30%, Product 25%, Advisory 15%, Platform 30%'),
                           ('Compare with the ledger total', 'It doesn’t tie')]),
                ('p', 'The units add up to ₦89.7M. The ledger shows ₦92.4M. The ₦2.7M gap is 47 transactions with no unit yet. I haven’t forced them anywhere.'),
                ('table', ['Unit', 'Direct', 'Shared', 'Total'],
                 [['Studio', '₦22.4M', '₦8.6M', '₦31.0M'],
                  ['Product', '₦18.1M', '₦7.2M', '₦25.3M'],
                  ['Advisory', '₦9.0M', '₦4.3M', '₦13.3M'],
                  ['Platform', '₦11.5M', '₦8.6M', '₦20.1M'],
                  ['No unit yet', '', '', '₦2.7M'],
                  ['Ledger costs', '', '', '₦92.4M']]),
                ('p', 'The shares are set by Temisan Agbeyegbe, the business unit rule owner. I only apply them. What would you like to do with the 47?'),
                ('replies', ['Show me the 47', 'Leave them for now']),
            ]),
            ('you', 'Show me the 47.'),
            ('ai', [
                ('table', ['Why no unit', 'Count', 'Amount'],
                 [['Supplier not on the unit list', '31', '₦1.9M'],
                  ['Payroll feed still pending', '12', '₦0.6M'],
                  ['Two units named', '4', '₦0.2M']]),
                ('p', 'For the 31, I can suggest a unit from the same supplier’s other transactions. You decide. The other 16 need information I don’t have.'),
                ('card', dict(title='Business unit proposals · November 2026', k='CHECK IT, THEN SEND FOR REVIEW', rows=[
                    ('Suggested, for your check', '31 transactions · ₦1.9M · Studio 19, Product 12', 'SAME SUPPLIER ELSEWHERE',
                     'Each supplier here already has other November costs in one unit. I used that unit.'),
                    ('Left without a unit', '16 transactions · ₦0.8M · payroll pending 12, two units named 4', 'THE LEDGER'),
                    ('Roll-up after this', 'Units ₦91.6M + no unit ₦0.8M = ledger ₦92.4M', 'MY SUM'),
                    ('Shared-cost shares', 'Unchanged · set by the rule owner', 'THE RULE'),
                ], buttons=[('pri', 'Send the proposals for review'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Adaeze Nwosu, BU reviewer, reviews the totals next. Nothing is changed in QuickBooks.')),
            ]),
            ('sys', 'YOU PRESSED SEND THE PROPOSALS FOR REVIEW · 3 DEC 14:20'),
            ('ai', [
                ('done', '<b>Proposals sent.</b> The roll-up ties to the ledger once the 16 are settled. Until then it shows ₦0.8M with no unit.', 'Open the totals'),
                ('p', 'The payroll feed for the 12 is waiting on Payroll. I’ll recheck when it arrives.'),
            ]),
        ]),
    dict(
        id='C03-91-cant', title='Can’t: someone without the role asks', user='bisi',
        chat='Approve reference 2026-11-0457', project='Ledger reference', tag=None,
        turns=[
            ('you', 'Approve ledger reference 2026-11-0457. I checked it.'),
            ('ai', [
                ('p', 'You can’t review a reference you confirmed yourself. <b>Adaeze Nwosu</b>, Ledger reviewer, does.'),
                ('box', dict(icon='lock', k='INDEPENDENT REVIEW · NOT YOURS TO DO', title=REF,
                             lines=[('', 'Confirmed by you, 3 Dec 09:50 · the reviewer must be someone else'),
                                    ('', '<span class="tag t-wait">WAITING ON ADAEZE NWOSU</span>')],
                             buttons=[('sec', 'Let Adaeze know'), ('link', 'Open the reference')])),
                ('p', 'Shall I let her know it’s ready? It sends her an internal reminder only.'),
            ]),
            ('you', 'Then post the ₦2,350,000 to QuickBooks for me.'),
            ('ai', [
                ('stop', '<b>I can’t post to QuickBooks.</b> I read, check and draft. Posting stays in QuickBooks with the people PSL has authorised. PSL to confirm who they are.'),
                ('p', 'I can draft the posting details for them to check. Want that?'),
                ('replies', ['Draft the details', 'No thanks']),
            ]),
            ('you', 'What did we pay Ife Balogun in November?'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you cost totals by business unit. Want them?'),
                ('replies', ['Totals by business unit']),
            ]),
        ]),
]
