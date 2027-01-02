"""Management accounts and the Business-unit report go ahead and list what is missing (23 Dec 2026).

Real services and PostgreSQL; the month's books are stored as the report preparation stores them, all figures made up. The ledger check
line has its own tests, so here its one predicate (`month_hub.ledger_checked` / the card's `ledger` input) is stood in for.
"""
from datetime import datetime, timedelta, timezone as dt_tz
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from apps.core import briefings
from apps.core.models import Audit, Case
from apps.finance import books_rules, intuit_connection as oauth, generation, ledger_layout, month_finished, month_hub, preparation, report_gaps, report_ledger, reports
from apps.finance.report_books import Book
from apps.finance.report_models import (ReportEdition, ReportInput, ReportLedgerLayout, ReportLedgerReading, ReportLedgerSource,
                                       ReportPreparation)
from apps.identity import staff, teams

from . import test_finance_generation as fixtures
from . import test_intuit_connection as grants
from .helpers import rev
from .test_finance_report_ledger import LedgerReportCase, account

PERIOD = '2026-01'
# number: (QuickBooks type, closing, the line of the reference workbook it sits on)
CHART = {'301': ('Bank', '1120.00', 3), '401': ('Income', '-1000.00', 90), '402': ('Income', '-500.00', 99),
         '501': ('Cost of Goods Sold', '100.00', 91), '502': ('Expense', '50.00', 130), '503': ('Expense', '200.00', 102),
         '504': ('Expense', '30.00', 143)}
MAPS = [('401', 'revenue', 'direct', 'BaaS'), ('402', 'revenue', 'direct', 'IT Services'), ('501', 'direct_cost', 'direct', 'BaaS'),
        ('502', 'opex', 'pool', None), ('503', 'staff_cost', 'pool', None), ('504', 'opex', 'direct', 'SaaS'), ('301', 'asset', 'company', None)]


def made_up_books():
    accounts = [account(n, kind, closing, '0.00' if kind == 'Bank' else None, months=() if kind == 'Bank' else [closing])
                for n, (kind, closing, _) in CHART.items()]
    return dict(start='2026-01-01', through='2026-01-31', complete=True, lane='company', period=PERIOD, issues={},
                counts=dict(trial=7, profit=6, JournalEntry=2, lines=8, customer=0, classified=0, Invoice=0, Payment=0, Budget=0),
                accounts=accounts)


def maps_rule(period=PERIOD):
    rows = []
    for number, line, treatment, unit in MAPS:
        rows.append(dict(account=number, report_line=line, metric=line, treatment=treatment, entity=books_rules.entity(oauth.options()['realm']), from_period=period, to_period=period,
                         bu=books_rules.unit_key(unit) if unit else None, pool='shared-costs' if treatment == 'pool' else None))
    return rows


def shared_split(period=PERIOD):
    weights = [dict(bu=books_rules.unit_key(u), weight=w) for u, w in
               [('BaaS', '40'), ('IT Services', '20'), ('SaaS', '20'), ('Core Banking', '20')]]
    return [dict(entity=books_rules.entity(oauth.options()['realm']), pool='shared-costs', metric='opex',
                 excluded_accounts=[], excluded_bu_keys=[], method='fixed_weights', weights=weights, from_period=period, to_period=period)]


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class GapCase(LedgerReportCase):
    period = PERIOD

    def setUp(self):
        super().setUp()
        self.rules = {'D06.account_bu_maps': maps_rule(), 'D07.allocation_pool_rules': []}
        self.enterContext(patch.object(report_gaps, '_rule', side_effect=lambda case, component: self.rules.get(component, [])))
        self.checked = self.enterContext(patch.object(month_hub, 'ledger_checked', return_value=True))
        real = month_hub.input_item

        def input_item(actor, case, period, key):
            item = real(actor, case, period, key)
            if key == 'ledger':
                item.update(state='ready', needs=None)
            return item
        self.enterContext(patch.object(month_hub, 'input_item', side_effect=input_item))
        salt = 'b' * 40
        ReportLedgerLayout.objects.create(case=self.case, company=report_ledger.company_key(oauth.options()), sha256='c' * 64,
                                          rows={'salt': salt, 'rows': {ledger_layout.tag(salt, n): [row, ''] for n, (_, _, row) in CHART.items()}})

    def read_books(self, data=None):
        data = data or made_up_books()
        return ReportLedgerReading.objects.create(case=self.case, actor=self.lead, period=data['period'], lane='company', grant=self.tag,
                                                  payload=data, fingerprint=report_ledger.fingerprint(
                                                      self.case, data['period'], 'company', self.tag, data))

    def card(self, key, actor=None):
        self.client.force_login(actor or self.lead)
        response = self.client.get(f'{self.base}/month/{self.period}')
        self.assertEqual(response.status_code, 200, response.content[:300])
        return next(r for r in response.json()['hub']['reports'] if r['key'] == key)

    def press(self, kind, pin=None, actor=None):
        self.client.force_login(actor or self.lead)
        pin = pin or self.card(kind)['pin']
        self.client.force_login(actor or self.lead)
        return self.post(f'{self.base}/month/{self.period}/draft/{kind}', pin=pin or 'none')

    def work(self, kind):
        """Chidi's worker, until this report's press is done."""
        while ReportPreparation.objects.filter(case=self.case, period=self.period, kind=kind, state__in=('queued', 'running')).exists():
            self.assertTrue(preparation.process())
        return ReportPreparation.objects.get(case=self.case, period=self.period, kind=kind)

    def draft(self, kind):
        response = self.press(kind)
        self.assertEqual(response.status_code, 200, response.content[:400])
        job = self.work(kind)
        self.assertNotIn('press', job.findings)
        self.client.force_login(self.lead)
        return self.client.get(f'{self.base}/edition/{job.edition_id}').json()

    def invite(self, role):
        team = teams.create_team(self.admin, self.case.pk, role, f'Made-up {role} team')
        _, token = staff.invite_person(self.admin, self.case.pk, f'gap-{role}', f'Made-up {role}', f'gap-{role}@example.test',
                                       rev(self.case), role=role, mode='lead', team_id=team.pk)
        return staff.accept(token, 'SyntheticTestFinanceAccount-23!')

    def act(self, row, action, actor=None):
        self.client.force_login(actor or self.lead)
        url = f"{self.base}/edition/{row['id']}"
        detail = self.client.get(url).json()
        return self.post(url, action=action, pin=detail['pin'], note='Made-up check')

    def workbook(self, row):
        self.client.force_login(self.lead)
        response = self.client.get(f"{self.base}/edition/{row['id']}/file")
        self.assertEqual(response.status_code, 200, response.content[:100])
        return Book(response.content)

    @staticmethod
    def figures(row):
        return {f['key']: f for f in row['figures']}

    def amount(self, row, key):
        value = self.figures(row)[key]['amount']
        return None if value is None else Decimal(value)


