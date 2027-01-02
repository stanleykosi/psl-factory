"""A whole year's management accounts from made-up books (P71 findings). Expected amounts are worked out here from the made-up postings.

Real services and PostgreSQL; the stored read, the account maps and the "ledger checks approved" answer are set up as in the gap tests.
"""
import copy
import re
from decimal import Decimal as D
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from apps.finance import books_rules, intuit_connection as oauth, ledger_layout, ledger_schedules, month_books, month_finished, report_gaps, report_inputs
from apps.finance import report_ledger, reports
from apps.finance.report_models import ReportEdition, ReportInput, ReportLedgerLayout

from . import test_finance_generation as fixtures
from . import test_finance_report_gaps as gaps
from . import test_intuit_connection as grants
from .test_finance_report_ledger import account

NOV = '2026-11'
QUIET = month_books.NO_POSTINGS_WORDS


def money(value):
    return None if value is None else format(D(value), '.2f')


# number: (type, workbook row, statement line, January to November, debit positive)
PL = {
    '401': ('Income', 90, 'revenue', [-1000*m for m in range(1, 11)] + [2500]),      # November is a net credit note
    '402': ('Income', 99, 'revenue', [-500]*5 + [0]*6),                              # nothing posted after May
    '403': ('Income', 97, 'revenue', [-10*m for m in range(1, 12)]),
    '501': ('Cost of Goods Sold', 91, 'direct_cost', [100*m for m in range(1, 11)] + [-300]),
    '502': ('Expense', 130, 'expenses', [50]*3 + [0]*8),                             # nothing posted after March
    '503': ('Expense', 102, 'staff', [200]*11),
    '504': ('Expense', 143, 'depreciation', [30]*11),
    '505': ('Expense', 140, 'expenses', [7*m for m in range(1, 12)]),
    '601': ('Other Income', 100, 'other_income', [-40]*11),
    '701': ('Other Expense', 101, 'finance_cost', [5*m for m in range(1, 12)]),
}
PRIOR = {'401': -700, '505': 90}
BS = {   # number: (type, workbook row, balance sheet line, opening, closing)
    '310': ('Fixed Asset', 18, 12, 9000, 9000), '311': ('Fixed Asset', 19, 12, -1000, -1330),
    '204': ('Other Current Liability', 60, 21, 200, 150),
    '303': ('Equity', 85, 26, -5000, -5000), '304': ('Equity', 87, 28, -2000, -2000 + sum(PRIOR.values())),
}
MAPS = [(n, {'revenue': 'revenue', 'direct_cost': 'direct_cost', 'staff': 'staff_cost'}.get(v[2], 'opex'), 'direct', 'BaaS')
        for n, v in PL.items() if n not in ('502', '503')] + [('502', 'opex', 'pool', None), ('503', 'staff_cost', 'pool', None)]


def books(blank_zero=True):
    rows = []
    for n, (kind, _, _, months) in PL.items():
        rows.append(account(n, kind, money(sum(months)), money(PRIOR[n]) if n in PRIOR else None,
                            months=[None if blank_zero and v == 0 else money(v) for v in months]))
    for n, (kind, _, _, opening, closing) in BS.items():
        rows.append(account(n, kind, money(closing), money(opening)))
    return finish(dict(start='2026-11-01', through='2026-11-30', complete=True, lane='company', period=NOV, issues={},
                       counts=dict(JournalEntry=2, lines=8, customer=0, classified=0, Invoice=0, Payment=0, Budget=0), accounts=rows))


def finish(data):
    """The bank is whatever makes the trial balance add up to zero."""
    rows = [r for r in data['accounts'] if r['number'] != '301']

    def total(key):
        return -sum(D(r[key]) for r in rows if r[key] is not None)
    data['accounts'] = rows + [account('301', 'Bank', money(total('closing')), money(total('opening')))]
    data['counts'].update(trial=sum(r['closing'] is not None for r in data['accounts']),
                          profit=sum(bool(r['monthly']) for r in data['accounts']))
    return data


def expected():
    out = {}
    for prefix, pick in (('', lambda m: m[10]), ('previous_', lambda m: m[9]), ('ytd_', sum)):
        line = {}
        for _, _, name, months in PL.values():
            line[name] = line.get(name, 0) - pick(months)
        out.update({prefix + k: D(v) for k, v in line.items()})
        out[prefix + 'profit'] = D(sum(line.values()))
    for n in (12, 21, 26, 28):
        out[f'balance{n}'] = D(sum(closing * (-1 if kind in ('Equity', 'Other Current Liability') else 1)
                                   for kind, _, line, _, closing in BS.values() if line == n))
    out['balance8'] = D(-sum(sum(p[3]) for p in PL.values()) - sum(b[4] for b in BS.values()))
    out['balance29'] = out['ytd_profit']
    return out


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class YearCase(gaps.GapCase):
    period = NOV
    maps_from = '2026-01'

    def setUp(self):
        self.addCleanup(setattr, gaps, 'MAPS', gaps.MAPS)
        gaps.MAPS = MAPS
        super().setUp()
        self.map_from(self.maps_from)
        ReportLedgerLayout.objects.all().delete()
        salt = 'b' * 40
        rows = {n: v[1] for n, v in {**PL, **BS}.items()} | {'301': 3}
        ReportLedgerLayout.objects.create(case=self.case, company=report_ledger.company_key(oauth.options()), sha256='c' * 64,
                                          rows={'salt': salt, 'rows': {ledger_layout.tag(salt, n): [r, ''] for n, r in rows.items()}})

    def map_from(self, first):
        self.rules['D06.account_bu_maps'] = [dict(rule, from_period=first) for rule in gaps.maps_rule(NOV)]

    def split_from(self, first):
        weights = [dict(bu=books_rules.unit_key(u), weight=w)
                   for u, w in [('BaaS', '40'), ('IT Services', '20'), ('SaaS', '20'), ('Core Banking', '20')]]
        self.rules['D07.allocation_pool_rules'] = [dict(
            entity=books_rules.entity(oauth.options()['realm']), pool='shared-costs', metric='opex', excluded_accounts=[],
            excluded_bu_keys=[], method='fixed_weights', weights=weights, from_period=first, to_period='2026-12')]

    def assert_figures(self, row):
        self.assertEqual({k: self.amount(row, k) for k in expected()}, expected())

    def words(self, kind='accounts'):
        return {m['key']: m['instead'] for m in self.card(kind)['missing']}

    def detail(self, row):
        self.client.force_login(self.lead)
        return self.client.get(f"{self.base}/edition/{row['id']}").json()


