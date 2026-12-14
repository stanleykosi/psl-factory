"""C07 · Chidi: Business-unit reporting (finance-jobs/part-c.md, C7)."""
from assistant_kit import USERS

USERS['ada'] = ('Ada Okafor', 'Finance Lead')
USERS['bisi'] = ('Bisi Ade', 'Finance')
USERS['adaeze'] = ('Adaeze Nwosu', 'BU reviewer')

ASSISTANT = 'chidi'
GROUP = 'C7 · Chidi: Business-unit reporting'

PROJECT = 'Business unit totals · November 2026'

CHATS = {
    'bisi': [('TODAY', [('Work out the November BU costs', PROJECT),
                        ('Publish the BU totals', PROJECT),
                        ('What is waiting on me?', '2 things')]),
             ('EARLIER', [('Combine the November payroll files', 'Payroll'),
                          ('Prepare the Harbourline invoice', 'Harbourline Fleet Tracker')])],
    'ada': [('TODAY', [('Split November revenue by BU', PROJECT),
                       ('Year to date against budget', PROJECT),
                       ('What is waiting for my approval?', '3 things')]),
            ('EARLIER', [('Staff costs into the BU report', 'Payroll'),
                         ('Management accounts, October', 'Month-end')])],
    'adaeze': [('TODAY', [('Review the November BU totals', PROJECT),
                          ('What is waiting for me?', '2 things')]),
               ('EARLIER', [('Review the match and the totals', 'Payroll'),
                            ('Review the cash forecast', 'Cash forecast')])],
}

CR_FILE = ('BU-change-cloud-services.pdf', 'PDF · 2 pages')