class AccountsFromBooks(GapCase):
    def check_replaced_total(self, source, absent, detail):
        from apps.finance.generation import Run
        data = made_up_books()
        data['accounts'] = [a for a in data['accounts'] if a['number'] not in absent]
        data['counts'].update(trial=len(data['accounts']), profit=len(data['accounts']) - 1)
        data['accounts'][0]['closing'] = str(-sum(Decimal(a['closing']) for a in data['accounts'][1:]))
        self.read_books(data)
        self.draft('accounts')
        posted = ReportInput.objects.get(source='posted')
        self.assertEqual({r['code'] == 'staff_total' for r in posted.records}, {source == 'pay'})
        self.supply(source, fixtures.with_zero_inventory(source, detail))
        data['counts']['JournalEntry'] += 1
        self.read_books(data)
        run = Run(self.case, PERIOD, 'accounts', self.lead)
        self.assertNotIn('posted', run.batches)
        self.assertNotIn('posted', run.withheld_ledger)
        latest = self.draft('accounts')
        self.assertNotIn('posted', ReportEdition.objects.get(pk=latest['id']).result['input_ids'])
        self.assertTrue(ReportInput.objects.filter(pk=posted.pk).exists())

    def test_sales_only_fallback_retires_without_payroll(self):
        self.check_replaced_total('sales', {'503'}, '2026-01-03,S1,Example,baas,verification,BaaS,1,1500,')

    def test_payroll_only_fallback_retires_without_sales(self):
        self.check_replaced_total('pay', {'401', '402'}, '2026-01-04,P,salary,SaaS,200')

    def test_mixed_batch_retains_only_the_uncovered_payroll(self):
        from apps.finance.generation import Run
        self.read_books()
        self.draft('accounts')
        self.supply('sales', fixtures.with_zero_inventory('sales', '2026-01-03,S1,Example,baas,verification,BaaS,1,1500,'))
        run = Run(self.case, PERIOD, 'accounts', self.lead)
        self.assertEqual([r['code'] for r in run.rows['posted']], ['staff_total'])
        self.assertGreater(len(ReportInput.objects.get(source='posted').records), 1)

    def test_the_card_says_it_can_go_ahead_and_lists_what_is_missing_even_while_a_preparation_waits(self):
        self.read_books()
        ReportPreparation.objects.create(actor=self.lead, case=self.case, period=PERIOD, kind='accounts', state='waiting', revision=1,
                                         available=timezone.now())
        card = self.card('accounts')
        self.assertEqual((card['state_label'], card['action']['kind'], card['action']['label']), ('Can go ahead', 'draft', 'Prepare the draft'))
        self.assertEqual([m['key'] for m in card['missing']], ['sales', 'pay', 'cash', 'budget', 'register', 'schedules'])
        self.assertEqual(card['missing'][1], {'key': 'pay', 'what': 'HR’s payroll', 'who': 'HR',
                                              'instead': 'Staff costs are the total QuickBooks has recorded. Nothing is split by unit.'})
        self.assertIn('Staff costs, as a total', card['from_books'])
        self.assertFalse(ReportInput.objects.exists())   # nothing is confirmed before the press

    def test_preview_cannot_replace_an_intervening_edition(self):
        self.read_books()
        pin = self.card('accounts')['pin']
        row = self.draft('accounts')
        current = report_gaps.plan(self.lead, self.case, PERIOD, 'accounts')
        # Only the current edition changes. No input or ledger reading changes.
        old = ReportEdition.objects.get(pk=row['id'])
        ReportEdition.objects.create(case=old.case, actor=old.actor, period=old.period, kind=old.kind, version=2,
                                     name=old.name, key=old.key, sha256=old.sha256, size=old.size, result=old.result)
        self.assertEqual(self.press('accounts', current['pin']).status_code, 409)
        self.assertNotEqual(pin, current['pin'])
        self.assertEqual(ReportEdition.objects.count(), 2)

    def test_missing_register_cannot_waive_incomplete_cash_or_unexplained_checks(self):
        self.read_books()
        self.supply('cash', '2026-01-02,Tax,tax_paid,0')
        row = self.draft('accounts')
        self.assertNotIn('cash', [item['key'] for item in row['not_in']])
        self.assertTrue(row['hold'])
        saved = ReportEdition.objects.get(pk=row['id'])
        unknown = dict(label='Unrelated comparison', difference=None, passed=False)
        self.assertIsNotNone(reports.approval_hold(saved, [], [unknown]))
        self.assertNotIn('approved', self.act(row, 'submitted').json()['allowed'])

    def test_with_only_the_books(self):
        self.read_books()
        row = self.draft('accounts')
        self.assertEqual({k: self.amount(row, k) for k in ('revenue', 'direct_cost', 'staff', 'depreciation', 'expenses', 'profit')},
                         dict(revenue=1500, direct_cost=-100, staff=-200, depreciation=-30, expenses=-50, profit=1120))
        figures = self.figures(row)
        for key in ('revenue', 'staff', 'ytd_revenue', 'ytd_staff'):
            self.assertEqual(figures[key]['note'], report_gaps.TOTAL_NOTE, key)
        self.assertEqual(figures['depreciation']['note'], report_gaps.REGISTER_NOTE)
        # closing bank cash comes from the books; adjusted cash lines, budgets and unsupplied splits stay empty, never zero
        self.assertEqual(self.amount(row, 'cash48'), 1120)
        for key, words in [('cash23', 'the cash adjustments'), ('cash45', 'the cash adjustments'), ('annual_revenue', 'the approved budget'),
                           ('note36', 'HR’s payroll'), ('driver3', 'the sales by customer and product')]:
            self.assertIsNone(figures[key]['amount'], key)
            self.assertIn(words, figures[key]['gap'], key)
        self.assertEqual(figures['cash45']['gap'][:22], 'Can’t be worked out ye')
        self.assertEqual([m['key'] for m in row['not_in']], ['sales', 'pay', 'cash', 'budget', 'register', 'schedules'])
        # the ledger ties agree: nothing is counted twice
        self.assertTrue(all(c['passed'] for c in row['checks'] if 'less ledger' in c['label']), row['checks'])
        # the press is the evidence that the Lead used the books' figures
        used = {s.batch.source for s in ReportLedgerSource.objects.all()}
        self.assertEqual(used, {'costs', 'position', 'posted'})
        self.assertEqual(set(Audit.objects.filter(action='finance.ledger_schedule_confirmed').values_list('actor', flat=True)), {self.lead.pk})
        book = self.workbook(row)
        self.assertEqual(list(book.paths)[0], 'What’s not in yet')
        self.assertEqual(book.value('What’s not in yet', 'A3'), 'HR’s payroll')
        self.assertEqual(book.value('Income statement', 'H20'), Decimal('-0.2'))
        header = 4 + len(row['checks'])
        for key in ('revenue', 'depreciation'):
            n = header + 1 + row['figures'].index(figures[key])
            self.assertEqual(book.value('Finance review', f'F{n}'), figures[key]['note'])
        self.assertIsNone(book.value('Income statement', 'C9'))   # no budget: an empty cell, not 0

    def test_a_detailed_input_replaces_the_total_and_is_never_added_to_it(self):
        self.read_books()
        self.draft('accounts')
        self.client.force_login(self.lead)
        self.supply('pay', fixtures.with_zero_inventory('pay', '2026-01-04,P,salary,SaaS,200'))
        card = self.card('accounts')
        self.assertEqual(card['action']['label'], 'Make an updated version')
        self.assertIn('HR’s payroll is in.', card['text'])
        first = ReportEdition.objects.get(kind='accounts')
        row = self.draft('accounts')
        self.assertEqual((row['version'], self.amount(row, 'staff'), self.amount(row, 'profit')), (2, -200, 1120))
        self.assertNotIn('note', self.figures(row)['staff'])
        self.assertEqual(self.amount(row, 'note36'), 200)
        self.assertNotIn('pay', [m['key'] for m in row['not_in']])
        self.assertTrue(ReportEdition.objects.filter(pk=first.pk, version=1).exists())
        # sales too
        self.client.force_login(self.lead)
        self.supply('sales', fixtures.with_zero_inventory('sales', '2026-01-03,S1,Example,baas,verification,BaaS,1,1000,\n'
                                                          '2026-01-03,S2,Example,it,it,IT Services,1,500,'))
        row = self.draft('accounts')
        self.assertEqual((self.amount(row, 'revenue'), self.amount(row, 'profit'), self.amount(row, 'note9')), (1500, 1120, 1000))
        self.assertNotIn('note', self.figures(row)['revenue'])
        data = made_up_books()
        data['accounts'][-1]['closing'] = data['accounts'][-1]['monthly'][0] = '31.00'   # a read with another amount
        data['accounts'][0]['closing'] = '1119.00'
        self.read_books(data)
        latest = self.draft('accounts')
        self.assertNotIn('posted', ReportEdition.objects.get(pk=latest['id']).result['input_ids'])
        self.assertTrue(ReportInput.objects.filter(source='posted').exists())
        self.assertFalse(latest['hold'], latest['checks'])

    def test_each_input_missing_in_turn_with_the_others_in(self):
        sales = fixtures.with_zero_inventory('sales', '2026-01-03,S1,Example,baas,verification,BaaS,1,1000,\n'
                                             '2026-01-03,S2,Example,it,it,IT Services,1,500,')
        files = dict(sales=sales, pay=fixtures.with_zero_inventory('pay', '2026-01-04,P,salary,SaaS,200'), cash='2026-01-10,none,,',
                     budget=fixtures.with_zero_inventory('budget', '\n'.join(f'2026-{n:02d}-01,T{n},baas,900' for n in range(1, 13))))
        self.read_books()
        for left_out in (None, *files):
            with self.subTest(left_out=left_out):
                expected = [k for k in (left_out,) if k] + ['register', 'schedules']
                row = self.fresh_month(files, left_out)
                self.assertEqual(sorted(m['key'] for m in row['not_in']), sorted(expected))
                self.assertEqual(self.amount(row, 'profit'), 1120)

    def fresh_month(self, files, left_out):
        """The same month with every file but one, in a rolled-back transaction."""
        from django.db import transaction
        with transaction.atomic():
            self.client.force_login(self.lead)
            for source, lines in files.items():
                if source != left_out:
                    self.supply(source, lines)
            row = self.draft('accounts')
            transaction.set_rollback(True)
        return row

    def test_an_account_with_no_line_leaves_its_schedule_out_and_no_total_is_worked_out(self):
        data = made_up_books()
        data['accounts'].append(account('599', 'Expense', '0.00', months=['0.00']))
        data['counts'].update(trial=8, profit=7)
        self.read_books(data)
        card = self.card('accounts')
        self.assertIn('1 account needs a report line', next(m for m in card['missing'] if m['key'] == 'costs')['instead'])
        row = self.draft('accounts')
        for key in ('direct_cost', 'expenses', 'staff', 'depreciation', 'profit', 'after_tax'):
            self.assertIsNone(self.amount(row, key), key)
        self.assertIn('Can’t be worked out yet', self.figures(row)['profit']['gap'])
        self.assertEqual(self.amount(row, 'revenue'), 1500)

    def test_approve_as_provisional_stores_and_shows_the_list_the_lead_saw(self):
        self.read_books()
        row = self.draft('accounts')
        sent = self.act(row, 'submitted').json()
        self.assertEqual((sent['allowed'], sent['approve_as'], sent['hold']), (['returned', 'approved'], 'provisional', ''))
        self.assertNotIn('provisional', sent)
        self.assertEqual(self.card('accounts')['state_label'], 'Ready to review')
        self.assertEqual(self.act(row, 'approved', self.member).status_code, 403)
        approved = self.act(row, 'approved')
        self.assertEqual(approved.status_code, 200, approved.content[:300])
        self.assertEqual((approved.json()['state'], approved.json()['provisional']), ('approved', True))
        saved = ReportEdition.objects.get(pk=row['id']).actions.get(action='approved')
        self.assertEqual((saved.actor_id, saved.payload['provisional']), (self.lead.pk, True))
        self.assertEqual(saved.payload['not_in'], row['not_in'])
        card = self.card('accounts')
        self.assertEqual((card['state_label'], card['tone'], [m['key'] for m in card['missing']]),
                         ('Provisional', 'warning', [m['key'] for m in row['not_in']]))
        history = self.client.get(f'{self.base}/month/{self.period}').json()['recent']
        self.assertTrue(next(r for r in history if r['id'] == row['id'])['provisional'])
        response = self.client.get(f"{self.base}/edition/{row['id']}/file")
        self.assertIn('-approved-provisional.xlsx', response['Content-Disposition'])
        book = Book(response.content)
        self.assertEqual(list(book.paths)[0], 'What’s not in yet')
        self.assertIn('Provisional', book.value('What’s not in yet', 'A1'))
        self.assertEqual(book.value('What’s not in yet', 'A4'), 'HR’s payroll')
        # the assistant says which kind of approval it is
        from apps.agents import chat_reports
        view = reports.read(self.lead, reports.source(self.lead, self.case.pk, row['id']))
        self.assertIn('as provisional. Not in it: Sales by customer and product', chat_reports._review_info(view))

    def test_a_failed_check_or_changed_books_still_refuse_with_gaps(self):
        self.read_books()
        row = self.draft('accounts')
        saved = ReportEdition.objects.get(pk=row['id'])
        self.assertIsNone(reports.approval_hold(saved, [], saved.result['checks']))
        wrong = dict(label='January 2026 earned sales less ledger', difference='5.00', passed=False)
        self.assertIn('1 check does not agree', reports.approval_hold(saved, [], [wrong]))
        # records that are in but wrong are not gaps; a figure waiting for evidence is not one either
        saved.result = dict(saved.result, problems=['Payroll and contractors'])
        self.assertIn('1 check does not agree', reports.approval_hold(
            saved, [], [dict(label='Payroll and contractors', difference=None, passed=False)]))
        self.assertIn('supporting evidence', reports.approval_hold(saved, [dict(amount='5.00', gap='Confirm coverage.')], []))
        self.act(row, 'submitted')
        data = made_up_books()
        data['accounts'][-1]['closing'] = data['accounts'][-1]['monthly'][0] = '31.00'
        self.read_books(data)
        refused = self.act(row, 'approved')
        self.assertEqual(refused.status_code, 409, refused.content[:300])
        self.assertIn('The source records changed', refused.content.decode())

    def test_only_these_two_reports_with_their_figures_can_be_provisional(self):
        listed = [{'key': 'x', 'what': 'x', 'who': 'x'}]
        for kind in ('receivables', 'forecast'):
            self.assertFalse(reports.gap_listed(ReportEdition(kind=kind, result=dict(not_in=listed, ledger_sources={'costs': {}}))))
        self.assertFalse(reports.gap_listed(ReportEdition(kind='accounts', result=dict(not_in=listed, input_ids={'sales': 1}))))
        self.assertTrue(reports.gap_listed(ReportEdition(kind='units', result=dict(not_in=listed, input_ids={'costs': 1}))))
        complete = ReportEdition(kind='accounts', result=dict(not_in=[], input_ids={'costs': 1, 'position': 2}))
        self.assertIsNotNone(reports.approval_hold(complete, [dict(amount=None, gap='Not in yet · waiting for the approved budget')], []))

    def test_a_complete_report_is_approved_as_before_and_never_called_provisional(self):
        self.finances()
        self.client.force_login(self.member)
        with patch.object(report_gaps, 'lines_in', return_value=['register', 'schedules']):
            report = self.generate('accounts')
            self.assertEqual(report['not_in'], [])
            self.review(report)
            self.client.force_login(self.lead)
            row = self.client.get(f"{self.base}/edition/{report['id']}").json()
        self.assertEqual(row['state'], 'approved')
        self.assertNotIn('provisional', row)
        self.assertNotIn('approve_as', row)
        self.assertNotIn('provisional', ReportEdition.objects.get(pk=row['id']).actions.get(action='approved').payload)

    def test_an_updated_version_keeps_the_provisional_one_as_it_was_signed(self):
        self.read_books()
        row = self.draft('accounts')
        self.act(row, 'submitted')
        signed = self.act(row, 'approved').json()
        self.client.force_login(self.lead)
        self.supply('pay', fixtures.with_zero_inventory('pay', '2026-01-04,P,salary,SaaS,200'))
        card = self.card('accounts')
        self.assertEqual((card['state_label'], card['action']['label'], card['edition']),
                         ('Provisional', 'Make an updated version', row['id']))
        newer = self.draft('accounts')
        self.assertEqual(newer['version'], 2)
        self.client.force_login(self.lead)
        kept = self.client.get(f"{self.base}/edition/{row['id']}").json()
        self.assertEqual((kept['state'], kept['provisional'], kept['figures'], kept['not_in']),
                         ('approved', True, signed['figures'], signed['not_in']))

    def test_books_changed_since_the_read_refuses(self):
        self.read_books()
        pin = self.card('accounts')['pin']
        data = made_up_books()
        data['accounts'][0]['closing'] = '1130.00'   # money moved: not the books the person was shown
        self.read_books(data)
        response = self.press('accounts', pin)
        self.assertEqual(response.status_code, 409, response.content[:300])
        self.assertFalse(ReportEdition.objects.exists() or ReportInput.objects.exists() or ReportPreparation.objects.exists())

    def test_a_second_read_with_the_same_money_is_the_same_press(self):
        self.read_books()
        pin = self.card('accounts')['pin']
        data = made_up_books()
        data['counts']['JournalEntry'] = 3   # only a count differs
        self.read_books(data)
        self.assertEqual(self.card('accounts')['pin'], pin)
        self.assertEqual(self.press('accounts', pin).status_code, 200)
        self.assertEqual(self.work('accounts').state, 'draft')
        # a report line, a map or a file that moved is still a look-again
        self.rules['D06.account_bu_maps'] = [r for r in maps_rule() if r['account'] != '504']
        self.assertEqual(self.press('units', pin).status_code, 409)

    def test_ledger_checks_and_a_complete_read_are_still_needed(self):
        card = self.card('accounts')
        self.assertEqual((card['state_label'], card['action']['kind']), ('Waiting on inputs', 'read'))
        self.assertIn('a complete read of January 2026', card['text'])
        books = self.client.get(f'{self.base}/month/{self.period}').json()['hub']['books']
        self.assertTrue(books['can_read'])
        self.read_books()
        pin = self.card('accounts')['pin']
        with patch.object(month_hub, 'ledger_checked', return_value=False):
            response = self.press('accounts', pin)
        self.assertEqual(response.status_code, 422, response.content[:300])
        self.assertFalse(ReportEdition.objects.exists())

    def test_only_the_finance_lead_presses_and_pm_and_hr_are_refused(self):
        self.read_books()
        pin = self.card('accounts')['pin']
        member = self.card('accounts', self.member)
        self.assertEqual((member['state_label'], member['action'], member['pin']), ('Can go ahead', None, None))
        self.assertEqual(self.press('accounts', pin, self.member).status_code, 403)
        for role in ('pmo-lead', 'hr'):
            user = self.invite(role)
            self.client.force_login(user)
            self.assertEqual(self.post(f'{self.base}/month/{PERIOD}/draft/accounts', pin=pin).status_code, 404, role)
        self.assertFalse(ReportInput.objects.exists())