class NoPostings(YearCase):
    def test_blank_months_give_the_same_report_as_stated_zeros(self):
        self.read_books(books())
        self.assert_figures(self.draft('accounts'))

    def test_blank_months_can_be_sent_and_approved_as_provisional(self):
        self.read_books(books())
        sent = self.act(self.draft('accounts'), 'submitted').json()
        self.assertEqual((sent['hold'], sent['allowed']), ('', ['returned', 'approved']))

    def test_the_label_is_shown_on_connected_books(self):
        self.read_books(books())
        self.client.force_login(self.lead)
        view = self.client.get(self.url('accounts', NOV)).json()['books']
        row = next(r for r in view['rows'] if r['number'] == '402')
        self.assertEqual((row['months'][5], row['months_words'][5]), ('0.00', QUIET))
        self.assertEqual((row['months'][0], row['months_words'][0]), ('-500.00', ''))
        self.assertFalse([a for a in view['amounts'] if 'note' in a])

    def test_confirming_costs_in_connected_books_keeps_quiet_months(self):
        self.read_books(books())
        self.client.force_login(self.lead)
        view = self.client.get(self.url('accounts', NOV)).json()['books']
        selection = [dict(ref=r['ref'], code=r['code'], unit=r['unit']) for r in view['rows'] if r['source'] == 'costs']
        response = self.post(self.url('accounts', NOV).replace('/generate/', '/ledger/'), source='costs', pin=view['pin'], prior='0',
                             selection=selection, confirmed=True, note='Made-up check')
        self.assertEqual(response.status_code, 201, response.content[:300])
        records = ReportInput.objects.get(source='costs').records
        ref = 'GL-' + ledger_schedules.identity(dict(id='502'))
        quiet = [r for r in records if r['reference'].startswith(ref) and r['account'].endswith(QUIET)]
        self.assertEqual([(r['date'][:7], r['amount']) for r in quiet], [(f'2026-{m:02d}', '0.00') for m in range(4, 12)])
        self.assertNotIn('-0.00', [r['amount'] for r in records])

    def test_the_draft_says_once_which_accounts_had_quiet_months(self):
        self.read_books(books())
        row = self.draft('accounts')
        self.assertEqual(row['no_postings'], [dict(account='402 Private account 402', months='June to November 2026'),
                                              dict(account='502 Private account 502', months='April to November 2026')])
        self.assertNotIn('No postings', str(row['not_in']))
        book = self.workbook(row)
        self.assertEqual((book.value('No postings', 'A2'), book.value('No postings', 'B3')),
                         ('402 Private account 402', 'April to November 2026'))
        from apps.agents import report_answers
        self.assertIn('count as ₦0: 402 Private account 402', report_answers.reply(row, 'Report summary'))

    def test_a_quiet_staff_account_keeps_the_other_staff_figures(self):
        data = books()
        data['accounts'].append(account('509', 'Expense', '60.00', months=['12.00']*5 + [None]*6))
        gaps.MAPS = MAPS + [('509', 'staff_cost', 'pool', None)]
        self.map_from('2026-01')
        self.read_books(finish(data))
        row = self.draft('accounts')
        self.assertEqual([self.amount(row, k) for k in ('staff', 'previous_staff', 'ytd_staff')], [-200, -200, -2260])

    def test_units_with_quiet_rows(self):
        self.split_from('2026-01')
        gaps.MAPS = [('402', 'revenue', 'direct', 'IT Services') if m[0] == '402' else m for m in MAPS]
        self.map_from('2026-01')
        self.read_books(books())
        row = self.draft('units')
        self.assertFalse([m for m in row['not_in'] if m['key'] in ('assignment', 'split')])
        self.assertEqual(self.amount(row, 'J4'), 0)   # a unit whose only income account is quiet shows 0, not unknown

    def test_a_quiet_account_with_no_unit_asks_for_nothing(self):
        self.split_from('2026-01')
        self.rules['D06.account_bu_maps'] = [r for r in self.rules['D06.account_bu_maps']
                                             if not (r['account'] == '502' and r['from_period'] == '2026-01')]
        data = books()
        next(a for a in data['accounts'] if a['number'] == '502').update(monthly=[None]*11, closing='0.00')
        self.read_books(finish(data))
        self.rules['D06.account_bu_maps'] = [r for r in self.rules['D06.account_bu_maps'] if r['account'] != '502']
        row = self.draft('units')
        self.assertFalse([m for m in row['not_in'] if m['key'] in ('assignment', 'split')], row['not_in'])

    def test_what_stays_unknown(self):
        def known(data, number='402', index=5):
            target = next(a for a in data['accounts'] if a['number'] == number)
            cells = ledger_schedules.monthly_figures(data)[target['id']]
            return cells[index][0] if index < len(cells) else None
        self.assertEqual(known(books()), '0.00')
        self.assertIsNone(known(dict(books(), complete=False)))
        self.assertIsNone(known(dict(books(), issues={'income': 'partial'})))
        absent = books()
        next(a for a in absent['accounts'] if a['number'] == '402').update(monthly=[])
        self.assertEqual(ledger_schedules.monthly_figures(absent)['402'], [])
        unreconciled = books()
        next(a for a in unreconciled['accounts'] if a['number'] == '402').update(closing='-2600.00')
        self.assertIsNone(known(unreconciled))
        self.assertIsNone(known(books(), index=11))

    def test_the_stored_reading_is_not_changed(self):
        read = self.read_books(books())
        before = (copy.deepcopy(read.payload), read.fingerprint)
        self.draft('accounts')
        read.refresh_from_db()
        self.assertEqual((read.payload, read.fingerprint), before)

    def test_an_older_draft_goes_out_of_date(self):
        from apps.finance import generation
        self.read_books(books())
        row = self.draft('accounts')
        saved = ReportEdition.objects.get(pk=row['id'])
        old = generation.sources(self.case, NOV, 'accounts', gap_rules='listed-gaps/v2')[3]
        ReportEdition.objects.filter(pk=saved.pk).update(result=dict(saved.result, gap_rules='listed-gaps/v2', source_pin=old))
        card = self.card('accounts')
        self.assertEqual(card['action']['label'], 'Make an updated version')
        self.assertEqual(self.draft('accounts')['version'], 2)

    def test_an_approved_older_edition_stays_current(self):
        from apps.finance import generation
        self.read_books(books())
        row = self.draft('accounts')
        self.act(row, 'submitted')
        self.act(row, 'approved')
        saved = ReportEdition.objects.get(pk=row['id'])
        old = generation.sources(self.case, NOV, 'accounts', gap_rules='listed-gaps/v2', historical=True)[3]
        ReportEdition.objects.filter(pk=saved.pk).update(result=dict(saved.result, gap_rules='listed-gaps/v2', source_pin=old))
        view = self.detail(row)
        self.assertEqual((view['state'], view['stale']), ('approved', False))


