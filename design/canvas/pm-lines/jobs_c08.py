"""C08 · Chidi: Cash forecast (finance-jobs/part-c.md, C8)."""
from assistant_kit import USERS

USERS['ada'] = ('Ada Okafor', 'Finance Lead')
USERS['bisi'] = ('Bisi Ade', 'Finance')
USERS['adaeze'] = ('Adaeze Nwosu', 'Forecast reviewer')

ASSISTANT = 'chidi'
GROUP = 'C8 · Chidi: Cash forecast'

PROJECT = 'Cash forecast · 13 weeks from 7 Dec 2026'

CHATS = {
    'bisi': [('TODAY', [('Pick the cash in and out', PROJECT),
                        ('Set the opening cash', PROJECT),
                        ('Record week 1 actuals', PROJECT)]),
             ('EARLIER', [('Work out the November BU costs', 'Business unit totals'),
                          ('Combine the November payroll files', 'Payroll')])],
    'ada': [('TODAY', [('Roll the unresolved items', PROJECT),
                       ('Group version of the forecast', PROJECT),
                       ('What is waiting for my approval?', '3 things')]),
            ('EARLIER', [('Year to date against budget', 'Business unit totals'),
                         ('Approve the Harbourline invoice', 'Harbourline Fleet Tracker')])],
    'adaeze': [('TODAY', [('Review the cash forecast', PROJECT),
                          ('What is waiting for me?', '2 things')]),
               ('EARLIER', [('Review the November BU totals', 'Business unit totals'),
                            ('Review the match and the totals', 'Payroll')])],
}

BANK_OP = ('operating-7dec.pdf', 'PDF · 2 pages')
BANK_SAV = ('savings-7dec.pdf', 'PDF · 1 page')
BANK_W1 = ('Bank-week1.pdf', 'PDF · 210 KB')