class PressInBackground(GapCase):
    """The press only asks; Chidi's worker drafts, once, with the presser's rights (2 January 2027: a press took 20 of the 30 seconds)."""

    def pressed(self, kind='accounts'):
        self.read_books()
        response = self.press(kind)
        self.assertEqual(response.status_code, 200, response.content[:400])
        self.assertEqual(response.json()['state'], 'queued')

    def job(self, kind='accounts'):
        return ReportPreparation.objects.get(case=self.case, period=PERIOD, kind=kind)

    def second_lead(self):
        return self.invite('finance-lead')

    def test_two_presses_and_a_second_lead_make_one_draft_by_the_first(self):
        self.read_books()
        pin = self.card('accounts')['pin']
        other = self.second_lead()
        for actor in (self.lead, self.lead, other):
            self.assertEqual(self.press('accounts', pin, actor).status_code, 200)
        self.assertEqual((ReportPreparation.objects.filter(kind='accounts').count(), self.job().actor_id), (1, self.lead.pk))
        self.assertFalse(ReportEdition.objects.exists() or ReportInput.objects.exists())   # nothing is drafted inside the press
        with patch('apps.agents.finance_preparation.route', side_effect=AssertionError('no AI request for a press')):
            self.assertEqual(self.work('accounts').state, 'draft')
        self.assertEqual((ReportEdition.objects.get().actor_id, self.job().findings), (self.lead.pk, {}))
        self.assertEqual(self.press('accounts', pin, other).status_code, 409)   # the old page: the draft is there now
        self.assertEqual(ReportEdition.objects.count(), 1)

    def test_a_member_is_refused_and_a_version_under_review_at_once(self):
        self.read_books()
        pin = self.card('accounts')['pin']
        self.assertEqual(self.press('accounts', pin, self.member).status_code, 403)
        self.assertFalse(ReportPreparation.objects.exists())
        row = self.draft('accounts')
        self.act(row, 'submitted')
        response = self.press('accounts', pin)
        self.assertEqual(response.status_code, 422, response.content[:300])
        self.assertIn('Return the version under review', response.json()['message'])
        self.assertEqual(self.job().state, 'submitted')

    def test_the_other_report_waits_while_one_is_being_prepared(self):
        self.read_books()
        units = self.card('units')['pin']
        self.assertEqual(self.press('accounts').status_code, 200)
        card = self.card('units')
        self.assertEqual((card['action']['kind'], card['action']['enabled'], card['action']['why']), (
            'draft', False, 'Chidi is preparing the management accounts from the same figures. Press this when it is done.'))
        response = self.press('units', units)
        self.assertEqual(response.status_code, 422, response.content[:300])
        self.assertIn('preparing the management accounts', response.json()['message'])
        self.work('accounts')
        self.assertTrue(self.card('units')['action']['enabled'])

    def test_a_correction_being_checked_is_not_overwritten(self):
        self.read_books()
        pin = self.card('accounts')['pin']
        ReportPreparation.objects.create(actor=self.lead, case=self.case, period=PERIOD, kind='accounts', state='queued', revision=1,
                                         findings={'corrects': '1', 'refresh_books': True}, available=timezone.now())
        self.assertEqual(self.press('accounts', pin).status_code, 409)
        self.assertEqual(self.job().findings, {'corrects': '1', 'refresh_books': True})

    def test_asking_to_prepare_while_a_press_runs_starts_nothing_else(self):
        self.pressed()
        before = self.job()
        self.assertEqual(preparation.request_run(self.lead, self.case.pk, PERIOD, 'accounts')['state'], 'queued')
        self.assertEqual((self.job().revision, self.job().findings), (before.revision, before.findings))

    def test_a_file_saved_while_it_runs_asks_the_person_to_look_again(self):
        self.pressed()
        self.supply('budget', '\n'.join(f'2026-{m:02d}-01,Plan{m},baas,200' for m in range(1, 13)))
        job = self.work('accounts')
        self.assertEqual((job.state, ReportEdition.objects.count()), ('failed', 0))
        self.assertIn('changed after you pressed', job.findings['press']['reason'])
        self.assertFalse(ReportInput.objects.filter(source='posted').exists())
        card = self.card('accounts')
        self.assertIn('No draft was made. The books or the records changed after you pressed.', card['text'])
        self.assertTrue(card['action']['enabled'])
        self.assertEqual(preparation.check(self.lead, self.case.pk, PERIOD, 'accounts')['message'],
                         job.findings['press']['reason'] + ' To try again, use the report’s card on the monthly Finance page.')
        self.assertEqual(self.draft('accounts')['version'], 1)

    def test_a_source_change_while_it_is_being_worked_on_keeps_the_press(self):
        self.pressed()
        preparation.claim()
        preparation.wake(self.case, PERIOD, ['accounts'], 'made_up_change')
        job = self.job()
        self.assertEqual((job.state, sorted(job.findings)), ('queued', ['draft', 'reading']))

    def test_rights_lost_before_the_worker_runs_make_no_draft(self):
        self.pressed()
        with patch.object(report_ledger, 'finance_lead_membership', return_value=None):
            job = self.work('accounts')
        self.assertEqual(job.findings['press']['reason'], 'No draft was made. The person who asked can no longer prepare this report. '
                                                          'The Finance Lead can press again.')
        self.assertFalse(ReportEdition.objects.exists() or ReportInput.objects.exists())

    def test_a_version_sent_for_review_meanwhile_is_left_alone(self):
        self.read_books()
        row = self.draft('accounts')
        data = made_up_books()
        data['accounts'][0]['closing'] = '1130.00'
        self.read_books(data)
        self.assertEqual(self.press('accounts').status_code, 200)
        card = self.card('accounts')
        self.assertEqual((card['state_label'], card['text'], card['action']['label'], card['pin']),
                         ('Queued', 'Version 1, draft. Chidi is preparing an updated version.', 'Open the accounts', None))
        preparation.reviewed(self.case, ReportEdition.objects.get(pk=row['id']), 'submitted')   # what a submission records
        self.assertFalse(preparation.process())
        self.assertEqual((ReportEdition.objects.count(), self.job().state), (1, 'submitted'))

    def read_fails(self, error='rate_limit'):
        """An ordinary read of the books that failed, stored as the month's latest."""
        return ReportLedgerReading.objects.create(case=self.case, actor=self.lead, period=PERIOD, lane='company', grant=self.tag,
                                                  payload={'error': error}, fingerprint=report_ledger.fingerprint(
                                                      self.case, PERIOD, 'company', self.tag, {'error': error}))

    def test_a_failed_read_after_a_draft_says_to_read_again(self):
        self.read_books()
        row = self.draft('accounts')
        failed = self.read_fails()
        day = timezone.localtime(failed.created_at)
        why = (f'The last read of QuickBooks for {report_gaps._month(PERIOD)}, on {day.day} {day:%B %Y}, failed. '
               f"{report_ledger.ERRORS['rate_limit']}")
        text = self.card('accounts')['text']
        self.assertIn(f'Version 1, draft. {why} Read the books again.', text)
        self.assertNotIn('records changed', text)
        self.client.force_login(self.lead)
        self.assertEqual(self.client.get(f"{self.base}/edition/{row['id']}").json()['behind'], f'{why} Read the books again.')
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(f"{self.base}/edition/{row['id']}").json()['behind'],
                         f'{why} The Finance Lead can read the books again.')

    def test_retrying_after_a_press_that_made_no_draft_leaves_the_reading_alone(self):
        from apps.agents import chat_reports
        from apps.agents.assistant_models import AssistantConversation
        from uuid import uuid4
        self.pressed()
        kept = report_ledger.latest(self.case, PERIOD, 'accounts')
        preparation.not_drafted(preparation.claim()[0], preparation.NotDrafted('Chidi could not read QuickBooks.'))
        before = self.job()
        for _ in range(2):
            answer = preparation.request_run(self.lead, self.case.pk, PERIOD, 'accounts')
        again = 'To try again, use the report’s card on the monthly Finance page.'
        self.assertEqual((answer['pressed'], answer['message']), (True, 'No draft was made. Chidi could not read QuickBooks. ' + again))
        # a member has no button on that card: they are told who has
        told = preparation.request_run(self.member, self.case.pk, PERIOD, 'accounts')
        self.assertEqual(told['message'], 'No draft was made. Chidi could not read QuickBooks. '
                         'The Finance Lead can try again from the report’s card on the monthly Finance page.')
        self.assertEqual((self.job().revision, self.job().state), (before.revision, 'failed'))
        conversation = AssistantConversation.objects.create(case=self.case, actor=self.lead, persona='chidi')
        reply = chat_reports.handle(conversation, f'Check report status for {report_gaps._month(PERIOD)} management accounts', {}, str(uuid4()))
        self.assertEqual(reply.answer.count(again), 1)
        self.assertNotIn('Retry preparation', reply.suggestions)
        self.assertNotIn(chat_reports.REFRESH, reply.suggestions)
        self.assertEqual([link['label'] for link in reply.links], ['Open the monthly page'])
        chat_reports.handle(conversation, 'Retry preparation', reply.state, str(uuid4()))   # typed anyway
        self.assertEqual(self.job().revision, before.revision)
        # a newer reading: the press's words are spent, and an ordinary preparation is offered again
        self.read_books()
        self.assertNotIn('pressed', preparation.check(self.lead, self.case.pk, PERIOD, 'accounts'))
        self.assertEqual(preparation.request_run(self.lead, self.case.pk, PERIOD, 'accounts')['state'], 'queued')
        self.assertEqual(report_ledger.latest(self.case, PERIOD, 'accounts').pk, kept.pk + 1)

    def test_changed_figures_are_said_on_an_approved_version_too(self):
        approved = self.read_books()
        covers = lambda read: 'error' not in read.payload and month_finished.same(approved.payload, read.payload)
        self.enterContext(patch.object(month_finished, 'covers', side_effect=covers))
        self.checked.side_effect = lambda actor, case, period, read: covers(read)
        row = self.draft('accounts')
        self.act(row, 'submitted')
        self.act(row, 'approved')
        self.client.force_login(self.lead)
        self.supply('pay', fixtures.with_zero_inventory('pay', '2026-01-04,P,salary,SaaS,200'))
        tomorrow = timezone.now() + timedelta(days=1)
        oauth.IntuitConnection.objects.update(refresh_until=tomorrow + timedelta(days=90))
        moved = made_up_books()
        moved['accounts'][-1]['closing'] = moved['accounts'][-1]['monthly'][0] = '31.00'
        moved['accounts'][1]['closing'] = moved['accounts'][1]['monthly'][0] = '-1001.00'
        with patch('django.utils.timezone.now', return_value=tomorrow):
            self.assertEqual(self.press('accounts').status_code, 200)
            self.assertIn('Version 1, approved as provisional. Chidi is preparing', self.card('accounts')['text'])
            with patch('apps.finance.intuit_connection.access_token', return_value='sample-access'), \
                    patch('adapters.quickbooks_close.capture', return_value=moved):
                self.work('accounts')
            card = self.card('accounts')
            self.assertIn('Version 1, approved as provisional. QuickBooks’ figures for January 2026 changed since this version.', card['text'])
            self.assertEqual(card['text'].count('Check the new figures first, under Ledger checks'), 1)
            self.assertNotIn('No draft was made', card['text'])   # said once, as on a draft
            self.assertEqual(ReportEdition.objects.filter(kind='accounts').count(), 1)
            self.assertIn('Check the new figures first', preparation.check(self.lead, self.case.pk, PERIOD, 'accounts')['message'])
            with patch.object(month_finished, 'covers', return_value=True):   # the new figures checked: nothing left to say
                self.assertNotIn('No draft was made', self.card('accounts')['text'])
                # nor is anyone sent to check them again: Chidi and the progress page say what is left to do
                self.assertEqual(preparation.check(self.lead, self.case.pk, PERIOD, 'accounts')['message'],
                                 'The new figures are checked, but no draft has been made from them yet. '
                                 'To try again, use the report’s card on the monthly Finance page.')

    def test_the_other_report_woken_by_the_draft_needs_no_second_read(self):
        """The live incident: the draft saves the shared figures, which wakes the waiting Business-unit preparation."""
        self.read_books()
        ReportPreparation.objects.create(actor=self.lead, case=self.case, period=PERIOD, kind='units', state='waiting', revision=1,
                                         available=timezone.now())
        pin = self.card('accounts')['pin']
        tomorrow = timezone.now() + timedelta(days=1)
        oauth.IntuitConnection.objects.update(refresh_until=tomorrow + timedelta(days=90))
        with patch('django.utils.timezone.now', return_value=tomorrow):
            pin = self.card('accounts')['pin']
            self.assertEqual(self.press('accounts', pin).status_code, 200)
            with patch('apps.finance.intuit_connection.access_token', return_value='sample-access'), \
                    patch('adapters.quickbooks_close.capture', return_value=made_up_books()) as reply, \
                    patch('apps.agents.finance_preparation.route', side_effect=lambda *a, **k: dict(
                        coordinator='O01', process='made-up', order=['A03', 'A05'], source='local', receipts=[])):
                runs = 0
                while preparation.process():
                    runs += 1
        reply.assert_called_once()
        self.assertEqual(runs, 2)   # the press, then the preparation its draft woke
        self.assertGreater(self.job('units').revision, 1)
        self.assertFalse(generation.outdated(ReportEdition.objects.get(kind='accounts')))

    def test_the_lease_ending_after_a_restart_makes_one_draft(self):
        self.pressed()
        preparation.claim()   # the worker stopped after taking it
        self.assertFalse(preparation.process())
        ReportPreparation.objects.filter(pk=self.job().pk).update(available=timezone.now())
        self.assertEqual(self.work('accounts').state, 'draft')
        self.assertEqual(ReportEdition.objects.count(), 1)