class OneLine(YearCase):
    """An income account on the other income line, with account maps only from November."""
    maps_from = NOV

    def other_income(self, line='other', monthly='-25.00'):
        data = books()
        data['accounts'].append(account('409', 'Income', money(D(monthly) * 11), None, months=[monthly] * 11))
        gaps.MAPS = MAPS + ([('409', line, 'company', None)] if line else [])
        self.map_from(NOV)
        self.read_books(finish(data))

    def other(self, row):
        return [self.amount(row, k) for k in ('other_income', 'previous_other_income', 'ytd_other_income', 'ytd_revenue')]

    def test_an_other_income_account_stays_on_its_line_all_year(self):
        self.other_income()
        self.assertEqual(self.other(self.draft('accounts')), [65, 65, 715, expected()['ytd_revenue']])

    def test_the_reported_months_line_wins_over_an_earlier_one(self):
        self.other_income()
        november = self.rules['D06.account_bu_maps']
        gaps.MAPS = MAPS + [('409', 'revenue', 'company', None)]
        earlier = [dict(r, from_period='2026-10', to_period='2026-10') for r in gaps.maps_rule('2026-10') if r['account'] == '409']
        self.rules['D06.account_bu_maps'] = november + earlier
        self.assertEqual(self.other(self.draft('accounts')), [65, 65, 715, expected()['ytd_revenue']])

    def test_an_income_account_with_no_line_is_listed_not_guessed(self):
        self.other_income(line=None)
        why = '1 income account needs a report line. Choose it in Setup › Finance rules › Management accounts.'
        self.assertIn(why, self.words()['sales'])
        self.assertIsNone(self.amount(self.draft('accounts'), 'revenue'))

    def test_months_without_maps_use_the_reported_months_units(self):
        self.read_books(books())
        self.draft('units')
        posted = ReportInput.objects.get(source='posted').records
        self.assertEqual({r['unit'] for r in posted if r['date'][:7] < NOV and r['code'] in (*report_inputs.SALES, 'sales_total')}, {'BaaS'})


class OnlyWhatMatters(YearCase):
    def controls(self, **changed):
        checks = dict.fromkeys(('result', 'earnings', 'balanced', 'assets', 'banks', 'movement', 'bridge', 'opening', 'closing'), True)
        return dict(values={}, checks=dict(checks, **changed))

    def test_an_unread_supporting_count_empties_nothing(self):
        for name in ('Deposit', 'Transfer', 'Purchase', 'JournalEntry', 'Class', 'Department', 'Budget', 'journal'):
            with self.subTest(name=name):
                data = dict(books(), issues={name: 'unexpected_reply'})
                read = self.read_books(data)
                link = self.link(read, 'costs')
                self.assertTrue(ledger_schedules.complete_inventory(link, 'costs'))
        self.read_books(dict(books(), issues={'Deposit': 'unexpected_reply'}))
        self.assert_figures(self.draft('accounts'))

    @staticmethod
    def link(read, source):
        from types import SimpleNamespace
        return SimpleNamespace(reading=read, selection=[dict(ref=ledger_schedules.identity(a), code='rent')
                                                        for a in read.payload['accounts'] if ledger_schedules.schedule(a, source)])

    def test_a_failed_cash_check_keeps_the_profit_and_loss(self):
        self.read_books(dict(books(), controls=self.controls(opening=False)))
        self.assertEqual(self.words()['position'], 'Balance sheet lines that need them are not filled. The accounting statements disagree.')
        row = self.draft('accounts')
        profit = {k: v for k, v in expected().items() if not k.startswith('balance')}
        self.assertEqual({k: self.amount(row, k) for k in profit}, profit)

    def test_what_does_affect_the_figures_still_empties_them(self):
        for source, data in (('costs', dict(books(), issues={'income': 'partial'})),
                             ('costs', dict(books(), controls=self.controls(result=False))),
                             ('costs', dict(books(), controls=self.controls(earnings=False))),
                             ('position', dict(books(), issues={'controls': 'unavailable'}))):
            with self.subTest(source=source, issues=data['issues']):
                self.assertFalse(ledger_schedules.complete_inventory(self.link(self.read_books(data), source), source))


class TheCard(YearCase):
    def balance_accounts(self, closing=('400.00', '400.00'), second=(None, '60.00')):
        data = books()
        data['accounts'] += [account('911', 'Other Current Asset', *closing), account('912', 'Other Current Asset', *second)]
        return finish(data)

    def test_the_card_names_only_what_will_be_filled(self):
        data = books()
        next(a for a in data['accounts'] if a['number'] == '403').update(monthly=['-10.00']*9 + [None, '-110.00'])
        self.read_books(data)
        card = self.card('accounts')
        self.assertFalse([w for w in card['from_books'] if w.startswith(('Income', 'Direct costs'))], card['from_books'])
        why = 'QuickBooks gives no figure for 403 Private account 403 in October 2026, so no total is worked out.'
        listed = {m['key']: m['instead'] for m in card['missing']}
        self.assertIn(why, listed['sales'])
        self.assertIn(why, listed['costs'])

    def test_the_instruction_stays_after_the_press(self):
        self.read_books(self.balance_accounts(second=('60.00', '60.00')))
        line = '2 accounts need a report line. Choose it in Connected books.'
        self.assertIn(line, self.words()['position'])
        self.draft('accounts')
        self.assertIn(line, self.words()['position'])
        self.client.force_login(self.lead)
        view = self.client.get(self.url('accounts', NOV)).json()['books']
        selection = [dict(ref=r['ref'], code=r['code'] or 'other_assets', unit='') for r in view['rows'] if r['source'] == 'position']
        prior = next((i['prior'] for i in self.client.get(self.url('accounts', NOV)).json()['inputs'] if i['source'] == 'position'), '0')
        done = self.post(self.url('accounts', NOV).replace('/generate/', '/ledger/'), source='position', pin=view['pin'], prior=prior,
                         selection=selection, confirmed=True, note='Made-up check')
        self.assertEqual(done.status_code, 201, done.content[:300])
        card = self.card('accounts')
        self.assertNotIn('position', [m['key'] for m in card['missing']])
        self.assertIn('Opening and closing balances are in.', card['text'])

    def test_both_reasons_are_said_together(self):
        self.read_books(self.balance_accounts())
        said = self.words()['position']
        self.assertIn('2 accounts need a report line. Choose it in Connected books.', said)
        self.assertIn('QuickBooks lists no closing balance for 912 Private account 912, and a missing closing balance is never '
                      'counted as ₦0.', said)

    def units_setup(self, first):
        self.map_from(first)
        self.split_from(first)
        self.read_books(books())

    def test_units_card_says_which_months_are_missing(self):
        self.units_setup('2026-10')   # only October is set, so November has nothing to lend the earlier months
        for rules in self.rules.values():
            rules[:] = [dict(r, to_period='2026-10') for r in rules]
        said = self.words('units')
        self.assertIn('Account maps are missing for January to September and November 2026.', said['assignment'])
        self.assertNotIn('October', said['assignment'].split('.')[1])
        row = self.draft('units')
        hold = self.act(row, 'submitted').json()['hold']
        self.assertIn('Account maps are missing for January to September and November 2026.', hold)
        self.assertNotIn('not agree', hold)

    def test_units_card_with_the_whole_year_set_lists_neither(self):
        self.units_setup('2026-01')
        self.assertFalse({'assignment', 'split'} & set(self.words('units')))
        row = self.draft('units')
        wrong = dict(label='January 2026 earned sales less ledger', difference='5.00', passed=False)
        self.assertIn('1 check does not agree', reports.approval_hold(ReportEdition.objects.get(pk=row['id']), [], [wrong]))

    def test_units_card_counts_accounts_with_no_unit(self):
        self.split_from('2026-01')
        self.map_from('2026-01')
        self.rules['D06.account_bu_maps'] = [r for r in self.rules['D06.account_bu_maps'] if r['account'] not in ('501', '505')]
        self.read_books(books())
        self.assertIn('2 accounts have no business unit for January to November 2026.', self.words('units')['assignment'])

    def test_arrived_items_leave_the_list(self):
        self.read_books(books())
        self.draft('accounts')
        self.client.force_login(self.lead)
        self.supply('pay', fixtures.with_zero_inventory('pay', '2026-11-04,P,salary,SaaS,200'), period=NOV)
        card = self.card('accounts')
        self.assertIn('HR’s payroll is in.', card['text'])
        self.assertNotIn('pay', [m['key'] for m in card['missing']])


