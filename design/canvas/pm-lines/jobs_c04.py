"""C4 · Chidi: Management accounts (F03 to F06, F08 to F12). See delivery/connect/finance-jobs/part-b.md."""
from assistant_kit import USERS

USERS['ada'] = ('Ada Okafor', 'Finance Lead')
USERS['bisi'] = ('Bisi Ade', 'Finance')
USERS['adaeze'] = ('Adaeze Nwosu', 'Finance reviewer')

ASSISTANT = 'chidi'
GROUP = 'C4 · Chidi: Management accounts'

CHATS = {
    'bisi': [('TODAY', [('Line up the trial balance', 'November 2026 accounts'),
                        ('Add the accrual and prepayment', 'November 2026 accounts'),
                        ('Prepare the notes', 'November 2026 accounts')]),
             ('EARLIER', [('November trial balance', 'November 2026 accounts'),
                          ('Check ledger reference 2026-11-0457', 'Ledger reference'),
                          ('Asset schedule for November', 'Fixed assets')])],
    'adaeze': [('TODAY', [('Review the November accounts', 'November 2026 accounts'),
                          ('What ledger references are waiting?', 'Ledger reference')]),
               ('EARLIER', [('Approve the asset schedule', 'Fixed assets'),
                            ('October accounts sign-off', 'October 2026 accounts')])],
    'ada': [('TODAY', [('Publish the November accounts', 'November 2026 accounts'),
                       ('Which schedules are missing?', 'Management accounts')]),
            ('EARLIER', [('Budget version 3', 'Budget 2026'),
                         ('October accounts published', 'October 2026 accounts')])],
}

RUN = 'November 2026 accounts'
WORKBOOK = ('Management-Accounts-Nov-2026.xlsx', 'Excel · 14 tabs')

