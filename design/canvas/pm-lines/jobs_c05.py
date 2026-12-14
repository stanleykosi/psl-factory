"""C5 · Chidi: Fixed assets and schedules (F07, F13). See delivery/connect/finance-jobs/part-b.md."""
from assistant_kit import USERS

USERS['ada'] = ('Ada Okafor', 'Finance Lead')
USERS['bisi'] = ('Bisi Ade', 'Finance')
USERS['adaeze'] = ('Adaeze Nwosu', 'Finance reviewer')

ASSISTANT = 'chidi'
GROUP = 'C5 · Chidi: Fixed assets and schedules'

CHATS = {
    'bisi': [('TODAY', [('Asset schedule for November', 'Fixed assets'),
                        ('Prepare the notes', 'November 2026 accounts'),
                        ('Build the balance sheet', 'November 2026 accounts')]),
             ('EARLIER', [('Add the accrual and prepayment', 'November 2026 accounts'),
                          ('November trial balance', 'November 2026 accounts'),
                          ('Income detail by client', 'November 2026 accounts')])],
    'adaeze': [('TODAY', [('Approve the asset schedule', 'Fixed assets'),
                          ('Review the November accounts', 'November 2026 accounts')]),
               ('EARLIER', [('What ledger references are waiting?', 'Ledger reference'),
                            ('October accounts sign-off', 'October 2026 accounts')])],
    'ada': [('TODAY', [('Which schedules are missing?', 'Management accounts'),
                       ('Publish the November accounts', 'November 2026 accounts')]),
            ('EARLIER', [('Budget version 3', 'Budget 2026'),
                         ('October accounts published', 'October 2026 accounts')])],
}

ASSETS = 'Asset schedule, November 2026'