class WhatWasFound(YearCase):
    """Made-up books again: each test is one thing the review of this change found."""
    NEEDS_LINE = '1 income account needs a report line. Choose it in Setup › Finance rules › Management accounts.'

    def unplaced(self):
        """An income account with no report line beside the ones that have one."""
        data = books()
        data['accounts'].append(account('409', 'Income', '-275.00', months=['-25.00'] * 11))
        self.map_from(NOV)
        self.read_books(finish(data))

    def test_other_income_is_not_shown_as_0_when_income_is_not_worked_out(self):
        self.unplaced()
        card = self.card('accounts')
        self.assertIn('Direct costs, expenses and depreciation', card['from_books'])
        row = self.draft('accounts')
        self.assertEqual([self.amount(row, k) for k in ('other_income', 'previous_other_income', 'ytd_other_income')], [None] * 3)
        gap = next(f['gap'] for f in row['figures'] if f['key'] == 'other_income')
        self.assertIn('sales by customer and product', gap)

    def test_a_payroll_file_does_not_hide_that_other_income_waits(self):
        self.unplaced()
        self.client.force_login(self.lead)
        self.supply('pay', fixtures.with_zero_inventory('pay', '\n'.join(
            f'2026-{m:02d}-04,P{m},salary,SaaS,200' for m in range(1, 12))), period=NOV)
        for kind in ('accounts', 'units'):
            self.assertNotIn('other income', ' '.join(self.card(kind)['from_books']).lower(), kind)
        row = self.draft('accounts')
        self.assertEqual([self.amount(row, k) for k in ('other_income', 'previous_other_income', 'ytd_other_income')], [None] * 3)

    def test_sales_supplied_for_the_year_leave_other_income_to_the_books(self):
        self.read_books(books())
        self.client.force_login(self.lead)
        self.supply('sales', fixtures.with_zero_inventory('sales', '\n'.join(
            f'2026-{m:02d}-03,S{m},Example,baas,verification,BaaS,1,100,' for m in range(1, 12))), period=NOV)
        self.assertIn('other income', ' '.join(self.card('accounts')['from_books']).lower())
        row = self.draft('accounts')
        self.assertEqual([self.amount(row, k) for k in ('other_income', 'ytd_other_income')], [D(40), D(440)])

    def test_an_income_account_that_gets_a_number_keeps_its_income(self):
        def read(number, key):
            data = books()
            late = dict(account('X9', 'Income', '-275.00', months=['-25.00'] * 11), number=number, unique=bool(number))
            data['accounts'].append(late)
            gaps.MAPS = MAPS + [(key, 'revenue', 'direct', 'BaaS')]
            self.map_from('2026-01')
            self.read_books(finish(data))
        revenue = -PL['401'][3][10] - PL['402'][3][10] - PL['403'][3][10] + 25
        read('', 'qbo-X9')
        row = self.draft('accounts')
        self.assertEqual(self.amount(row, 'revenue'), D(revenue))
        read('409', '409')
        self.assertTrue(self.detail(row)['stale'])
        again = self.draft('accounts')
        self.assertEqual(self.amount(again, 'revenue'), D(revenue))
        self.assertIsNotNone(self.amount(again, 'profit'))

    def test_a_missing_line_is_not_called_a_disagreement(self):
        self.unplaced()
        sent = self.act(self.draft('accounts'), 'submitted').json()
        self.assertIn(self.NEEDS_LINE, sent['hold'])
        self.assertNotIn('not agree', sent['hold'])
        self.assertNotIn('approved', sent['allowed'])

    def statement_unread(self, **later):
        first = books()
        first['issues'] = {'cash': 'unavailable'}
        self.read_books(first)
        row = self.draft('accounts')
        data = books()
        data['counts']['Deposit'] = 9
        data.update(later)
        self.read_books(data)
        return row

    def test_a_later_read_that_answers_more_makes_the_draft_out_of_date(self):
        row = self.statement_unread()
        self.assertTrue(self.detail(row)['stale'])
        card = self.card('accounts')
        self.assertEqual(card['action']['label'], 'Make an updated version')
        self.assertIsNotNone(self.amount(self.draft('accounts'), 'balance8'))

    def test_a_later_read_with_a_failed_cash_check_makes_the_draft_out_of_date(self):
        self.read_books(books())
        row = self.draft('accounts')
        data = dict(books(), controls=dict(values={}, checks=dict(opening=False)))
        data['counts']['Deposit'] = 9
        self.read_books(data)
        self.assertTrue(self.detail(row)['stale'])
        self.draft('accounts')
        self.assertIn('The accounting statements disagree.', self.words()['position'])

    def test_the_split_is_not_in_while_months_still_lack_it(self):
        def own_february():
            """February's own rule waits for salaries, and November's percentages never replace it."""
            self.split_from(NOV)
            rule, = self.rules['D07.allocation_pool_rules']
            self.rules['D07.allocation_pool_rules'].append(
                dict(rule, from_period='2026-02', to_period='2026-02', method='salary_weighted', weights=[]))
            return rule
        self.map_from('2026-01')
        own_february()
        self.read_books(books())
        self.draft('units')
        own_february()['weights'][0]['weight'] = '50'
        card = self.card('units')
        self.assertNotIn('How shared costs are divided is in.', card['text'])
        self.assertIn('The records changed since this version.', card['text'])
        said = {m['key']: m['instead'] for m in card['missing']}
        self.assertIn('for February 2026 uses salaries or headcount, so it waits for HR’s payroll.', said['split'])
        self.assertNotIn('Setup', said['split'])

    def test_account_maps_that_arrived_leave_the_list(self):
        self.without_maps_for('505')
        self.read_books(books())
        self.assertIn('assignment', {m['key'] for m in self.draft('units')['not_in']})
        self.map_from('2026-01')
        self.split_from('2026-01')
        card = self.card('units')
        self.assertIn('Business unit assignments', card['text'])
        self.assertIn(' in.', card['text'])
        self.assertFalse({'assignment', 'split'} & {m['key'] for m in card['missing']})

    def without_maps_for(self, *numbers):
        self.split_from('2026-01')
        self.map_from('2026-01')
        self.rules['D06.account_bu_maps'] = [r for r in self.rules['D06.account_bu_maps'] if r['account'] not in numbers]

    def test_sales_supplied_for_the_year_need_no_unit_on_income_accounts(self):
        self.without_maps_for('401', '403')
        self.read_books(books())
        self.client.force_login(self.lead)
        days = '\n'.join(f'2026-{m:02d}-03,S{m},Example,baas,verification,BaaS,1,100,' for m in range(1, 12))
        self.supply('sales', fixtures.with_zero_inventory('sales', days), period=NOV)
        self.assertNotIn('no business unit', self.words('units').get('assignment', ''))

    def test_other_income_with_no_map_needs_no_unit(self):
        self.without_maps_for()
        data = books()
        data['accounts'].append(account('409', 'Income', '-275.00', months=['-25.00'] * 11))
        layout = ReportLedgerLayout.objects.get()
        layout.rows['rows'][ledger_layout.tag(layout.rows['salt'], '409')] = [
            next(row for row, code in ledger_layout.INCOME_ROWS.items() if code == 'other_income'), '']
        ReportLedgerLayout.objects.all().delete()
        ReportLedgerLayout.objects.create(case=self.case, company=layout.company, sha256='d' * 64, rows=layout.rows)
        self.read_books(finish(data))
        self.assertNotIn('no business unit', self.words('units').get('assignment', ''))

    def test_the_reply_carries_every_field_the_contract_requires(self):
        from apps.core.factory_api import finance_reports
        self.split_from('2026-01')
        data = books(blank_zero=False)
        self.read_books(data)
        reply = self.draft('accounts')
        self.assertNotIn('no_postings', reply)
        self.assertLessEqual(set(finance_reports.DETAIL['required']), set(reply))

    def test_an_older_unit_report_says_no_internal_ids(self):
        row = ReportEdition(kind='units', result=dict(gap_rules='listed-gaps/v2', not_in=[]))
        check = dict(label='Business unit assignments', difference=None, passed=False,
                     action='Assign GL-0123456789abcdef to a unit, a pool or the company for 2026-01')
        self.assertEqual(reports.approval_hold(row, [], [check]),
                         'This report can’t be approved yet. Some amounts have no business unit or split. Make an updated version.')

    def test_a_payroll_file_for_one_month_is_listed_before_the_press(self):
        self.read_books(books())
        self.client.force_login(self.lead)
        self.supply('pay', fixtures.with_zero_inventory('pay', '2026-11-04,P,salary,SaaS,200'), period=NOV)
        self.assertIn('Supply records or confirm no activity for January to October 2026.', self.words()['pay'])

    def test_two_months_in_a_row_are_two_items(self):
        months = [f'2026-{m:02d}' for m in (1, 4, 6, 7, 9, 10)]
        self.assertEqual(report_gaps.months_text(months), 'January, April, June, July, September and October 2026')
        self.assertEqual(report_gaps.months_text(['2026-03'] + [f'2026-{m:02d}' for m in range(6, 12)]),
                         'March and June to November 2026')