class UnitsFromBooks(GapCase):
    def detailed_books(self):
        self.read_books()
        self.supply('sales', fixtures.with_zero_inventory('sales', '2026-01-03,S1,Example,baas,verification,BaaS,1,1500,'))
        self.supply('pay', fixtures.with_zero_inventory('pay', '2026-01-04,P,salary,SaaS,200'))

    def test_income_and_direct_costs_by_unit_with_shared_costs_apart(self):
        self.read_books()
        card = self.card('units')
        self.assertEqual([m['key'] for m in card['missing']], ['sales', 'pay', 'split', 'accounts'])
        row = self.draft('units')
        figures = self.figures(row)
        # BaaS is column E, IT Services J, SaaS O: rows are revenue, direct cost, income less direct costs
        self.assertEqual([self.amount(row, k) for k in ('E4', 'E5', 'E6', 'J4', 'J6')], [1000, 100, 900, 500, 500])
        self.assertEqual(figures['E6']['label'], 'BaaS · Income less direct costs')
        self.assertIsNone(figures['E4']['gap'] or None)
        self.assertIsNone(figures['E7']['amount'])
        self.assertEqual(figures['E7']['gap'], 'Not in yet · waiting for HR’s payroll')
        self.assertFalse([k for k in ('E8', 'E12', 'J12', 'O12', 'T12') if k in figures])   # no profit per unit
        # rent is shared and there is no split: only the lines that would hold a share of it are empty
        self.assertIsNone(figures['E11']['amount'])
        self.assertEqual(self.amount(row, 'unsplit_cost'), 50)
        self.assertEqual(figures['unsplit_cost']['label'], 'Shared costs · Not split yet')
        self.assertEqual({k: self.amount(row, k) for k in ('X4', 'X5', 'X7', 'X11', 'X14')},
                         dict(X4=1500, X5=100, X7=200, X11=80, X14=1120))
        self.assertIsNone(figures['X9']['amount'])
        self.assertTrue(all(c['passed'] for c in row['checks'] if 'ledger' in c['label']), row['checks'])

    def test_a_unit_cost_says_so_when_part_of_it_belongs_to_no_unit(self):
        self.rules['D06.account_bu_maps'] = [r for r in maps_rule() if r['account'] != '501']   # the direct cost has no unit
        self.read_books()
        row = self.draft('units')
        figures = self.figures(row)
        self.assertEqual(self.amount(row, 'E5'), 0)
        self.assertEqual(figures['E5']['note'], report_gaps.MAPPED_NOTE)
        self.assertIn(report_gaps.MAPPED_NOTE, figures['E6']['note'])
        self.assertEqual(self.amount(row, 'X5'), 100)   # the company's own total still holds all of it

        from apps.agents import chat_reports, report_answers
        self.assertIn('assignment', [i['key'] for i in row['not_in']])
        self.assertTrue(row['hold'])
        explanation = report_answers.reply(row, 'Explain the cost', 'E5')
        self.assertIn(report_gaps.MAPPED_NOTE, explanation)
        self.assertIn('Business unit assignments', explanation)
        self.assertIn('Business unit assignments', chat_reports._findings(dict(row, figures=[], checks=[])))
        book = self.workbook(row)
        n = 5 + len(row['checks']) + row['figures'].index(figures['E5'])
        self.assertEqual(book.value('Finance review', f'F{n}'), report_gaps.MAPPED_NOTE)

    def test_unassigned_cost_alone_holds_approval_even_when_the_totals_agree(self):
        self.rules['D06.account_bu_maps'] = [r for r in maps_rule() if r['account'] != '501']
        self.rules['D07.allocation_pool_rules'] = shared_split()
        self.detailed_books()
        row = self.draft('units')
        self.assertEqual([i['key'] for i in row['not_in']], ['assignment'])
        self.assertEqual(self.amount(row, 'X14'), 1120)
        self.assertTrue(row['hold'])
        self.assertNotIn('approved', self.act(row, 'submitted').json()['allowed'])

    def test_company_cost_is_only_in_company_results_even_with_full_detail(self):
        self.rules['D07.allocation_pool_rules'] = shared_split()
        rent = next(m for m in self.rules['D06.account_bu_maps'] if m['account']=='502')
        rent.update(treatment='company', pool=None)
        self.detailed_books()
        row = self.draft('units')
        self.assertEqual([self.amount(row, k) for k in ('E11','J11','O11','T11','X11','X14')], [0,0,30,0,80,1120])
        self.assertNotIn('unsplit_cost', self.figures(row))

    def test_distinct_pools_entity_and_excluded_accounts(self):
        rent = next(m for m in self.rules['D06.account_bu_maps'] if m['account']=='502')
        rent['pool'] = 'rent'
        self.rules['D06.account_bu_maps'].append(dict(rent, entity='foreign', treatment='company'))
        split, = shared_split()
        other = dict(split, pool='rent', weights=[dict(bu=books_rules.unit_key('SaaS'), weight='1')])
        self.rules['D07.allocation_pool_rules'] = [split, other, dict(other, entity='foreign', weights=split['weights'])]
        self.read_books()
        row = self.draft('units')
        self.assertEqual([self.amount(row, k) for k in ('E11','J11','O11','T11')], [0,0,80,0])
        other['excluded_accounts'] = ['502']
        from apps.finance.generation import Run
        self.assertIn('costs', Run(self.case, PERIOD, 'units', self.lead).withheld_ledger)
        revised = self.draft('units')
        self.assertEqual(self.amount(revised, 'unsplit_cost'), 50)
        self.assertIn('assignment', [i['key'] for i in revised['not_in']])

    def manual_rent(self):
        self.rules['D06.account_bu_maps'] = [r for r in maps_rule() if r['account'] != '502']
        self.detailed_books()
        pending = self.client.get(self.url('units', PERIOD)).json()
        rows = pending['books']['rows']
        selection = [dict(ref=r['ref'], code=r['code'], unit='@shared-costs' if r['number']=='502' else r['unit'])
                     for r in rows if r['source']=='costs']
        path = self.url('units', PERIOD).replace('/generate/', '/ledger/')
        return self.post(path, source='costs', pin=pending['books']['pin'], prior='0', selection=selection,
                         confirmed=True, note='Checked the statement')

    def test_excluded_account_cannot_be_manually_assigned_to_the_pool(self):
        rule, = shared_split()
        rule['excluded_accounts'] = ['502']
        self.rules['D07.allocation_pool_rules'] = [rule]
        response = self.manual_rent()
        self.assertEqual(response.status_code, 422, response.content[:300])
        self.assertIn(b'This pool excludes the account', response.content)
        self.assertFalse(ReportInput.objects.filter(source='costs').exists())

    def test_new_account_exclusion_withholds_manual_pool_on_refresh(self):
        rule, = shared_split()
        self.rules['D07.allocation_pool_rules'] = [rule]
        self.assertEqual(self.manual_rent().status_code, 201)
        first = self.draft('units')
        self.assertEqual(self.amount(first, 'E11'), 20)
        self.assertFalse(first['hold'])
        rule['excluded_accounts'] = ['502']
        self.assertTrue(reports.read(self.lead, reports.source(self.lead, self.case.pk, first['id']))['stale'])
        row = self.draft('units')
        self.assertEqual(self.amount(row, 'unsplit_cost'), 50)
        self.assertEqual(self.amount(row, 'E11'), 0)
        self.assertIn('assignment', [i['key'] for i in row['not_in']])
        self.assertTrue(row['hold'])
        self.assertNotIn('approved', self.act(row, 'submitted').json()['allowed'])

    def test_revenue_pool_cannot_split_rent_even_with_uploaded_weights(self):
        rule, = shared_split()
        self.rules['D07.allocation_pool_rules'] = [rule]
        self.assertEqual(self.manual_rent().status_code, 201)
        self.supply('split', '2026-01-01,W,@shared-costs,BaaS,1')
        first = self.draft('units')
        self.assertEqual(self.amount(first, 'E11'), 50)
        rule['metric'] = 'revenue'
        self.assertTrue(reports.read(self.lead, reports.source(self.lead, self.case.pk, first['id']))['stale'])
        row = self.draft('units')
        self.assertEqual(self.amount(row, 'unsplit_cost'), 50)
        self.assertTrue(row['hold'])
        self.assertNotIn('approved', self.act(row, 'submitted').json()['allowed'])

    def test_uploaded_costs_cannot_bypass_the_pool_policy(self):
        rule, = shared_split()
        self.rules['D07.allocation_pool_rules'] = [rule]
        self.detailed_books()
        self.supply('costs', fixtures.with_zero_inventory('costs', '2026-01-01,Rent,502,rent,@shared-costs,50'))
        self.supply('split', '2026-01-01,W,@shared-costs,BaaS,1')
        for metric, exclusions in [('opex', ['502']), ('revenue', [])]:
            with self.subTest(metric=metric):
                rule.update(metric=metric, excluded_accounts=exclusions)
                row = self.draft('units')
                self.assertEqual(self.amount(row, 'unsplit_cost'), 50)
                self.assertEqual(self.amount(row, 'E11'), 0)
                self.assertIn('assignment', [i['key'] for i in row['not_in']])
                self.assertTrue(row['hold'])

    def test_shared_does_not_borrow_shared_costs_weights(self):
        self.rules['D07.allocation_pool_rules'] = shared_split()
        next(r for r in self.rules['D06.account_bu_maps'] if r['account'] == '502')['pool'] = 'shared'
        self.detailed_books()
        row = self.draft('units')
        self.assertEqual(self.amount(row, 'unsplit_cost'), 50)
        self.assertTrue(row['hold'])
        self.assertNotIn('approved', self.act(row, 'submitted').json()['allowed'])

    def test_uploaded_weights_cannot_allocate_to_an_excluded_unit(self):
        rule, = shared_split()
        excluded = books_rules.unit_key('BaaS')
        rule.update(excluded_bu_keys=[excluded], weights=[w for w in rule['weights'] if w['bu'] != excluded])
        self.rules['D07.allocation_pool_rules'] = [rule]
        self.detailed_books()
        self.supply('split', '2026-01-01,W,@shared-costs,BaaS,1')
        row = self.draft('units')
        self.assertEqual(self.amount(row, 'unsplit_cost'), 50)
        self.assertTrue(row['hold'])
        self.assertNotIn('approved', self.act(row, 'submitted').json()['allowed'])

    def test_new_exclusion_invalidates_a_submitted_split_even_without_fixed_weights(self):
        rule, = shared_split()
        rule.update(method='salary_weighted', weights=[])
        self.rules['D07.allocation_pool_rules'] = [rule]
        self.detailed_books()
        self.supply('split', '2026-01-01,W,@shared-costs,BaaS,1')
        row = self.draft('units')
        self.assertIn('approved', self.act(row, 'submitted').json()['allowed'])
        rule['excluded_bu_keys'] = [books_rules.unit_key('BaaS')]
        view = reports.read(self.lead, reports.source(self.lead, self.case.pk, row['id']))
        self.assertTrue(view['stale'])
        self.assertNotIn('approved', view['allowed'])

    def test_the_split_set_in_setup_is_used_and_a_supplied_file_wins(self):
        self.rules['D07.allocation_pool_rules'] = shared_split()
        self.read_books()
        row = self.draft('units')
        self.assertEqual([self.amount(row, k) for k in ('E11', 'J11', 'O11', 'T11')], [20, 10, 40, 10])   # SaaS holds its depreciation too
        self.assertNotIn('split', [m['key'] for m in row['not_in']])
        self.client.force_login(self.lead)
        self.supply('split', '2026-01-01,W,@shared-costs,BaaS,1')
        row = self.draft('units')
        self.assertEqual([self.amount(row, k) for k in ('E11', 'J11')], [50, 0])