JOBS = [
    dict(
        id='C08-1-flows', title='Pick the cash coming in and going out', user='bisi',
        chat='Pick the cash in and out', project=PROJECT, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Set up the expected cash in and out for the next 13 weeks, base case.'),
            ('ai', [
                ('steps', [('Read the open invoices', '14, as of 7 Dec'),
                           ('Check what each is expected to pay', '11 amounts known · 3 Unknown'),
                           ('Read the recurring payments', 'Rent, tax, suppliers, payroll total'),
                           ('Read the newly reported spending', '4 requests'),
                           ('Look for duplicates', '1 found')]),
                ('p', '<b>Money in.</b> 11 invoices have a known amount. For 3, the bank data isn’t in yet, so I can’t say what has been paid. They stay Unknown, not 0. Harbourline and Harmattan Bank have paid late before. Use the due dates, or add a delay for them?'),
                ('replies', ['Use the due dates', 'Add each client’s usual delay']),
            ]),
            ('you', 'Use the due dates. Flag the late payers.'),
            ('ai', [
                ('p', '<b>Money out.</b> January rent was reported by Operations and is already in the rent schedule. I’ve counted it once. 2 of the 4 new requests are approved. The other 2 are only requests, so I list them as assumptions.'),
                ('card', dict(title='Cash in and out · base case', k='CHECK IT, THEN SAVE', rows=[
                    ('Scenario', 'Base · as of 7 Dec 2026 · 13 weeks to 7 Mar 2027', 'YOU'),
                    ('Money in', '₦118,500,000 · 11 invoices by due date', 'OPEN INVOICES'),
                    ('Unknown', '3 invoices · amount received not known · kept as Unknown', 'OPEN INVOICES',
                     'The October bank statement isn’t imported for these accounts. I won’t assume nothing was paid.'),
                    ('Late-payer flag', 'Harbourline, Harmattan Bank · timing risk', 'PAST PAYMENTS'),
                    ('Money out', '₦126,900,000 · payroll ₦100,800,000 (total only) · other ₦26,100,000', 'PAYMENT LISTS'),
                    ('New spending', 'Approved ₦1,900,000 · assumptions ₦1,100,000, shown apart', 'REQUESTS'),
                    ('Counted once', 'January rent ₦1,200,000', 'CHIDI'),
                ], buttons=[('pri', 'Save the inputs'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. Saves a new version of the inputs. No cash moves and nothing is approved. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED SAVE THE INPUTS · 7 DEC 10:30'),
            ('ai', [
                ('done', '<b>Saved.</b> Cash in and out are ready for the opening balance.', 'Open the forecast'),
                ('p', 'Next, the opening cash. Want to do that now?'),
                ('replies', ['Set the opening cash', 'Not now']),
            ]),
        ]),
    dict(
        id='C08-2-opening', title='Set the opening cash', user='bisi',
        chat='Set the opening cash', project=PROJECT, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Set the opening cash from these two statements.', [BANK_OP, BANK_SAV]),
            ('ai', [
                ('steps', [('Read both statements', 'Both to 7 Dec'),
                           ('Check the accounts included', '2 naira accounts'),
                           ('Check dates and currency', '1 dollar account, last statement 30 Nov'),
                           ('Look at the next 14 days', '2 payments due')]),
                ('table', ['Account', 'Balance', 'As of'],
                 [['Operating, naira', '₦28,700,000', '7 Dec'],
                  ['Savings, naira', '₦12,500,000', '7 Dec'],
                  ['Dollar account', 'Not included', '30 Nov']]),
                ('p', 'The dollar account’s statement is older than the others, so I’ve left it out rather than guess an exchange rate. Should the forecast be in naira only? PSL to confirm.'),
                ('replies', ['Naira only for now', 'Ask PSL first']),
            ]),
            ('you', 'Naira only for now.'),
            ('ai', [
                ('card', dict(title='Opening cash · 7 Dec 2026', k='CHECK IT, THEN SAVE', rows=[
                    ('Opening cash', '₦41,200,000 · matches both statements', 'BANK STATEMENTS',
                     'Operating ₦28,700,000 plus savings ₦12,500,000.'),
                    ('Accounts included', '2 naira accounts', 'BANK STATEMENTS'),
                    ('Not included', 'Dollar account · PSL to confirm if the forecast is naira only', 'FROM YOU'),
                    ('Next 14 days', 'Supplier payments ₦2,400,000 due 11 Dec · tax ₦3,100,000 due 15 Dec', 'PAYMENT LISTS'),
                    ('Proof', 'operating-7dec.pdf · savings-7dec.pdf', 'UPLOADED'),
                ], buttons=[('pri', 'Save the opening cash'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. The statements are kept as proof. No cash moves. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED SAVE THE OPENING CASH · 7 DEC 11:10'),
            ('ai', [
                ('done', '<b>Saved.</b> Opening cash is ₦41,200,000 for 7 Dec.', 'Open the forecast'),
                ('p', 'The forecast is calculated. Adaeze Nwosu, Forecast reviewer, reviews it next. Shall I let her know it’s ready?'),
                ('replies', ['Yes, let her know', 'Not now']),
            ]),
        ]),
    dict(
        id='C08-3-review', title='Review the projected balances', user='adaeze',
        chat='Review the cash forecast', project=PROJECT, tag=('ok', 'APPROVED'),
        turns=[
            ('you', 'Review the cash forecast.'),
            ('ai', [
                ('steps', [('Check the inputs', 'Opening cash matches the bank'),
                           ('Read the projected balances', 'Dec to early Mar'),
                           ('Check the unknowns', '3 shown as Unknown'),
                           ('Check the formula', 'Working formula, not yet confirmed')]),
                ('table', ['Month', 'In · Out', 'Closing cash'],
                 [['Dec (from 7th)', '₦31.0M · ₦38.4M', '₦33.8M'],
                  ['Jan 2027', '₦40.0M · ₦40.2M', '₦33.6M'],
                  ['Feb 2027', '₦38.5M · ₦36.3M', '₦35.8M'],
                  ['Mar (to 7th)', '₦9.0M · ₦12.0M', '₦32.8M']]),
                ('p', 'The balance carries forward month to month: opening cash plus money in, less money out. PSL hasn’t confirmed the full calculation chain, so I label it a working formula. The decision is yours, not mine.'),
                ('card', dict(title='Cash forecast · base case', k='YOUR DECISION', rows=[
                    ('Opening cash', '₦41,200,000 on 7 Dec · matches the bank', 'BANK STATEMENTS'),
                    ('Money in', '₦118,500,000 over 13 weeks · 14 invoices', 'THE INPUTS'),
                    ('Money out', '₦126,900,000 over 13 weeks · includes payroll', 'THE INPUTS'),
                    ('Closing cash', '₦32,800,000 at 7 Mar', 'WORKING FORMULA',
                     '41,200,000 + 118,500,000 − 126,900,000 = 32,800,000. The full chain is PSL to confirm.'),
                    ('Lowest week', 'Week 5 · ₦8,900,000 · watch', 'THE WEEKS'),
                    ('Unknowns', '3 items · shown as Unknown, not 0', 'THE INPUTS'),
                ], buttons=[('ok', 'Approve'), ('ret', 'Return with a reason')],
                    note='Records Adaeze Nwosu and the time. Return goes back to Bisi Ade with your reason. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE · 8 DEC 09:45'),
            ('ai', [
                ('done', '<b>Approved.</b> The internal forecast is ready for Ada Okafor to release.', 'Open the forecast'),
                ('p', 'The group version also needs Bola Adeyemi, Group reviewer. Ada Okafor, Finance Lead, decides who gets which version.'),
            ]),
        ]),
    dict(
        id='C08-4-actuals', title='Record the actuals and match them', user='bisi',
        chat='Record week 1 actuals', project=PROJECT, tag=('ok', 'DONE'),
        turns=[
            ('you', 'Here is the week 1 bank statement. Match it to the forecast.', [BANK_W1]),
            ('ai', [
                ('steps', [('Read the statement', '12 lines'),
                           ('Match each line to a forecast item', '11 of 12 matched'),
                           ('Compare week 1 totals', 'Both a little under'),
                           ('Look for reasons', '2 found')]),
                ('table', ['Week 1', 'Forecast', 'Actual'],
                 [['Money in', '₦9,100,000', '₦8,750,000'],
                  ['Money out', '₦9,800,000', '₦9,420,000'],
                  ['Net', '−₦700,000', '−₦670,000']]),
                ('p', 'The net is ₦30,000 better than forecast. One credit of ₦350,000 has no reference, so I can’t match it. It goes in the unmatched queue and I won’t guess.'),
                ('card', dict(title='Week 1 actuals', k='CHECK IT, THEN RECORD', rows=[
                    ('Money in', '₦8,750,000 · forecast ₦9,100,000', 'BANK STATEMENT'),
                    ('Money out', '₦9,420,000 · forecast ₦9,800,000', 'BANK STATEMENT'),
                    ('Net against forecast', '₦30,000 better', 'THE TWO ROWS'),
                    ('Matched', '11 of 12', 'BANK STATEMENT'),
                    ('Unmatched', '1 credit of ₦350,000, no reference · in the queue', 'BANK STATEMENT'),
                    ('Why it differs', 'Harbourline paid 3 days late. Rent was paid 1 week early.', 'BANK STATEMENT + FORECAST',
                     'The Harbourline receipt is dated 3 days after its due date. The rent debit is 1 week before the rent date.'),
                    ('Proof', 'Bank-week1.pdf', 'UPLOADED'),
                ], buttons=[('pri', 'Record the actuals'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. The forecast is not changed. Actuals sit beside it. No cash moves. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED RECORD THE ACTUALS · 14 DEC 09:30'),
            ('ai', [
                ('done', '<b>Week 1 recorded.</b> The original forecast is kept as it was.', 'Open the forecast'),
                ('p', 'The unmatched ₦350,000 waits in the queue. Ada Okafor, Finance Lead, resolves ambiguous items. Shall I let her know?'),
                ('replies', ['Yes, let her know', 'Not now']),
            ]),
        ]),
    dict(
        id='C08-5-roll', title='Roll unresolved items and move the horizon', user='ada',
        chat='Roll the unresolved items', project=PROJECT, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'December is closing. Roll the unresolved items to January.'),
            ('ai', [
                ('steps', [('Find items not settled in December', '3'),
                           ('Check how often each has moved', 'Harmattan twice'),
                           ('Check the bank data', 'Kora Logistics statement missing'),
                           ('Check the horizon', '13 weeks from 7 Dec')]),
                ('table', ['Item', 'Due', 'My question'],
                 [['Harmattan Bank · ₦6,800,000', '12 Dec', 'Moved twice. Still expected?'],
                  ['Kora Logistics · ₦4,100,000', '16 Dec', 'Paid? Bank data missing'],
                  ['Lagoon Health · ₦500,000 short', '9 Dec', 'No short-payment rule']]),
                ('p', 'I can’t set new dates myself. What is the new expected date for Harmattan Bank, and why?'),
                ('replies', ['29 Jan, their January payment run', 'Not sure']),
            ]),
            ('you', '29 Jan. Their finance team said it goes in the January payment run. Keep 13 weeks, start 4 Jan.'),
            ('ai', [
                ('card', dict(title='Roll to January', k='CHECK IT, THEN ROLL', rows=[
                    ('Harmattan Bank', '₦6,800,000 · 12 Dec to 29 Jan · rolled 2 times', 'FROM YOU',
                     'Reason: “Their finance team said it goes in the January payment run.”'),
                    ('Kora Logistics', '₦4,100,000 · not rolled · stays Unknown until the bank data is in', 'BANK DATA'),
                    ('Lagoon Health', '₦500,000 · stays owed, no new date · PSL to confirm the short-payment rule', ''),
                    ('New horizon', '13 weeks from 4 Jan 2027', 'FROM YOU'),
                    ('History', 'Original dates and the old version are kept', 'RULE'),
                ], buttons=[('pri', 'Roll the items'), ('sec', 'Change something')],
                    note='Records Ada Okafor and the time. Nothing is cancelled. A new version of the forecast is made. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED ROLL THE ITEMS · 31 DEC 16:40'),
            ('ai', [
                ('done', '<b>Rolled.</b> Harmattan Bank now shows 29 Jan. The horizon starts 4 Jan 2027.', 'Open the forecast'),
                ('p', 'The new version needs Adaeze Nwosu’s review again. Shall I let her know?'),
                ('replies', ['Yes, let her know', 'Not now']),
            ]),
        ]),
    dict(
        id='C08-6-audience', title='Internal and group versions', user='ada',
        chat='Group version of the forecast', project=PROJECT, tag=('wait', 'WAITING ON BOLA ADEYEMI'),
        turns=[
            ('you', 'Prepare the forecast for the CEO and the group.'),
            ('ai', [
                ('steps', [('Read the approved forecast', 'Approved by Adaeze Nwosu, 8 Dec'),
                           ('Draft the internal version', 'For the CEO and Finance leadership'),
                           ('Draft the group version', '4 entities, intercompany removed'),
                           ('Check what each version may show', 'Group rules not set')]),
                ('table', ['', 'Internal', 'Group'],
                 [['Readers', '3 people', 'PSL to confirm'],
                  ['Rows', 'Customers, payroll total', 'Entity totals only'],
                  ['Closing cash', '₦32,800,000', '₦34,000,000'],
                  ['Checked by', 'Adaeze Nwosu', 'Bola Adeyemi']]),
                ('p', 'PSL hasn’t set what the group may see or who gets it. I kept the group draft to entity totals and left everything else out. Customer names are only in the internal version. The group figure is for 4 entities, so it differs from this entity’s.'),
                ('card', dict(title='Release the internal forecast', k='YOUR DECISION', rows=[
                    ('Report', '13-week cash forecast · PDF, 4 pages', 'THE FORECAST'),
                    ('To', 'CEO and Finance leadership · 3 recipients', 'RECIPIENT LIST'),
                    ('Customer names', 'Shown', 'INTERNAL VERSION'),
                    ('Cash changed', 'Never. This is a forecast only.', 'RULE'),
                ], buttons=[('ok', 'Approve the release'), ('sec', 'Change something')],
                    note='Records Ada Okafor and the time. The factory sends it and checks each receipt. I don’t send anything. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED APPROVE THE RELEASE · 9 DEC 14:00'),
            ('ai', [
                ('done', '<b>Approved.</b> The factory is sending the internal forecast to 3 recipients.', 'Open the forecast'),
                ('wait', 'The group version is held. Bola Adeyemi, Group reviewer, reviews it first, and PSL sets who may receive it. I’ll tell you when either happens.'),
            ]),
        ]),
    dict(
        id='C08-91-cant', title='Can’t: someone without the role asks', user='bisi',
        chat='Approve the cash forecast', project=PROJECT, tag=None,
        turns=[
            ('you', 'Approve the cash forecast.'),
            ('ai', [
                ('p', 'You can’t approve the forecast. <b>Adaeze Nwosu</b>, Forecast reviewer, does.'),
                ('box', dict(icon='lock', k='APPROVE THE FORECAST · NOT YOURS TO DO', title='Cash forecast · 13 weeks from 7 Dec 2026',
                             lines=[('', 'Closing cash ₦32,800,000 at 7 Mar · 3 Unknown items'),
                                    ('', '<span class="tag t-wait">WAITING ON ADAEZE NWOSU</span>')],
                             buttons=[('sec', 'Let Adaeze know'), ('link', 'Open the forecast')])),
                ('p', 'Shall I let her know it’s ready? It sends her an internal reminder only.'),
            ]),
            ('you', 'Which staff are in the December payroll line?'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'Payroll by person is restricted. The forecast shows the payroll total only. Want the total?'),
                ('replies', ['Show the payroll total']),
            ]),
        ]),
]