class EarlierMonths(YearCase):
    """Design engineer, 2 Jan 2027: the year's earlier months use the reported month's business units and shared cost percentages."""
    UNITS = 'January to October 2026 use November 2026’s business units.'
    SPLIT = 'Shared costs for January to March 2026 are divided with November 2026’s percentages.'   # nothing shared after March

    def set_up(self, maps='2026-01', split='2026-01'):
        self.map_from(maps)
        self.split_from(split)

    def amounts(self, row):
        return {f['key']: f['amount'] for f in row['figures']}

    def own(self, rules, month, **change):
        """The same rules, written for one earlier month with something changed."""
        return [dict(r, from_period=month, to_period=month, **change) for r in rules]

    def pool(self, month, weight):
        rule, = self.rules['D07.allocation_pool_rules']
        return dict(rule, from_period=month, to_period=month,
                    weights=[dict(w, weight=weight if n == 0 else '20') for n, w in enumerate(rule['weights'])])

    def test_novembers_rules_give_the_same_report_as_the_whole_year_set(self):
        self.set_up()
        self.read_books(books())
        whole = self.draft('units')
        self.assertNotIn('month_notes', whole)
        self.set_up(NOV, NOV)
        self.assertTrue(self.detail(whole)['stale'])   # the same amounts, but where they come from has changed
        row = self.draft('units')
        self.assertEqual(row['version'], 2)
        self.assertEqual(self.amounts(row), self.amounts(whole))
        self.assertTrue([v for v in self.amounts(row).values() if v is not None])
        self.assertFalse({'assignment', 'split'} & {m['key'] for m in row['not_in']})
        self.assertEqual(row['month_notes'], [self.UNITS, self.SPLIT])

    def test_it_is_said_once_on_the_card_the_report_the_workbook_and_by_chidi(self):
        from apps.agents import report_answers
        self.set_up(NOV, NOV)
        self.read_books(books())
        for text in (self.card('units')['text'], None):
            row = self.draft('units') if text is None else None
            text = self.card('units')['text'] if text is None else text
            self.assertEqual([text.count(s) for s in (self.UNITS, self.SPLIT)], [1, 1], text)
        view = self.detail(row)
        self.assertEqual(view['month_notes'], [self.UNITS, self.SPLIT])
        cells = [v for v, _ in self.workbook(row).read('Earlier months').values()]
        self.assertEqual(cells, ['How the earlier months are worked out', self.UNITS, self.SPLIT])
        self.assertIn(self.UNITS, str(report_answers.reply(view, 'Give me a summary')))
        self.assertNotIn('month_notes', self.draft('accounts'))
        self.assertNotIn('business units.', self.card('accounts')['text'])

    def test_a_month_with_its_own_maps_keeps_them(self):
        self.set_up(NOV, NOV)
        october = self.own([r for r in gaps.maps_rule(NOV) if r['account'] == '401'], '2026-10', bu=books_rules.unit_key('SaaS'))
        self.rules['D06.account_bu_maps'] += october
        by_month = report_gaps.year_rules(self.case, NOV)[0]
        self.assertEqual({a: r[1] for a, r in by_month['2026-10'].items()}, {'401': 'SaaS'})   # nothing else is filled in for it
        self.assertEqual(by_month['2026-09'], by_month[NOV])
        self.assertEqual(report_gaps.carried(self.case, NOV)[0], set(report_gaps.year_to('2026-09')))
        self.read_books(books())
        posted = {(r['date'][:7], r['unit']) for r in (self.draft('units') and ReportInput.objects.get(source='posted').records)
                  if r['code'] in (*report_inputs.SALES, 'sales_total')}
        self.assertEqual({u for m, u in posted if m == '2026-10'}, {'SaaS', report_gaps.UNASSIGNED})
        self.assertEqual({u for m, u in posted if m != '2026-10'}, {'BaaS'})

    def test_a_month_with_its_own_split_keeps_it_and_an_unclear_one_is_not_filled_in(self):
        self.set_up(NOV, NOV)
        rules = self.rules['D07.allocation_pool_rules']
        rules += [self.pool('2026-10', '90'), self.pool('2026-09', '10'), self.pool('2026-09', '30')]
        found, excluded, _ = report_gaps.split_policy(self.case, report_gaps.year_to(NOV))
        key = '@shared-costs'
        self.assertEqual([found[m, key]['BaaS'] for m in ('2026-10', '2026-08', NOV)], [D(90), D(40), D(40)])
        self.assertNotIn(('2026-09', key), found)
        self.assertEqual(excluded['2026-09', key], set(report_inputs.UNITS))
        self.assertEqual({m for m, _ in report_gaps.carried(self.case, NOV)[1]}, set(report_gaps.year_to('2026-08')))

    def test_an_unclear_rule_in_the_reported_month_is_not_carried(self):
        self.set_up(NOV, NOV)
        self.rules['D07.allocation_pool_rules'].append(self.pool(NOV, '70'))
        self.rules['D06.account_bu_maps'] += [r for r in gaps.maps_rule(NOV) if r['account'] == '401']
        by_month, pools = report_gaps.year_rules(self.case, NOV)
        self.assertNotIn('401', by_month['2026-10'])
        self.assertNotIn('shared-costs', pools['2026-10'])
        self.assertFalse(report_gaps.split_policy(self.case, report_gaps.year_to(NOV))[0])

    def rent(self, unit, *extra):
        """Finance's own cost file: 100.00 of rent a month for this unit or pool."""
        rows = [f'2026-{m:02d}-04,C{m},R101,rent,{unit},100' for m in range(1, 12)]
        self.client.force_login(self.lead)
        self.supply('costs', fixtures.with_zero_inventory('costs', '\n'.join([*rows, *extra])), period=NOV)

    def by_unit(self, month, line):
        """The line for BaaS, IT Services, SaaS and Bank in any month, as the report works it out."""
        from apps.finance.generation import Run
        from apps.finance.report_layout import col
        sheet = Run(self.case, NOV, 'units', self.lead).calculate().layout.sheets['Income stat'][line]
        cells = [sheet.get(col(2 + 12 * n + month - 1)) for n in range(4)]
        return [D(str(c[0] if isinstance(c, tuple) else c or 0)) for c in cells]

    def test_a_supplied_split_still_wins_with_its_own_percentages(self):
        """November's pool is for running costs only. March has a direct cost in the pool and Finance's own split: that split is used."""
        self.set_up('2026-01', NOV)
        self.read_books(books())
        self.rent('SaaS', '2026-03-09,C99,D10,implementation_cost,@shared-costs,300')
        self.supply('split', '2026-03-01,W1,@shared-costs,BaaS,50\n2026-03-01,W2,@shared-costs,IT Services,50', period=NOV)
        self.assertNotIn('shared-costs', report_gaps.year_rules(self.case, NOV)[1]['2026-03'])
        self.assertIn('shared-costs', report_gaps.year_rules(self.case, NOV)[1]['2026-04'])
        row = self.draft('units')
        self.assertEqual(self.by_unit(3, 5), [D(150), D(150), D(0), D(0)])
        self.assertNotIn('month_notes', row)
        self.assertFalse({'assignment', 'split'} & {m['key'] for m in row['not_in']})

    def test_shared_costs_in_a_supplied_file_say_whose_percentages_they_use(self):
        """No account map uses the pool: the sentence follows the amounts, not the maps."""
        gaps.MAPS = [(n, line, 'direct' if how == 'pool' else how, 'BaaS') for n, line, how, _ in MAPS]
        self.set_up(NOV, NOV)
        self.read_books(books())
        self.rent('@shared-costs')
        split = 'Shared costs for January to October 2026 are divided with November 2026’s percentages.'
        self.assertIn(split, self.card('units')['text'])
        row = self.draft('units')
        self.assertEqual(row['month_notes'], [self.UNITS, split])
        self.assertEqual(self.by_unit(1, 11)[1:], [D(20), D(20), D(20)])

    def test_nothing_is_said_when_no_amount_uses_novembers_values(self):
        self.set_up(NOV, NOV)
        self.read_books(books())
        self.rent('SaaS')
        self.assertIn(self.UNITS, self.card('units')['text'])   # income still takes its unit from the maps
        self.assertNotIn('Shared costs for', self.card('units')['text'])
        days = '\n'.join(f'2026-{m:02d}-03,S{m},Example,it,it,IT Services,1,100,' for m in range(1, 12))
        self.supply('sales', fixtures.with_zero_inventory('sales', days), period=NOV)
        self.assertNotIn('business units.', self.card('units')['text'])
        self.assertNotIn('month_notes', self.draft('units'))

    def test_a_kobo_left_over_is_listed_apart_and_does_not_stop_the_report(self):
        self.set_up(NOV, NOV)
        data = books()
        rent = next(a for a in data['accounts'] if a['number'] == '502')
        rent.update(monthly=[None] * 10 + ['12345.67'], closing='12345.67')
        self.read_books(finish(data))
        row = self.draft('units')
        self.assertEqual(self.by_unit(11, 11)[1:], [D('2469.13')] * 3)   # 12,345.67 at 40, 20, 20 and 20 gives 12,345.66
        self.assertEqual(self.amount(row, 'rounding'), D('0.01'))
        self.assertNotIn('split', {m['key'] for m in row['not_in']})
        self.assertEqual(self.act(row, 'submitted').json()['hold'], '')

    def says_the_same(self):
        """The card before the press and the draft made from it: the same sentences, and the same words for a missing split."""
        card = self.card('units')
        row = self.draft('units')
        for words in (self.UNITS, self.SPLIT):
            self.assertEqual(words in card['text'], words in row.get('month_notes', []), (words, card['text'], row.get('month_notes')))
        said = {m['key']: m['instead'] for m in card['missing']}.get('split', '')
        check = next((c for c in row['checks'] if c['label'] == 'How shared costs are divided' and not c['passed']), None)
        self.assertEqual(bool(said), bool(check), (said, check))
        if said:
            self.assertIn(said.split('not filled. ', 1)[1], check['action'])
        return row, said

    def staff_by_salaries(self):
        rule, = self.rules['D07.allocation_pool_rules']
        self.rules['D07.allocation_pool_rules'].append(
            {**rule, 'pool': 'staff-costs', 'metric': 'staff_cost', 'method': 'salary_weighted', 'weights': []})

    def test_a_staff_split_with_the_payroll_in_asks_for_the_percentages(self):
        """HR's payroll is in, some of it shared. The report does not work percentages out from pay, so it never says to wait for it."""
        self.set_up(NOV, NOV)
        self.staff_by_salaries()
        self.read_books(books())
        rows = '\n'.join(f'2026-{m:02d}-04,P{m},salary,SaaS,150\n2026-{m:02d}-04,Q{m},allowances,@staff-costs,50' for m in range(1, 12))
        self.client.force_login(self.lead)
        self.supply('pay', fixtures.with_zero_inventory('pay', rows), period=NOV)
        said = self.says_the_same()[1]
        self.assertIn('The split of staff costs for January to November 2026 uses salaries or headcount', said)
        self.assertIn('Supply the percentages in a split file.', said)
        self.assertNotIn('waits for', said)
        self.supply('split', '\n'.join(f'2026-{m:02d}-01,W{m}{u},@staff-costs,{u},50' for m in range(1, 12) for u in ('BaaS', 'SaaS')), period=NOV)
        self.assertEqual(self.act(self.draft('units'), 'submitted').json()['hold'], '')

    def test_a_shared_account_stated_as_zero_needs_no_split(self):
        self.set_up(NOV, NOV)
        self.rules['D07.allocation_pool_rules'] = []
        data = books()
        next(a for a in data['accounts'] if a['number'] == '502').update(monthly=['0.00'] * 11, closing='0.00')
        self.read_books(finish(data))
        self.assertEqual(self.says_the_same()[1], '')

    def test_costs_the_draft_leaves_out_are_not_spoken_for_on_the_card(self):
        """A books schedule from an earlier read, and a new read with an expense that has no report line: the costs are withheld."""
        self.set_up(NOV, NOV)
        self.read_books(books())
        self.draft('accounts')
        data = books()
        data['accounts'].append(account('599', 'Expense', '110.00', months=['10.00'] * 11))
        self.read_books(finish(data))
        self.assertNotIn(self.SPLIT, self.says_the_same()[0].get('month_notes', []))

    def test_income_and_cost_left_over_are_two_lines(self):
        self.set_up(NOV, NOV)
        self.rules['D07.allocation_pool_rules'] = []
        for rule in self.rules['D06.account_bu_maps']:
            if rule['account'] == '401':
                rule.update(treatment='pool', bu=None, pool='shared-costs')
        data = books()
        for number, november in (('401', '-500.01'), ('502', '100.01')):
            row = next(a for a in data['accounts'] if a['number'] == number)
            row.update(monthly=[None] * 10 + [november], closing=november)
        self.read_books(finish(data))
        self.client.force_login(self.lead)
        self.supply('split', '2026-11-01,W1,@shared-costs,BaaS,50\n2026-11-01,W2,@shared-costs,SaaS,50', period=NOV)
        row = self.draft('units')
        names = {f['key']: f['label'] for f in row['figures'] if f['key'].startswith('rounding')}
        self.assertEqual(names, {'rounding': 'Shared costs · left over after rounding', 'rounding_income': 'Shared income · left over after rounding'})
        self.assertEqual((self.amount(row, 'rounding'), self.amount(row, 'rounding_income')), (D('-0.01'), D('-0.01')))

    def test_the_next_rules_version_leaves_an_approved_report_as_it_was_signed(self):
        self.set_up(NOV, NOV)
        self.read_books(books())
        row = self.draft('units')
        for action in ('submitted', 'approved'):
            self.assertEqual(self.act(row, action).status_code, 200)
        following = 'listed-gaps/v5'
        with patch.multiple(report_gaps, RULES=following, CARRY_RULES=(*report_gaps.CARRY_RULES, following),
                            PLAIN_RULES=(*report_gaps.PLAIN_RULES, following), MAPPED_RULES=(*report_gaps.MAPPED_RULES, following)):
            self.assertFalse(self.detail(row)['stale'])

    def test_only_the_same_year_and_one_month_alone_are_untouched(self):
        self.set_up(NOV, NOV)
        self.assertFalse(any(report_gaps.year_rules(self.case, '2027-02')[0].values()))
        self.assertEqual(report_gaps.carried(self.case, '2027-02'), (set(), set()))
        self.assertEqual(report_gaps.account_maps(self.case, '2026-10'), {})   # what October itself has does not change
        self.assertFalse(report_gaps.setup_split(self.case, ['2026-10']))

    def test_staff_costs_still_wait_for_hr(self):
        self.set_up(NOV, NOV)
        rule, = self.rules['D07.allocation_pool_rules']
        staff = {k: v for k, v in rule.items() if k != 'weights'} | dict(pool='staff-costs', metric='staff_cost', method='salary_weighted', weights=[])
        self.rules['D07.allocation_pool_rules'].append(staff)
        gaps.MAPS = MAPS
        self.rules['D06.account_bu_maps'] = [dict(r, pool='staff-costs') if r['account'] == '503' else r for r in self.rules['D06.account_bu_maps']]
        self.read_books(books())
        row = self.draft('units')
        self.assertIn('pay', {m['key'] for m in row['not_in']})
        self.assertNotIn('split', self.words('units'))   # nothing to set in Setup: it waits for HR's payroll, which is listed
        self.assertNotIn('split', report_gaps.unit_gaps(self.case, NOV))
        self.assertFalse([k for k in report_gaps.setup_split(self.case, report_gaps.year_to(NOV)) if k[1] == '@staff-costs'])
        self.assertEqual(row['month_notes'], [self.UNITS, self.SPLIT])

    def older(self, *actions):
        from apps.finance import generation
        self.set_up(NOV, NOV)
        self.read_books(books())
        row = self.draft('units')
        for action in actions:
            self.assertEqual(self.act(row, action).status_code, 200)
        saved = ReportEdition.objects.get(pk=row['id'])
        pin = generation.sources(self.case, NOV, 'units', gap_rules='listed-gaps/v3', historical=bool(actions))[3]
        self.assertNotEqual(pin, saved.result['source_pin'])
        ReportEdition.objects.filter(pk=saved.pk).update(result=dict(saved.result, gap_rules='listed-gaps/v3', source_pin=pin))
        return row

    def test_an_older_draft_goes_out_of_date_once(self):
        self.assertTrue(self.detail(self.older())['stale'])
        self.assertFalse(self.detail(self.draft('units'))['stale'])

    def test_an_approved_older_report_reads_as_it_was_signed(self):
        view = self.detail(self.older('submitted', 'approved'))
        self.assertEqual((view['state'], view['stale']), ('approved', False))