JOBS = [
    dict(
        id='C07-1-revenue', title='Split revenue across the business units', user='ada',
        chat='Split November revenue by BU', project=PROJECT, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Split the November revenue across the business units.'),
            ('ai', [
                ('steps', [('Read the November management accounts', 'Reviewed 4 Dec'),
                           ('Check the revenue-to-BU map', 'Version 3, approved'),
                           ('Match each revenue account to a BU', '34 of 36 matched'),
                           ('Check the total against the accounts', '₦106,900,000 either side')]),
                ('p', '34 of 36 revenue accounts map to one BU. Two don’t, and I won’t pick a winner for either.'),
                ('table', ['Account', 'Problem', 'Amount'],
                 [['4120 Hosting fees', 'The map says Product. The client sits on Platform’s list.', '₦3,200,000'],
                  ['4410 Interest income', 'Not on the map for any BU', '₦700,000']]),
                ('p', 'Where should each one go? You decide, and I record it as yours.'),
                ('replies', ['Hosting fees to Product, as the map says', 'Hosting fees to Platform', 'Leave interest unallocated']),
            ]),
            ('you', 'Hosting fees to Product, as the map says. Leave interest unallocated.'),
            ('ai', [
                ('card', dict(title='November revenue by business unit', k='CHECK IT, THEN SAVE', rows=[
                    ('Studio', '₦38,000,000', 'THE MAP'),
                    ('Product', '₦31,200,000 · includes Hosting fees ₦3,200,000', 'THE MAP + YOU',
                     'Hosting fees follow the map for this month. The map isn’t changed. “Account 4120 → Product”'),
                    ('Advisory', '₦15,600,000', 'THE MAP'),
                    ('Platform', '₦21,400,000', 'THE MAP'),
                    ('Unallocated', '₦700,000 · Interest income', 'FROM YOU'),
                    ('Total', '₦106,900,000 · matches the management accounts', 'THE ACCOUNTS'),
                ], buttons=[('pri', 'Save the classification'), ('sec', 'Change something')],
                    note='Records Ada Okafor and the time. Every figure keeps a link to its account line. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED SAVE THE CLASSIFICATION · 9 DEC 15:40'),
            ('ai', [
                ('done', '<b>Saved.</b> Revenue is split across 4 units, with ₦700,000 left unallocated.', 'Open the BU totals'),
                ('p', 'Next, costs. Bisi Ade works out the costs by unit.'),
            ]),
        ]),
    dict(
        id='C07-2-costs', title='Work out costs and share the shared costs', user='bisi',
        chat='Work out the November BU costs', project=PROJECT, tag=('wait', 'WAITING ON ADA OKAFOR'),
        turns=[
            ('you', 'Work out the November costs by business unit.'),
            ('ai', [
                ('steps', [('Read the reviewed cost lines', '₦61,000,000 direct · ₦28,700,000 shared'),
                           ('Check direct costs against the shared pool', '1 line is in both'),
                           ('Read Temisan Agbeyegbe’s BU rule', 'Studio 30 · Product 25 · Advisory 15 · Platform 30'),
                           ('Check the rule adds to 100%', 'Yes')]),
                ('p', 'One line sits in both places: <b>Cloud hosting, ₦1,400,000</b>. It is tagged to Platform and also in the shared pool. Ada Okafor, Finance Lead, decides whether it is direct or shared. Until then I’ve kept it out of both, so it can’t count twice.'),
                ('table', ['Business unit', 'Direct', 'Shared · by rule'],
                 [['Studio', '₦22.4M', '₦8.6M'],
                  ['Product', '₦18.1M', '₦7.2M'],
                  ['Advisory', '₦9.0M', '₦4.3M'],
                  ['Platform', '₦11.5M', '₦8.6M'],
                  ['Total', '₦61.0M', '₦28.7M']]),
                ('p', 'The rule is one set of shares for all shared costs. PSL hasn’t set a different basis for each cost type, so I use the one set.'),
                ('card', dict(title='Calculate the November BU costs', k='CHECK IT, THEN CALCULATE', rows=[
                    ('Direct costs', '₦61,000,000 across 4 units', 'COST LINES'),
                    ('Shared costs', '₦28,700,000 by the BU rule', 'COST LINES + RULE'),
                    ('BU rule', 'Studio 30% · Product 25% · Advisory 15% · Platform 30% · adds to 100%', 'RULE OWNER',
                     'Platform was 25% in my first version. The rule owner changed it to 30%. I use the owner’s version.'),
                    ('Held out', 'Cloud hosting ₦1,400,000 · waiting for Ada Okafor', 'CHIDI'),
                    ('Unknown values', 'None treated as 0', 'RULE'),
                ], buttons=[('pri', 'Calculate the totals'), ('sec', 'Change something')],
                    note='Records Bisi Ade and the time. The rule isn’t changed. Adaeze Nwosu, BU reviewer, reviews the totals next. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED CALCULATE THE TOTALS · 10 DEC 09:35'),
            ('ai', [
                ('done', '<b>Calculated.</b> Total costs are ₦89,700,000 across 4 units, plus ₦1,400,000 held.', 'Open the BU totals'),
                ('p', 'I’ve asked Ada Okafor about the Cloud hosting line. The totals can go to review now or wait for her. Shall I send them to Adaeze Nwosu now, with the line shown as open?'),
                ('replies', ['Send now, line open', 'Wait for Ada']),
            ]),
        ]),
    dict(
        id='C07-3-review', title='Review the monthly totals against the accounts', user='adaeze',
        chat='Review the November BU totals', project=PROJECT, tag=('wait', 'RETURNED · WAITING ON ADA OKAFOR'),
        turns=[
            ('you', 'Review the November BU totals.'),
            ('ai', [
                ('steps', [('Read the BU totals', 'Calculated 10 Dec by Bisi Ade'),
                           ('Read the management accounts', 'Reviewed 4 Dec'),
                           ('Compare revenue and costs', '1 difference'),
                           ('Trace the difference', 'Found in 1 line')]),
                ('table', ['Measure', 'BU report', 'Accounts'],
                 [['Revenue', '₦106.9M', '₦106.9M · same'],
                  ['Costs', '₦89.7M', '₦91.1M · ₦1.4M apart']]),
                ('p', 'The ₦1.4M gap is the Cloud hosting line. It is held until Ada Okafor, Finance Lead, decides if it is direct or shared. No tolerance is set, so I can’t say a gap is small enough. That is PSL to confirm. The decision is yours, not mine.'),
                ('card', dict(title='November BU totals', k='YOUR DECISION', rows=[
                    ('Studio', '₦38.0M revenue · ₦31.0M cost', 'THE BU REPORT'),
                    ('Product', '₦31.2M revenue · ₦25.3M cost', 'THE BU REPORT'),
                    ('Advisory', '₦15.6M revenue · ₦13.3M cost', 'THE BU REPORT'),
                    ('Platform', '₦21.4M revenue · ₦20.1M cost', 'THE BU REPORT'),
                    ('Unallocated', '₦0.7M revenue · Interest income', 'THE BU REPORT'),
                    ('Open gap', '₦1.4M of cost · Cloud hosting, held', 'MANAGEMENT ACCOUNTS',
                     'The accounts show ₦91.1M of cost. The BU report shows ₦89.7M. The difference is the held line, ₦1,400,000.'),
                    ('Tolerance', 'PSL to confirm', ''),
                ], buttons=[('ok', 'Approve'), ('ret', 'Return with a reason')],
                    note='Records Adaeze Nwosu and the time. Return goes back to Ada Okafor with your reason. Sample figures.')),
            ]),
            ('you', 'Return it. The hosting line needs a decision first.'),
            ('ai', [
                ('p', 'I’ll record that as your reason.'),
                ('table', ['Returned', 'Reason', 'Goes to'],
                 [['November BU totals', 'Cloud hosting ₦1.4M needs a decision first', 'Ada Okafor']]),
            ]),
            ('sys', 'YOU PRESSED RETURN · 11 DEC 10:12'),
            ('ai', [
                ('done', '<b>Returned.</b> Your review and reason are in the history.', 'Open the BU totals'),
                ('wait', 'Ada Okafor decides the hosting line. I’ll recalculate when she does and send the totals back to you with the difference shown.'),
            ]),
        ]),
    dict(
        id='C07-4-ytd', title='Year to date against budget', user='ada',
        chat='Year to date against budget', project=PROJECT, tag=('wait', 'HELD · WAITING ON PSL'),
        turns=[
            ('you', 'Show the year to date to the end of November against budget.'),
            ('ai', [
                ('steps', [('Collect the monthly BU reports', 'January to November, 11 of 11'),
                           ('Check for restated months', 'October restated 21 Nov, version 2 used'),
                           ('Add up the year to date', 'Revenue by BU'),
                           ('Find the budget', 'FY2026 budget, version 2'),
                           ('Check how to prorate it', 'No method is set')]),
                ('table', ['Business unit', 'Revenue to date', 'Budget · straight-line'],
                 [['Studio', '₦412.0M', '₦440.0M'],
                  ['Product', '₦350.4M', '₦363.0M'],
                  ['Advisory', '₦171.2M', '₦176.0M'],
                  ['Platform', '₦238.6M', '₦242.0M']]),
                ('p', 'The budget column is 11 of 12 months of the yearly budget. PSL hasn’t set whether to prorate in a straight line or by month and season. I can show the straight line as a draft. I won’t present it as the answer.'),
                ('replies', ['Show it as a draft', 'Hold until PSL sets the method']),
            ]),
            ('you', 'Show it as a draft.'),
            ('ai', [
                ('card', dict(title='Year to date · to 30 Nov 2026', k='CHECK IT, THEN SAVE', tag=('wait', 'DRAFT'), rows=[
                    ('Months included', 'January to November · 11 of 11', 'MONTHLY REPORTS'),
                    ('Restated months', 'October · the restated version is used, the original is kept', 'MONTHLY REPORTS'),
                    ('Budget', 'FY2026 · version 2', 'BUDGET'),
                    ('Prorating method', 'PSL to confirm · straight line shown as a draft only', ''),
                    ('Missing months', 'None', 'CHECK'),
                ], buttons=[('pri', 'Save as a draft'), ('sec', 'Ask PSL to set the method')],
                    note='Records Ada Okafor and the time. A draft only. It can’t go into the BU report until PSL sets the method. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED SAVE AS A DRAFT · 11 DEC 16:05'),
            ('ai', [
                ('done', '<b>Draft saved.</b> The year to date is ready. The budget comparison is held.', 'Open the year to date'),
                ('wait', 'Only the budget comparison is held. I’ve asked PSL to set the prorating method.'),
            ]),
        ]),
    dict(
        id='C07-5-chart', title='Draft the BU chart and commentary', user='ada',
        chat='Draft the BU chart for November', project=PROJECT, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'Draft the BU performance chart and a few lines of commentary for November.'),
            ('ai', [
                ('steps', [('Read the approved figures', 'November totals approved 12 Dec, 09:30'),
                           ('Check the metric definitions', 'Revenue and cost set · profit before tax not set'),
                           ('Check the chart labels', 'Naira millions, same scale'),
                           ('Draft the commentary', '3 points, each with its figure')]),
                ('p', 'Profit before tax isn’t defined for business units. PSL to confirm. I’ve left it out rather than guess. The chart shows revenue and cost only.'),
                ('table', ['Business unit', 'Revenue', 'Total cost'],
                 [['Studio', '₦38.0M', '₦31.0M'],
                  ['Product', '₦31.2M', '₦25.3M'],
                  ['Advisory', '₦15.6M', '₦13.3M'],
                  ['Platform', '₦21.4M', '₦20.1M']]),
                ('card', dict(title='November BU chart and commentary · draft', k='CHECK IT, THEN SAVE', rows=[
                    ('Chart', 'Two bars per unit: revenue and total cost, in ₦ millions', 'APPROVED FIGURES'),
                    ('Point 1', 'Studio is the largest unit: revenue ₦38.0M against cost ₦31.0M.', 'APPROVED FIGURES'),
                    ('Point 2', 'Platform’s revenue of ₦21.4M is ₦1.3M above its cost of ₦20.1M.', 'APPROVED FIGURES',
                     'Revenue ₦21.4M less cost ₦20.1M is ₦1.3M. I give no reason. The figures don’t show one.'),
                    ('Point 3', 'Interest income of ₦0.7M is not in any unit.', 'APPROVED FIGURES'),
                    ('Profit before tax', 'Not shown · PSL to confirm', ''),
                ], buttons=[('pri', 'Save the draft'), ('sec', 'Change something')],
                    note='Records Ada Okafor and the time. A draft only. Adaeze Nwosu reviews it and Temisan Agbeyegbe publishes. Nothing is sent. Sample figures.')),
            ]),
            ('sys', 'YOU PRESSED SAVE THE DRAFT · 12 DEC 11:20'),
            ('ai', [
                ('done', '<b>Draft saved.</b> The chart and 3 points are ready for review.', 'Open the draft'),
                ('p', 'Shall I let Adaeze Nwosu, BU reviewer, know it’s ready?'),
                ('replies', ['Yes, let her know', 'Not now']),
            ]),
        ]),
    dict(
        id='C07-6-scope', title='Add a reporting category', user='ada',
        chat='Add Cloud services to the BU report', project=PROJECT, tag=('you', 'WAITING ON YOU'),
        turns=[
            ('you', 'We want Cloud services in the BU report. Here is the request.', [CR_FILE]),
            ('ai', [
                ('steps', [('Read the request', '2 pages'),
                           ('Check the BU list', 'Cloud services is not a BU'),
                           ('Check where its revenue sits today', 'Inside Platform'),
                           ('Check the past reports', '11 monthly reports and the year to date')]),
                ('p', 'The request says “from 1 January 2027” and doesn’t say what happens to 2026. Two questions. Is Cloud services a new business unit, or a service line inside Platform?'),
                ('replies', ['A service line inside Platform', 'A new business unit']),
            ]),
            ('you', 'A service line inside Platform. Don’t touch 2026.'),
            ('ai', [
                ('p', 'Understood. A service line changes how Platform is shown. It doesn’t add a unit, so the shares of shared costs don’t change. Here is what it touches.'),
                ('card', dict(title='Reporting change · Cloud services', k='CHECK IT, THEN SEND FOR DECISION', rows=[
                    ('The change', 'Show Cloud services as a service line inside Platform', 'REQUEST + YOU'),
                    ('Effective from', '1 January 2027', 'REQUEST'),
                    ('Past reports', 'Not restated · 11 monthly reports and the year to date stay as published', 'FROM YOU',
                     'You said not to touch 2026. If this changes, every revised report is labelled and the original is kept.'),
                    ('Business units', 'Still 4 · shares of shared costs unchanged', 'THE BU RULE'),
                    ('Needs setup', 'Map version 4: Cloud services accounts to the new line', 'THE MAP'),
                    ('Who else must agree', 'PSL to confirm', ''),
                ], buttons=[('pri', 'Send for decision'), ('sec', 'Change something')],
                    note='Records Ada Okafor and the time. Changes no report and no map. The decision and any rework come next.')),
            ]),
            ('sys', 'YOU PRESSED SEND FOR DECISION · 12 DEC 15:15'),
            ('ai', [
                ('done', '<b>Sent for decision.</b> Nothing in the 2026 reports has changed.', 'Open the change'),
                ('wait', 'Held until the decision is made. I’m drafting map version 4 so it is ready, but I won’t use it until it is approved.'),
            ]),
        ]),
    dict(
        id='C07-91-cant', title='Can’t: someone without the role asks', user='bisi',
        chat='Publish the BU totals', project=PROJECT, tag=None,
        turns=[
            ('you', 'Publish the November BU totals.'),
            ('ai', [
                ('p', 'You can’t publish the BU totals. <b>Temisan Agbeyegbe</b>, BU publisher, does, after <b>Adaeze Nwosu</b>, BU reviewer, approves.'),
                ('box', dict(icon='lock', k='PUBLISH THE BU TOTALS · NOT YOURS TO DO', title='Business unit totals · November 2026',
                             lines=[('', 'Returned for the Cloud hosting line · not yet approved'),
                                    ('', '<span class="tag t-wait">WAITING ON ADA OKAFOR</span>')],
                             buttons=[('sec', 'Let Temisan know'), ('link', 'Open the BU totals')])),
                ('p', 'Shall I let them know when it is ready? It sends them an internal reminder only.'),
            ]),
            ('you', 'Who is the executive in the exception allocation?'),
            ('ai', [
                ('p', 'That isn’t available to you.'),
                ('p', 'Executive allocations are restricted. The BU report only shows their total. I can show you that total. Want it?'),
                ('replies', ['Show the total']),
            ]),
        ]),
]