class TheMonthIsNotTheYearSoFar(GapCase):
    """Income 5,000 for the year with 1,000 in February, and costs the same; a smaller income makes the profit not zero."""
    period = '2026-02'

    def setUp(self):
        super().setUp()
        self.rules['D06.account_bu_maps'] = maps_rule(self.period)

    def year_books(self):
        figures = {'301': ('500.00', []), '401': ('-5000.00', ['-4000.00', '-1000.00']), '402': ('-500.00', ['-300.00', '-200.00']),
                   '501': ('5000.00', ['4000.00', '1000.00']), '502': ('0.00', ['0.00', '0.00']), '503': ('0.00', ['0.00', '0.00']),
                   '504': ('0.00', ['0.00', '0.00'])}
        accounts = [account(n, CHART[n][0], closing, '0.00' if n == '301' else None, months=months) for n, (closing, months) in figures.items()]
        return dict(made_up_books(), period=self.period, through='2026-02-28', accounts=accounts)

    def assert_passing(self, row):
        self.assertTrue(all(c['passed'] for c in row['checks'] if c['difference'] is not None), row['checks'])

    def test_costs_and_income_keep_each_months_own_mapping(self):
        january = maps_rule()
        for rule in january:
            if rule['account'] in ('501', '401'):
                rule['bu'] = books_rules.unit_key('SaaS')
        self.rules['D06.account_bu_maps'].extend(january)
        self.read_books(self.year_books())
        self.draft('units')
        for source, amount in [('costs','4000.00'), ('posted','4000.00')]:
            rows = ReportInput.objects.get(source=source).records
            units = [r['unit'] for r in rows if r['amount'] == amount]
            self.assertEqual(units, ['SaaS'])
            self.assertIn('BaaS', [r['unit'] for r in rows if r['amount'] == '1000.00'])

    def test_management_accounts_show_the_month_and_the_year_to_date_apart(self):
        self.read_books(self.year_books())
        row = self.draft('accounts')
        figures = self.figures(row)
        for key, month, year, previous in [('revenue', 1200, 5500, 4300), ('direct_cost', -1000, -5000, -4000), ('profit', 200, 500, 300)]:
            self.assertEqual((self.amount(row, key), self.amount(row, 'ytd_' + key), self.amount(row, 'previous_' + key)),
                             (month, year, previous), key)
        self.assertEqual((figures['revenue']['section'], figures['ytd_revenue']['section']), ('Month', 'Year to date'))
        # the balance sheet holds the year's profit, not February's, and balances
        self.assertEqual(self.amount(row, 'cash48'), 500)
        self.assert_passing(row)

    def test_comparison_qualifies_unchanged_revenue_for_both_months(self):
        from apps.agents import chat_reports
        self.rules['D06.account_bu_maps'].extend(maps_rule())
        self.period = PERIOD
        self.read_books()
        self.draft('accounts')
        self.period = '2026-02'
        data = self.year_books()
        for a in data['accounts']:
            if a['number'] == '402':
                a['monthly'] = ['0.00', '-500.00']
        self.read_books(data)
        later = self.draft('accounts')
        view = reports.read(self.lead, reports.source(self.lead, self.case.pk, later['id']))
        request = dict(kind='accounts', period=self.period, case_id=str(self.case.pk), action='compare')
        reply = chat_reports._compare(SimpleNamespace(actor=self.lead), self.case, request, 'test', view)
        self.assertIn('unchanged', reply.answer)
        self.assertEqual(reply.answer.count('Sales by customer and product'), 2)
        self.assertGreaterEqual(reply.answer.count(report_gaps.TOTAL_NOTE), 2)

    def test_the_business_unit_report_shows_the_month_and_the_year_to_date_apart(self):
        self.read_books(self.year_books())
        row = self.draft('units')
        figures = self.figures(row)
        for key, month, year in [('4', 1200, 5500), ('5', 1000, 5000), ('6', 200, 500), ('14', 200, 500)]:
            self.assertEqual((self.amount(row, 'X' + key), self.amount(row, 'units_ytd_' + key)), (month, year), key)
        self.assertEqual(figures['units_ytd_4']['section'], 'Year to date')
        self.assert_passing(row)

    def test_invalid_pool_policy_fails_closed_for_all_pools(self):
        from apps.policy.services import Resolution
        invalid = Resolution('INVALID', books_rules.POOLS_RULE, reason='Legacy unassigned pool name')
        with patch.object(report_gaps, '_rule', side_effect=lambda c, comp: None if comp == books_rules.POOLS_RULE else []):
            _, pools = report_gaps.monthly_rules(self.case, ['2026-01'])
            _, _, split_pools = report_gaps.split_policy(self.case, ['2026-01'])
            mark_invalid_pool = report_gaps.split_mark(self.case, '2026-01')
        with patch.object(report_gaps, '_rule', side_effect=lambda c, comp: None if comp == 'D06.account_bu_maps' else []):
            _, _, split_pools_maps = report_gaps.split_policy(self.case, ['2026-01'])
            mark_invalid_maps = report_gaps.split_mark(self.case, '2026-01')
        with patch.object(report_gaps, '_rule', return_value=[]):
            mark_absent = report_gaps.split_mark(self.case, '2026-01')
        for resolved_pools in (pools, split_pools, split_pools_maps):
            self.assertFalse(report_gaps.pool_allows(resolved_pools['2026-01'], '@shared', '502', 'opex'))
            self.assertEqual(report_gaps.checked_unit('@shared', '502', 'rent', resolved_pools['2026-01']), report_gaps.UNASSIGNED)
        self.assertIsNone(mark_absent)
        self.assertIsNotNone(mark_invalid_pool)
        self.assertIsNotNone(mark_invalid_maps)
        self.assertNotEqual(mark_invalid_pool, mark_absent)
        self.assertNotEqual(mark_invalid_maps, mark_absent)
        with patch('apps.finance.month_books._rule', return_value=None), patch('apps.policy.services.resolve', return_value=invalid):
            real_rule = report_gaps._rule.__wrapped__ if hasattr(report_gaps._rule, '__wrapped__') else None
            if real_rule is not None:
                self.assertIsNone(real_rule(self.case, books_rules.POOLS_RULE))

    def test_manual_reconfirmation_preserves_prior_month_pool_on_february_only_exclusion(self):
        import csv
        import io
        from apps.finance import ledger_schedules
        acc = account('502', 'Expense', '100.00', months=['50.00', '50.00'])
        read = SimpleNamespace(
            period='2026-02',
            payload=dict(complete=True, through='2026-02-28', accounts=[acc]),
        )
        ref = ledger_schedules.identity(acc)
        sig = ledger_schedules.classification(acc)
        pools = {
            '2026-01': {'shared': {'metric': 'opex', 'excluded_accounts': []}},
            '2026-02': {'shared': {'metric': 'opex', 'excluded_accounts': ['502']}},
        }
        past = {ref: {'ref': ref, 'code': 'rent', 'unit': '@shared', 'signature': sig}}
        raw, chosen = ledger_schedules.materialise(
            read, 'costs', [{'ref': ref, 'code': 'rent', 'unit': ledger_schedules.UNASSIGNED}],
            by_month={'2026-01': {}, '2026-02': {}}, pools=pools, manual=True, past=past,
        )
        rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8'))))
        self.assertEqual([(r['date'], r['unit']) for r in rows], [('2026-01-01', '@shared'), ('2026-02-01', '@unassigned')])
        self.assertEqual(chosen[0]['unit'], '@shared')
        # Changing report line or account signature must NOT silently restore the previous pool.
        raw_changed, chosen_changed = ledger_schedules.materialise(
            read, 'costs', [{'ref': ref, 'code': 'travel', 'unit': ledger_schedules.UNASSIGNED}],
            by_month={'2026-01': {}, '2026-02': {}}, pools=pools, manual=True, past=past,
        )
        rows_changed = list(csv.DictReader(io.StringIO(raw_changed.decode('utf-8'))))
        self.assertEqual([(r['date'], r['unit']) for r in rows_changed], [('2026-01-01', '@unassigned'), ('2026-02-01', '@unassigned')])
        self.assertEqual(chosen_changed[0]['unit'], '@unassigned')