class StaysCurrent(YearCase):
    def controls(self, assets):
        return dict(values=dict(assets=assets), checks={})

    def reread(self, change=None, **extra):
        data = books()
        data['counts']['Deposit'] = 9   # the read differs; no amount does
        data.update(extra)
        if change:
            change(data)
        return self.read_books(data)

    def test_a_new_read_with_the_same_amounts_keeps_the_draft_current(self):
        self.read_books(books())
        row = self.draft('accounts')
        self.reread()
        view = self.detail(row)
        self.assertFalse(view['stale'])
        self.assertIn('submitted', view['allowed'])
        self.assertNotEqual(self.card('accounts')['action']['label'], 'Make an updated version')
        self.act(row, 'submitted')
        self.reread()
        self.assertEqual(self.act(row, 'approved').status_code, 200)

    def test_making_the_other_report_does_not_age_this_one(self):
        self.split_from('2026-01')
        self.read_books(books())
        row = self.draft('accounts')
        self.reread()
        self.draft('units')
        self.assertEqual(ReportInput.objects.filter(source='costs').count(), 1)
        self.assertFalse(self.detail(row)['stale'])

    def test_connected_books_keeps_the_confirmation(self):
        self.read_books(books())
        self.draft('accounts')
        self.reread()
        self.client.force_login(self.lead)
        view = self.client.get(self.url('accounts', NOV)).json()['books']
        self.assertTrue(all(s['accepted'] for s in view['schedules']))

    def behind(self, row):
        return self.detail(row).get('behind')

    def test_a_draft_that_fell_behind_says_why_and_what_to_do(self):
        from apps.agents import chat_reports
        from apps.agents.assistant_models import AssistantConversation
        from uuid import uuid4
        # the report page asks whether the month's approval covers the latest reading; here it follows the card's stand-in
        self.enterContext(patch.object(month_finished, 'covers', side_effect=lambda read: self.checked.return_value))
        self.read_books(books())
        row = self.draft('accounts')
        self.assertIsNone(self.behind(row))
        moved = books()
        moved['accounts'][0]['closing'] = money(D(moved['accounts'][0]['closing']) + D('10.00'))
        read = self.read_books(moved)
        today = timezone.localtime(read.created_at)
        changed = (f'QuickBooks’ figures for November 2026 changed since this version. They were read again on '
                   f'{today.day} {today:%B %Y}.')
        self.assertEqual(self.behind(row), f'{changed} Make an updated version to use them.')
        self.assertIn(f'Version 1, draft. {changed} Make an updated version to use them.', self.card('accounts')['text'])
        self.checked.return_value = False
        self.assertIn(f'{changed} Check the new figures first, under Ledger checks, then make an updated version.', self.card('accounts')['text'])
        self.checked.return_value = True
        conversation = AssistantConversation.objects.create(case=self.case, actor=self.lead, persona='chidi')
        reply = chat_reports.handle(conversation, 'Show November 2026 management accounts', {}, str(uuid4()))
        self.assertIn(f'{changed} Make an updated version to use them. I’ve withheld its figures.', reply.answer)
        self.read_books(books())   # the figures moved back
        self.assertIsNone(self.behind(row))

    def test_only_the_records_changed(self):
        self.enterContext(patch.object(month_finished, 'covers', return_value=True))
        self.read_books(books())
        row = self.draft('accounts')
        self.supply('budget', '\n'.join(f'2026-{m:02d}-01,Plan{m},baas,200' for m in range(1, 13)), NOV)
        self.assertEqual(self.behind(row), 'The records changed since this version. Make an updated version to use them.')
        self.assertIn('Approved budget for the year is in.', self.card('accounts')['text'])   # what arrived is named on the card
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(f"{self.base}/edition/{row['id']}").json()['behind'],
                         'The records changed since this version. The Finance Lead can make an updated version.')

    def test_any_changed_amount_makes_it_out_of_date(self):
        def bump(number, key, index=None):
            def change(data):
                target = next(a for a in data['accounts'] if a['number'] == number)
                if index is None:
                    target[key] = money(D(target[key]) + D('0.01'))
                else:
                    target['monthly'][index] = money(D(target['monthly'][index]) + D('0.01'))
            return change
        self.read_books(books(), )
        self.read_books(dict(books(), controls=self.controls('10.00')))
        row = self.draft('accounts')
        for title, extra, change in (('opening', {}, bump('310', 'opening')), ('closing', {}, bump('204', 'closing')),
                                     ('month', {}, bump('501', 'monthly', 0)),
                                     ('total', dict(controls=self.controls('10.01')), None),
                                     ('failed', dict(error='unavailable'), None)):
            with self.subTest(title=title):
                self.reread(change, **dict(dict(controls=self.controls('10.00')), **extra))
                self.assertTrue(self.detail(row)['stale'])
        self.reread(controls=self.controls('10.00'))
        self.assertFalse(self.detail(row)['stale'])