JOBS = [
    dict(
        id='C05-1-register', title='Start the asset schedule from the register', user='bisi',
        chat='Asset schedule for November', project='Fixed assets', tag=('wait', 'WAITING ON ADAEZE NWOSU'),
        turns=[
            ('you', 'Start the November asset schedule. The register and October’s schedule are attached.',
             [('Asset-register-Nov-2026.xlsx', 'Excel · 218 assets'), ('Asset-schedule-Oct-2026.xlsx', 'Excel · 1 sheet')]),
            ('ai', [
                ('steps', [('Read the register', '218 assets'),
                           ('Read October’s closing schedule', 'Closing cost ₦90,300,000'),
                           ('Roll the cost forward', 'It agrees to the register'),
                           ('Check dates and costs', '4 assets have no purchase date'),
                           ('Check what’s new and what’s gone', '8 new · no disposals recorded')]),
                ('table', ['Cost', 'Amount (₦)', 'From'],
                 [['October closing', '90,300,000', 'October schedule'],
                  ['Added in November', '6,000,000', '6 laptops, 2 monitors'],
                  ['Disposed', 'None recorded', 'The register'],
                  ['November closing', '96,300,000', 'Matches the register']]),
                ('p', 'Cost ties. Four assets have no purchase date. I won’t guess one. You can give me the dates, or accept them as unknown for now.'),
                ('replies', ['I have the dates', 'Accept as unknown']),
            ]),
            ('you', 'Accept as unknown for now.'),
            ('ai', [
                ('card', dict(title=ASSETS, k='CHECK IT, THEN START', rows=[
                    ('Register', '218 assets · cost ₦96,300,000', 'THE REGISTER'),
                    ('Cost roll-forward', 'October ₦90,300,000 + new ₦6,000,000 = ₦96,300,000', 'THE TWO FILES'),
                    ('New this month', '8 assets: 6 laptops, 2 monitors', 'THE REGISTER'),
                    ('Disposals', 'None recorded', 'THE REGISTER'),
                    ('Purchase dates', '4 unknown · left unknown', 'FROM YOU',
                     'You chose to accept them as unknown for now. They stay unknown, not guessed, until someone supplies the dates.'),
                    ('Depreciation rates and rules', 'Read from Setup · I can’t change them', 'SETUP'),
                ], buttons=[('pri', 'Send the register for review'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Keeps both files. Adaeze Nwosu, PPE reviewer, reviews the register next.')),
            ]),
            ('sys', 'YOU PRESSED SEND THE REGISTER FOR REVIEW · 4 DEC 09:40'),
            ('ai', [
                ('done', '<b>Sent for review.</b> The register is with the PPE reviewer.', 'Open the schedule'),
                ('p', 'After her review, the factory works out depreciation with the policy rates. I’ll draft the accounting note then.'),
            ]),
        ]),
    dict(
        id='C05-2-schedule', title='Review the asset schedule', user='adaeze',
        chat='Approve the asset schedule', project='Fixed assets', tag=('ok', 'APPROVED'),
        turns=[
            ('you', 'Show me the November asset schedule.'),
            ('ai', [
                ('steps', [('Check cost', '₦96,300,000 · agrees to the register'),
                           ('Check depreciation', 'Policy rates · 4 classes'),
                           ('Check net book value', '₦38,720,000'),
                           ('Draft the accounting note', '1 page')]),
                ('p', 'The factory worked out depreciation with the policy rates. I explain it, I don’t calculate it.'),
                ('table', ['Class (sample split)', 'Depreciation', 'Net book value'],
                 [['Computers and equipment', '3,100,000', '11,900,000'],
                  ['Motor vehicles', '2,550,000', '10,100,000'],
                  ['Furniture and fittings', '665,000', '4,520,000'],
                  ['Leasehold improvements', '1,800,000', '12,200,000'],
                  ['Total (₦)', '8,115,000', '38,720,000']]),
                ('p', 'One thing to know before you decide: 4 assets have no purchase date. They’re in cost, but I can’t say what their depreciation is, '
                      'so it shows as <b>not calculated</b>, not zero. The totals above are before them.'),
                ('card', dict(title=ASSETS, k='YOUR DECISION', rows=[
                    ('Cost', '₦96,300,000 closing · agrees to the register', 'THE REGISTER'),
                    ('Depreciation', '₦8,115,000 for the month · policy rates', 'THE FACTORY'),
                    ('Net book value', '₦38,720,000 · before the 4 undated assets', 'THE FACTORY'),
                    ('Four undated assets', 'In cost · depreciation not calculated', 'THE REGISTER',
                     'The register gives no purchase date for them. The totals change when dates are supplied.'),
                    ('Accounting note', 'My note, 1 page · attached', 'CHIDI'),
                ], buttons=[('ok', 'Approve'), ('ret', 'Send back with a reason'), ('link', 'Open my note')],
                    note='Records Adaeze Nwosu and the time. Send back goes to the preparer with your reason. Nothing is posted.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE · 4 DEC 11:50'),
            ('ai', [
                ('done', '<b>Approved.</b> The factory is checking that the schedule agrees to the register and the note is attached.', 'Open the schedule'),
                ('p', 'Once checked, the closing schedule is linked to the balance sheet. Bisi Ade will see it there.'),
            ]),
        ]),
    dict(
        id='C05-3-inventory', title='List the other schedules in the workbook', user='ada',
        chat='Which schedules are missing?', project='Management accounts', tag=('ok', 'SAVED'),
        turns=[
            ('you', 'We want more schedules in the monthly accounts workbook. Here it is.',
             [('Management-Accounts-Nov-2026.xlsx', 'Excel · 14 tabs')]),
            ('ai', [
                ('steps', [('Read the workbook', '14 tabs'),
                           ('Sort the tabs', '6 covered by the notes and statements · 8 others'),
                           ('Follow the links between tabs', '5 point to other files'),
                           ('Look for owners', '3 of 8 have one named')]),
                ('p', 'I can’t say what’s right for the 8 other schedules yet. I don’t have their rules or worked examples. Here is what each one needs:'),
                ('table', ['Schedule', 'Feeds', 'Missing'],
                 [['Debtors ageing', 'Balance sheet', 'Owner not named'],
                  ['Creditors ageing', 'Balance sheet', 'Owner not named'],
                  ['Loan schedule', 'Balance sheet, notes', 'A linked file I don’t have'],
                  ['Tax working', 'Income statement', 'No worked example'],
                  ['Bank reconciliation', 'Cash note', 'Exception example'],
                  ['Intercompany', 'Notes', 'A linked file I don’t have'],
                  ['Staff costs summary', 'Income statement', 'Owner not named'],
                  ['Monthly performance', 'Nothing in the accounts', 'Looks like its own report']]),
                ('p', 'The last tab feeds nothing in the accounts. Should monthly performance reporting be handled separately?'),
                ('replies', ['Yes, separately', 'Keep it with the accounts']),
            ]),
            ('you', 'Separately.'),
            ('ai', [
                ('card', dict(title='Schedule inventory · November 2026 workbook', k='CHECK IT, THEN SAVE', rows=[
                    ('Tabs read', '14 · 6 covered, 8 others', 'THE WORKBOOK'),
                    ('Owners named', '3 of 8', 'THE WORKBOOK'),
                    ('Links to other files', '5 · versions not supplied', 'THE WORKBOOK'),
                    ('Still needed per schedule', 'Owner, formulas, one normal example and one exception example', 'MY CHECK'),
                    ('Monthly performance reporting', 'Handled separately', 'FROM YOU'),
                    ('Rules and acceptance checks', 'PSL to confirm', '',
                     'I haven’t made up a rule for any of the 8. Each needs its owner’s evidence first.'),
                ], buttons=[('pri', 'Save the inventory'), ('sec', 'Change something')],
                    note='Records Ada Okafor and the time. Nothing is added to the accounts yet.')),
            ]),
            ('sys', 'YOU PRESSED SAVE THE INVENTORY · 4 DEC 16:10'),
            ('ai', [
                ('done', '<b>Inventory saved.</b> 8 schedules wait for evidence. Nothing in the accounts has changed.', 'Open the inventory'),
                ('p', 'I can draft a short request for each owner listing what they need to send. You’d send them yourself. Want the drafts?'),
                ('replies', ['Yes, draft them', 'Not now']),
            ]),
        ]),
    dict(
        id='C05-91-cant', title='Can’t: someone without the role asks', user='bisi',
        chat='Approve the asset schedule', project='Fixed assets', tag=None,
        turns=[
            ('you', 'Approve the November asset schedule.'),
            ('ai', [
                ('p', 'You can’t approve the asset schedule. <b>Adaeze Nwosu</b>, PPE reviewer, does.'),
                ('box', dict(icon='lock', k='APPROVE THE SCHEDULE · NOT YOURS TO DO', title=ASSETS,
                             lines=[('', 'Cost ₦96,300,000 · depreciation ₦8,115,000 · net book value ₦38,720,000'),
                                    ('', '<span class="tag t-wait">WAITING ON ADAEZE NWOSU</span>')],
                             buttons=[('sec', 'Let Adaeze know'), ('link', 'Open the schedule')])),
                ('p', 'Shall I let her know it’s ready? It sends her an internal reminder only.'),
            ]),
            ('you', 'Change the laptop depreciation rate to 25%.'),
            ('ai', [
                ('stop', '<b>I can’t change depreciation rates.</b> They’re accounting policy, set in Setup. <b>Ada Okafor</b>, Finance Lead, owns accounting policy. The rate itself is PSL to confirm.'),
                ('p', 'Shall I ask Ada to look at the laptop rate?'),
                ('replies', ['Yes, ask Ada', 'Not now']),
            ]),
            ('you', 'Show me the Ogun Fresh Farms estimate.'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'I can show you the fixed assets and schedules you work on. Want the list?'),
                ('replies', ['Schedules I can see']),
            ]),
        ]),
]