class MonthEndReminder(GapCase):
    """The Finance Lead's month-end reminder follows the reports as the monthly page approves them."""

    def test_reports_approved_as_saved_versions_close_the_month_workspace_by_workspace(self):
        # The forecast is finished by its work, which this case does not run.
        needed = self.enterContext(patch.object(briefings, 'CLOSE_REPORTS', ('accounts', 'units')))

        def reminded():
            now = datetime(2026, 2, 20, 9, tzinfo=dt_tz.utc)
            return 'month_end_nudge' in [row['target_kind'] for row in briefings.scheduled_alerts(
                self.lead, now=now, include_synthetic=True)]

        self.finances()
        with patch.object(report_gaps, 'lines_in', return_value=['register', 'schedules']):
            self.client.force_login(self.member)
            self.review(self.generate('accounts'))
            self.assertTrue(reminded())
            self.review(self.generate('units'))
        self.assertFalse(reminded())
        with patch.object(briefings, 'CLOSE_REPORTS', ('accounts', 'units', 'forecast')):
            self.assertTrue(reminded())   # no forecast work for the month yet
        # A second workspace with only one of them saved keeps the month open; its report never counts towards the first.
        other = Case.objects.create(tenant=self.case.tenant, title='Second workspace', kind='project', synthetic=False)
        done = ReportEdition.objects.filter(case=self.case, kind='units').latest('version')
        ReportEdition.objects.create(case=other, actor=self.lead, period=done.period, kind='units', version=1, name=done.name,
                                     key=done.key, sha256=done.sha256, size=done.size, result=done.result)
        both = Case.objects.filter(pk__in=[self.case.pk, other.pk])
        with patch.object(briefings.revenue, 'finance_cases', return_value=both):
            self.assertTrue(reminded())
            # A sample workspace never keeps the month of a real one open.
            with patch.object(briefings, 'CLOSE_REPORTS', ('units',)), \
                    patch.object(briefings.reports, 'status', lambda row: 'approved' if row.case_id == other.pk else 'draft'):
                self.assertTrue(briefings._month_closed(self.lead, done.period))
                self.assertFalse(briefings._month_closed(self.lead, done.period, include_synthetic=True))


class AllocationResolutionTests(SimpleTestCase):
    def test_only_absent_rules_may_use_the_missing_pool_fallback(self):
        from apps.policy.services import NO_ACTIVATED_VERSION, Resolution
        key = 'D07.allocation_pool_rules'
        for status, reason, expected in [('MISSING', NO_ACTIVATED_VERSION, []), ('MISSING', 'Version is not yet effective', None),
                                         ('EXPIRED', '', None), ('REVOKED', '', None), ('INVALID', '', None)]:
            with self.subTest(status=status, reason=reason), patch('apps.policy.services.resolve', return_value=Resolution(status, key, reason=reason)):
                self.assertEqual(report_gaps._rule(None, key), expected)