class PlainWords(YearCase):
    SYSTEM_WORDS = r'GL-[0-9a-f]|20\d\d-\d\d|@|deferred_tax|directors_balance'

    def drafts(self):
        self.map_from('2026-10')
        self.rules['D06.account_bu_maps'] = [dict(r, to_period='2026-10') for r in self.rules['D06.account_bu_maps']]
        self.split_from(NOV)
        data = books()
        data['accounts'] += [account('911', 'Other Current Asset', '400.00', '400.00'), account('912', 'Other Current Asset', '60.00', '60.00')]
        self.read_books(finish(data))
        return self.draft('accounts'), self.draft('units')

    def test_no_system_words_on_the_review_screen(self):
        for row in self.drafts():
            hold = self.act(row, 'submitted').json()['hold']
            said = [hold] + [v for m in row['not_in'] for v in m.values()]
            said += [v for c in row['checks'] for v in (c['label'], c['action'])]
            said += [v for f in row['figures'] for v in (f['gap'], f.get('note', ''), *f['trace'])]
            self.assertEqual([t for t in said if re.search(self.SYSTEM_WORDS, t)], [])

    def test_one_line_per_cause(self):
        accounts, units = self.drafts()
        lines = [c['action'] for c in units['checks'] if c['label'] == 'Business unit assignments']
        self.assertEqual(lines, ['Account maps are missing for January to September and November 2026. Set them in Setup › Finance rules › '
                                 'Management accounts.'])
        self.assertFalse([c for c in accounts['checks'] if 'balances are missing' in c['action']])   # no balances file at all

    def test_the_trace_names_the_account(self):
        self.read_books(books())
        row = self.draft('accounts')
        trace = ' | '.join(t for f in row['figures'] for t in f['trace'])
        self.assertIn('401 Private account 401, November 2026', trace)
        self.assertIn('301 · Bank · closing', trace)
        self.assertNotIn('Private account 301', str(row))

    def test_the_workbook_says_the_month_in_words(self):
        self.read_books(books())
        book = self.workbook(self.draft('accounts'))
        self.assertTrue(book.value('Income statement', 'A1').startswith('November 2026'))
        self.assertEqual(book.value('Finance review', 'B1'), 'November 2026')
        cells = [str(value) for value, _ in book.read('Finance review').values() if value is not None]
        self.assertEqual([c for c in cells if re.search(r'GL-[0-9a-f]|^20\d\d-\d\d$', c)], [])