JOBS = [
    dict(
        id='C04-1-align', title='Line up the trial balance with the workbook', user='bisi',
        chat='Line up the trial balance', project=RUN, tag=('wait', 'WAITING ON ADAEZE NWOSU'),
        turns=[
            ('you', 'Line up the November trial balance with the accounts workbook. Here’s the workbook.', [WORKBOOK]),
            ('ai', [
                ('steps', [('Pick the trial balance', 'November snapshot · 412 accounts'),
                           ('Pick the mapping', 'The approved version in Setup'),
                           ('Read the workbook’s lookups', '14 tabs · 31 lookups'),
                           ('Match every account to a report line', '409 matched · 3 not matched'),
                           ('Check for gaps the workbook hides', '6 lines show 0 when an account is missing')]),
                ('p', 'Three accounts have no report line. Your workbook would show 0 for them. '
                      'I show them as <b>not matched</b>, because missing isn’t zero.'),
                ('table', ['Account', 'Balance', 'My suggestion'],
                 [['Staff loans', '₦1,240,000 Dr', 'Other receivables (not sure)'],
                  ['Customer deposits', '₦3,100,000 Cr', 'Other payables'],
                  ['Bank charges, new card', '₦310,000 Dr', 'Bank charges']]),
                ('p', 'What would you like to do?'),
                ('replies', ['Use all three', 'Use two, leave staff loans open', 'I’ll choose each']),
            ]),
            ('you', 'Use two, leave staff loans open. Adaeze can decide that one.'),
            ('ai', [
                ('card', dict(title='Mapping for November 2026', k='CHECK IT, THEN SEND FOR REVIEW', rows=[
                    ('Matched by the approved mapping', '409 of 412 accounts', 'THE MAPPING'),
                    ('Customer deposits', 'Other payables · ₦3,100,000 Cr', 'YOU + CHIDI',
                     'The account name matches other deposit accounts that are already in Other payables.'),
                    ('Bank charges, new card', 'Bank charges · ₦310,000 Dr', 'YOU + CHIDI'),
                    ('Staff loans', 'Open · ₦1,240,000 Dr · the reviewer decides', 'FROM YOU',
                     'You asked to leave this one for Adaeze Nwosu.'),
                    ('Lined up', '411 of 412 accounts', 'THE THREE ABOVE'),
                    ('Workbook gaps', '6 lines will show “not matched”, not 0', 'THE WORKBOOK'),
                ], buttons=[('pri', 'Send for review'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. These choices are for this month only. The approved mapping in Setup doesn’t change.')),
            ]),
            ('sys', 'YOU PRESSED SEND FOR REVIEW · 3 DEC 10:30'),
            ('ai', [
                ('done', '<b>Sent for review.</b> 411 of 412 accounts are lined up and 1 is open.', 'Open the run'),
                ('p', 'Next, add the two adjustments. Do you have them ready?'),
                ('replies', ['Yes, add the adjustments', 'Not yet']),
            ]),
        ]),
    dict(
        id='C04-2-adjust', title='Add adjustments and check the totals', user='bisi',
        chat='Add the accrual and prepayment', project=RUN, tag=('wait', 'WAITING ON ADAEZE NWOSU'),
        turns=[
            ('you', 'Add the two November adjustments: the accrual and the prepayment.',
             [('Accrual-schedule-Nov.xlsx', 'Excel · 1 sheet'), ('Prepayment-invoice-Q1.pdf', 'PDF · 1 page')]),
            ('ai', [
                ('steps', [('Read the accrual schedule', '₦2,100,000 · 3 items'),
                           ('Read the prepayment invoice', '₦640,000'),
                           ('Check each entry balances', 'Debits equal credits in both'),
                           ('Compare November with October', '1 movement has no explanation')]),
                ('p', 'Both adjustments balance. These are <b>reporting</b> adjustments. Nothing is posted to QuickBooks.'),
                ('table', ['Adjustment', 'Amount', 'What moves'],
                 [['Accrual', '₦2,100,000', 'Expenses up, accrued expenses up'],
                  ['Prepayment', '₦640,000', 'Prepayments up, expenses down'],
                  ['Net effect', '₦1,460,000', 'Expenses up']]),
                ('p', 'I also compared the totals with October. This is the movement I can’t explain:'),
                ('table', ['Account', 'Change', 'Reason found'],
                 [['Cloud hosting', '+₦920,000', 'Supplier invoice of 14 Nov'],
                  ['Legal fees', '+₦780,000', 'None found']]),
                ('p', 'Do you know what’s behind the legal fees?'),
                ('replies', ['I’ll ask the legal team', 'It’s a one-off, explain it']),
            ]),
            ('you', 'I’ll ask the legal team. Leave it flagged.'),
            ('ai', [
                ('card', dict(title='Adjustments · November 2026', k='CHECK IT, THEN SAVE', rows=[
                    ('Accrual', '₦2,100,000 · accrued expenses', 'ACCRUAL SCHEDULE',
                     '“Three items: audit fee, internet and security.” (sheet 1, total row). Amounts and accounts are as in the schedule.'),
                    ('Prepayment', '₦640,000 · prepayments', 'THE INVOICE'),
                    ('Net effect', 'Expenses up ₦1,460,000 · debits equal credits', 'THE TWO ENTRIES'),
                    ('Trial balance after', 'Still balances · ₦0 difference', 'MY SUM'),
                    ('Unexplained movement', 'Legal fees +₦780,000 · flagged, not explained', 'FROM YOU'),
                    ('Allowed difference', 'PSL to confirm', '',
                     'No limit has been set. I show the difference and don’t call it small or large.'),
                ], buttons=[('pri', 'Save the adjustments'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Saved as reporting adjustments only. Nothing is posted to QuickBooks.')),
            ]),
            ('sys', 'YOU PRESSED SAVE THE ADJUSTMENTS · 3 DEC 11:40'),
            ('ai', [
                ('done', '<b>Saved.</b> 2 adjustments are in the register and 1 movement is flagged.', 'Open the register'),
                ('p', 'Adaeze Nwosu, Finance reviewer, reviews the source, mapping and adjustments next. Shall I let her know it’s ready?'),
                ('replies', ['Yes, let her know', 'Not now']),
            ]),
        ]),
    dict(
        id='C04-3-review', title='Review the source, mapping and adjustments', user='adaeze',
        chat='Review the November accounts', project=RUN, tag=('ok', 'APPROVED'),
        turns=[
            ('you', 'What’s waiting for me on the November accounts?'),
            ('ai', [
                ('steps', [('Check the source', '412 accounts · balanced'),
                           ('Check the mapping', '411 lined up · 1 open'),
                           ('Check the adjustments', '2 saved · balanced'),
                           ('Check the settings', 'Naira · month-end rates, 30 Nov')]),
                ('p', 'One account is still open: <b>Staff loans, ₦1,240,000</b>. If you approve without deciding it, '
                      'the factory counts the other 411 and shows staff loans as “not matched”. It won’t put it anywhere. '
                      'Which report line should it go to?'),
                ('replies', ['Other receivables', 'Send it back']),
            ]),
            ('you', 'Other receivables. Approve the rest.'),
            ('ai', [
                ('card', dict(title='November 2026 management accounts', k='YOUR DECISION', rows=[
                    ('Source', 'Trial balance, 30 Nov · 412 accounts · balanced', 'BISI ADE · 3 DEC'),
                    ('Mapping', '411 lined up by the approved mapping and Bisi’s two choices', 'BISI ADE + CHIDI'),
                    ('Staff loans', 'Other receivables · ₦1,240,000 Dr · decided by you', 'FROM YOU'),
                    ('Adjustments', 'Accrual ₦2.1M and prepayment ₦640K · balanced', 'THE REGISTER'),
                    ('Still flagged', 'Legal fees +₦780,000, not yet explained', 'BISI ADE',
                     'It doesn’t stop the calculation. It stays flagged on the accounts until someone explains it.'),
                    ('Settings', 'Naira · month-end rates as of 30 Nov · as set', 'SETUP'),
                ], buttons=[('ok', 'Approve'), ('ret', 'Send back with a reason')],
                    note='Records Adaeze Nwosu and the time. Send back goes to Bisi Ade with your reason.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE · 3 DEC 15:05'),
            ('ai', [
                ('done', '<b>Approved.</b> The factory is mapping, sharing costs and adding up now.', 'Open the run'),
                ('p', 'When it’s done I’ll prepare the notes. I’ll tell Bisi Ade it’s her turn.'),
            ]),
        ]),
    dict(
        id='C04-4-notes', title='Prepare the notes', user='bisi',
        chat='Prepare the notes', project=RUN, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Prepare the notes for November.'),
            ('ai', [
                ('steps', [('Check the review', 'Approved by Adaeze Nwosu, 3 Dec 15:05'),
                           ('Add up income, cost and expenses', 'Every account used once'),
                           ('Add up cash and other assets', 'Naira · 3 notes'),
                           ('Add up liabilities and show them as positives', '1 account needs a decision')]),
                ('table', ['Note', 'Total (₦)', 'Check'],
                 [['Income', '182,440,000', 'Agrees to the income detail'],
                  ['Cost of delivery', '98,600,000', 'Every account used once'],
                  ['Operating expenses', '52,240,000', 'Includes the two adjustments'],
                  ['Cash and bank', '64,500,000', 'Agrees to the trial balance'],
                  ['Receivables', '71,300,000', 'Includes staff loans'],
                  ['Prepayments', '4,840,000', 'Includes the ₦640,000 adjustment'],
                  ['Payables', '33,100,000', 'See the debit balance below'],
                  ['Accrued expenses', '14,900,000', 'Includes the ₦2,100,000 adjustment'],
                  ['Tax and other', '11,460,000', 'Agrees to the trial balance']]),
                ('p', 'One liability account has a debit balance: <b>Ayo Logistics, ₦85,000</b>. Flipping signs would show it as a negative payable. '
                      'I haven’t flipped it. How should it show?'),
                ('replies', ['Leave it for the reviewer', 'Show it as a negative payable', 'Move it to receivables']),
            ]),
            ('you', 'Leave it for the reviewer.'),
            ('ai', [
                ('card', dict(title='Notes · November 2026', k='CHECK IT, THEN SAVE', rows=[
                    ('Income, cost and expenses', '3 notes · every account used once', 'THE APPROVED MAPPING'),
                    ('Cash and other assets', '3 notes · ₦140,640,000', 'THE APPROVED MAPPING'),
                    ('Liabilities', '3 notes · ₦59,460,000 · shown as positives', 'THE APPROVED MAPPING'),
                    ('Debit balance in liabilities', 'Ayo Logistics ₦85,000 · inside Payables, not flipped, flagged', 'FROM YOU',
                     'The debit balance reduces Payables to ₦33,100,000. The reviewer decides how it should show.'),
                    ('Presentation units', 'Naira in full · millions and rounding: PSL to confirm', ''),
                    ('Drill-through', 'Every figure opens to its accounts', 'THE TRIAL BALANCE'),
                ], buttons=[('pri', 'Save the notes for review'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Adaeze Nwosu, Finance reviewer, reviews them. Nothing is posted.')),
            ]),
            ('sys', 'YOU PRESSED SAVE THE NOTES FOR REVIEW · 4 DEC 09:15'),
            ('ai', [
                ('done', '<b>Notes saved.</b> 9 notes are ready for review. 1 debit balance is flagged.', 'Open the notes'),
                ('p', 'Next, the balance sheet. Shall I build it?'),
                ('replies', ['Yes, build it', 'Not now']),
            ]),
        ]),
    dict(
        id='C04-5-balance', title='Build the balance sheet', user='bisi',
        chat='Build the balance sheet', project=RUN, tag=('wait', 'NOT BALANCED'),
        turns=[
            ('you', 'Build the balance sheet for November.'),
            ('ai', [
                ('steps', [('Read the reviewed notes', '9 notes · saved 4 Dec'),
                           ('Read the asset schedule', 'Net book value ₦38,720,000 · reviewed'),
                           ('Read the equity schedule', 'Draft of 2 Dec'),
                           ('Check that it balances', 'It doesn’t')]),
                ('table', ['Balance sheet', 'Amount (₦)', 'From'],
                 [['Fixed assets (net)', '38,720,000', 'Asset schedule'],
                  ['Cash and bank', '64,500,000', 'Cash note'],
                  ['Receivables', '71,300,000', 'Receivables note'],
                  ['Prepayments', '4,840,000', 'Prepayments note'],
                  ['Total assets', '179,360,000', 'The four above'],
                  ['Liabilities', '59,460,000', 'Three liability notes'],
                  ['Equity', '121,360,000', 'Equity schedule'],
                  ['Liabilities plus equity', '180,820,000', 'The two above']]),
                ('p', 'It doesn’t balance. Assets are <b>₦1,460,000</b> lower than liabilities plus equity. I haven’t forced it.'),
                ('p', 'That’s exactly the net effect of the two adjustments (₦1,460,000 more expense). '
                      'The equity schedule is dated 2 Dec, so it may not include them. That’s my reading, not a fact. '
                      'Equity is Finance’s to validate.'),
                ('replies', ['Ask Adaeze to check the equity', 'Show me the equity lines']),
            ]),
            ('you', 'Ask Adaeze to check the equity.'),
            ('ai', [
                ('card', dict(title='Balance sheet draft · November 2026', k='NOT BALANCED · SAVE AND FLAG', tag=('wait', 'NOT BALANCED'), rows=[
                    ('Total assets', '₦179,360,000', 'NOTES AND ASSET SCHEDULE'),
                    ('Liabilities and equity', '₦180,820,000', 'NOTES AND EQUITY SCHEDULE'),
                    ('Difference', '₦1,460,000 · equity is higher', 'THE TWO TOTALS',
                     'Total assets ₦179,360,000 less liabilities and equity ₦180,820,000.'),
                    ('Likely source', 'The equity schedule may not include the two adjustments', 'MY READING'),
                    ('Figures changed', 'None', ''),
                ], buttons=[('pri', 'Save the draft and flag it'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. The draft keeps the difference showing. Nothing is posted.')),
            ]),
            ('sys', 'YOU PRESSED SAVE THE DRAFT AND FLAG IT · 4 DEC 10:20'),
            ('ai', [
                ('wait', '<b>Saved, not balanced.</b> Adaeze Nwosu, Finance reviewer, will check the equity schedule. I’ll recheck the balance sheet when it changes.'),
            ]),
        ]),
    dict(
        id='C04-6-budget', title='Import the budget and compare with actuals', user='bisi',
        chat='Import the 2026 budget', project=RUN, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Import the 2026 budget and show November against it.', [('Budget-2026-v3.xlsx', 'Excel · 12 months')]),
            ('ai', [
                ('steps', [('Read the budget file', '90 rows · 12 months'),
                           ('Check the version', 'Version 3'),
                           ('Look for the approval', 'None in the file'),
                           ('Check units and accounts', '4 rows have no business unit')]),
                ('p', 'The file doesn’t say who approved version 3. Do you have the approval?'),
                ('replies', ['Yes, I’ll attach it', 'No, not yet']),
            ]),
            ('you', 'Ada approved it by email on 3 Nov.', [('Re-Budget-v3-approved.pdf', 'PDF · 1 page')]),
            ('ai', [
                ('p', 'Got it. I read the email and checked the numbers against November’s notes.'),
                ('table', ['Line (₦ millions)', 'Actual', 'Budget', 'Difference'],
                 [['Income', '182.44', '185.00', '2.56 below'],
                  ['Cost of delivery', '98.60', '94.00', '4.60 over'],
                  ['Operating expenses', '52.24', '50.00', '2.24 over'],
                  ['Profit', '31.60', '41.00', '9.40 below']]),
                ('p', 'Last month’s figures aren’t loaded, so there’s no prior-month column. I show differences in naira. '
                      'How a percentage should be worked out is PSL to confirm.'),
                ('card', dict(title='Budget import · version 3', k='CHECK IT, THEN IMPORT', rows=[
                    ('Budget file', 'Budget-2026-v3.xlsx · 90 rows · 12 of 12 months', 'THE FILE'),
                    ('Version', '3 · for 2026', 'THE FILE'),
                    ('Approval evidence', 'Email from Ada Okafor, Finance Lead, 3 Nov', 'EMAIL + YOU',
                     'The email says version 3 is approved. Who the budget owner is, is PSL to confirm.'),
                    ('Budget owner', 'PSL to confirm', ''),
                    ('Rows with no business unit', '4 · in company totals, left out of unit views, not counted as 0', 'THE FILE'),
                    ('Compared in the income statement', 'November actual against version 3', 'THE NOTES'),
                ], buttons=[('pri', 'Import the budget'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Keeps the original file and the version. Nothing is posted.')),
            ]),
            ('sys', 'YOU PRESSED IMPORT THE BUDGET · 4 DEC 11:30'),
            ('ai', [
                ('done', '<b>Budget imported.</b> Version 3 is attached to the November comparison.', 'Open the income statement'),
                ('p', 'The income statement draft is ready for Adaeze Nwosu’s review, with the 4 rows flagged.'),
            ]),
        ]),
    dict(
        id='C04-7-breakdown', title='Break down income and handle a manual item', user='bisi',
        chat='Income detail by client', project=RUN, tag=('wait', 'WAITING ON ADAEZE NWOSU'),
        turns=[
            ('you', 'Break down November income by client. The detail file is attached.', [('Income-detail-Nov-2026.xlsx', 'Excel · 1,284 rows')]),
            ('ai', [
                ('steps', [('Read the income file', '1,284 rows'),
                           ('Check the total', '₦182,440,000 · matches the trial balance'),
                           ('Group by client', '37 clients'),
                           ('Flag odd rows', '6 rows have no client · 1 credit note')]),
                ('table', ['Client', 'Income', 'Share'],
                 [['Harbourline Fresh Foods', '₦32.8M', '18%'],
                  ['Kano Agro', '₦25.5M', '14%'],
                  ['Ogun Fresh Farms', '₦21.9M', '12%'],
                  ['Lagos Metro Pharmacies', '₦16.4M', '9%'],
                  ['Edo Water Board', '₦14.6M', '8%'],
                  ['32 other clients', '₦70.8M', '38.8%'],
                  ['No client yet (6 rows)', '₦0.4M', '0.2%']]),
                ('p', 'Figures are rounded. The 6 rows with no client add up to ₦420,000. Do you know whose they are?'),
                ('replies', ['They are Kano Agro', 'Not sure']),
            ]),
            ('you', 'They are all Kano Agro, from the 12 Nov invoices.'),
            ('ai', [
                ('p', 'I’d treat that as moving ₦420,000 inside income, not adding to it. The rows are already in the total.'),
                ('card', dict(title='Income breakdown · November 2026', k='CHECK IT, THEN SAVE', rows=[
                    ('Total income', '₦182,440,000 · agrees to the trial balance', 'THE FILE'),
                    ('Clients', '37 · top 5 are 61% of income', 'THE FILE'),
                    ('Manual item', 'Move 6 rows, ₦420,000, to Kano Agro', 'FROM YOU'),
                    ('Kind of change', 'Moved inside income, not an addition', 'MY CHECK',
                     'The 6 rows are already inside the ₦182,440,000. Adding them as extra income would count them twice.'),
                    ('Total after', '₦182,440,000 · unchanged', 'MY SUM'),
                    ('Credit note', '1 in the month · included', 'THE FILE'),
                    ('Rules for duplicates and extras', 'PSL to confirm', ''),
                ], buttons=[('pri', 'Save the breakdown'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Adaeze Nwosu, Finance reviewer, reviews it next. No extra income is added.')),
            ]),
            ('sys', 'YOU PRESSED SAVE THE BREAKDOWN · 4 DEC 14:05'),
            ('ai', [
                ('done', '<b>Saved.</b> The breakdown links to the income note and shows the move to Kano Agro.', 'Open the breakdown'),
                ('p', 'Shall I let Adaeze Nwosu know it’s ready to review?'),
                ('replies', ['Yes, let her know', 'Not now']),
            ]),
        ]),
    dict(
        id='C04-91-cant', title='Can’t: someone without the role asks', user='bisi',
        chat='Publish the November accounts', project=RUN, tag=None,
        turns=[
            ('you', 'Publish the November management accounts.'),
            ('ai', [
                ('p', 'You can’t publish the management accounts. <b>Ada Okafor</b>, Finance Lead, does.'),
                ('box', dict(icon='lock', k='PUBLISH THE ACCOUNTS · NOT YOURS TO DO', title='Management accounts, November 2026',
                             lines=[('', 'Draft saved · balance sheet is ₦1,460,000 out · legal fees movement unexplained'),
                                    ('', '<span class="tag t-wait">WAITING ON ADA OKAFOR</span>')],
                             buttons=[('sec', 'Let Ada know'), ('link', 'Open the accounts')])),
                ('p', 'They aren’t ready yet either. Shall I let Ada know once the balance sheet ties and the legal fees are explained? It sends her an internal reminder only.'),
                ('replies', ['Yes, tell her when ready', 'Not now']),
            ]),
            ('you', 'What did we pay Ife Balogun in November?'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you the staff costs note for the accounts. Want it?'),
                ('replies', ['Staff costs note']),
            ]),
        ]),
]
