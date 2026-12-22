"""Setup › Finance rules: the rules Chidi's records of the QuickBooks month read need (18 Dec 2026).

Real services, PostgreSQL, the real policy lifecycle and the real hub. QuickBooks is never called: the month's read is stored as the report
preparation stores it (tests/test_finance_month_books.py).
"""
import json
import re

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from adapters.ledger import SuppliedQuickBooksReadAdapter
from apps.core.models import Audit, Case, Evidence
from apps.core.services import add_evidence
from apps.finance import analysis, books_rules, intuit_connection as oauth, ledger as ledger_line, ledger_check_facts, month_books, month_hub, report_ledger
from apps.finance.business_unit_models import BusinessUnitSetting
from apps.finance.models import FinanceRun
from apps.finance.report_models import ReportLedgerReading
from apps.policy.ledger_drafts import draft_ledger_policy
from apps.policy.models import Configuration, RegisteredReference
from apps.policy.services import reference_values, resolve, transition
from apps.workflows import factory, factory_ledger
from apps.workflows.models import FactoryWork

from . import test_intuit_connection as grants
from . import test_finance_month_books as month_tests
from .finance_analysis_helpers import policy as finance_policy
from .helpers import rev
from .test_finance_month_books import LATER, PERIOD, account, books, item


def chart():
    """A month's read with accounts whose type or name gives a clear basis, and some that do not."""
    data = books()
    data['accounts'] += [account('6', 'saas', 'Income', '-50.00'), account('7', 'salaries', 'Expense', '80.00'),
                         account('8', 'cogs-staff', 'Cost of Goods Sold', '10.00'), account('9', 'odd', 'Suspense', '0.00')]
    named = {'6': 'SaaS subscriptions', '7': 'Salaries and wages', '8': 'Contract staff on delivery', '9': 'Clearing'}
    for row in data['accounts']:
        row['name'] = named.get(row['id'], row['name'])
    return data


def balance_chart():
    """A read shaped like PSL's whole-company chart: the balance sheet (bank, receivables, fixed assets, payables, card, equity) and the
    income and cost accounts the production books name (BaaS, POS, IT services, app build, implementation, other income, tax)."""
    data = chart()
    data['accounts'] += [account('10', 'receivables', 'Accounts Receivable', '150.00'), account('11', 'payables', 'Accounts Payable', '-120.00'),
                         account('12', 'card', 'Credit Card', '-20.00'), account('13', 'capital', 'Equity', '-30.00'),
                         account('14', 'pos', 'Income', '-70.00'), account('15', 'it', 'Income', '-60.00'), account('16', 'app-build', 'Income', '-40.00'),
                         account('17', 'implementation-cost', 'Cost of Goods Sold', '15.00'), account('18', 'investment', 'Other Income', '-5.00'),
                         account('19', 'tax', 'Other Expense', '25.00')]
    named = {'1': 'BAAS REVENUE SHARE', '2': 'BAAS EXPENSE', '14': 'POS DEVICE FINANCING', '15': 'IT SERVICES', '16': 'APP BUILD DEVELOPMENT',
             '17': 'Cost of Implementation services', '18': 'Investment income', '19': 'Income tax'}
    for row in data['accounts']:
        row['name'] = named.get(row['id'], row['name'])
        if row['id'] == '5':
            row['closing'] = '40.00'   # the bank's closing balance, so the balance sheet has known amounts
    return data


BALANCE_SHEET = {'bank': 'asset', 'asset': 'asset', 'receivables': 'asset', 'payables': 'liability', 'card': 'liability', 'capital': 'equity'}
# Chidi's suggestion for each income and cost account of balance_chart: (line, treatment, unit, pool); None where Finance chooses.
SUGGESTED = {'sales': ('revenue', 'direct', 'BaaS', None), 'pos': ('revenue', 'direct', 'BaaS', None), 'it': ('revenue', 'direct', 'IT Services', None),
             'saas': ('revenue', 'direct', 'SaaS', None), 'direct_cost': ('direct_cost', 'direct', 'BaaS', None),
             'travel': ('opex', 'pool', None, 'shared-costs'), 'salaries': ('staff_cost', 'pool', None, 'staff-costs'),
             'investment': ('other', 'company', None, None), 'tax': ('other', 'company', None, None)}
FINANCE_CHOOSES = {'app-build': 'revenue', 'implementation-cost': 'direct_cost'}


def later_books():
    """The next month's read of the same company."""
    data = books()
    data.update(period=LATER, start='2026-11-01', through='2026-11-30')
    return data


def wide_chart(count=141):
    """A read with PSL's whole chart of accounts: every account an expense, so Chidi places each one."""
    data = books(sales=False)
    data['accounts'] = [account(f'a{n}', f'acct-{n}', 'Expense', '1.00') for n in range(count)]
    return data


def shown_text(value):
    """Every piece of text the hub draws (titles, sentences, labels, people), not its keys, urls or dates."""
    if isinstance(value, dict):
        return [t for key, v in value.items() if key not in ('key', 'url', 'kind', 'ref', 'tone', 'state', 'status', 'accept', 'at', 'setting')
                for t in shown_text(v)]
    if isinstance(value, list):
        return [t for v in value for t in shown_text(v)]
    return [value] if isinstance(value, str) else []


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class FinanceRulesSetupTests(TestCase):
    """The Finance rules page and its effect on the hub, on the same organisation, connection and read as the books' own tests."""

    base = month_tests.MonthBooksTests
    setUp, read, url, hub, post = base.setUp, base.read, base.url, base.hub, base.post
    month_line, ledger_rules, review_rules, detail, command, confirmer = (base.month_line, base.ledger_rules, base.review_rules, base.detail,
                                                                        base.command, base.confirmer)

    @property
    def api(self):
        return f'/api/v1/setup/{self.case.pk}/finance-rules'

    def page(self, user=None):
        self.client.force_login(user or self.lead)
        response = self.client.get(self.api)
        self.assertEqual(response.status_code, 200, response.content[:400])
        return response.json()

    def save(self, who=None, **body):
        self.client.force_login(who or self.lead)
        return self.client.post(self.api, body, content_type='application/json')

    def set_ledger(self, who=None, **extra):
        body = dict(rule='ledger', version=None, treatment=None,
                    treatment_text='Finance checks each QuickBooks posting against the signed invoice before it is reported.', max_age_seconds=86400)
        return self.save(who, **{**body, **extra})

    def draft(self, period=PERIOD):
        self.client.force_login(self.lead)
        response = self.client.get(f'{self.api}/maps-draft?period={period}')
        self.assertEqual(response.status_code, 200, response.content[:400])
        return {row['account']: row for row in response.json()['rows']}

    def map_rows(self, rows, unit='SaaS', chosen=None):
        """The rows as Finance saves them after “Accept Chidi's suggestions”: Chidi's line, company-wide for a balance-sheet line, each
        suggestion accepted, and the unit Finance picks (`chosen`, else `unit`) for an income or cost row Chidi suggested nothing for."""
        out = []
        for row in rows.values():
            pick = {'treatment': row['treatment'], 'unit': row['unit'], 'pool': row['pool']}
            if row['line'] is not None and row['treatment'] is None:
                pick = row['suggestion'] or {'treatment': 'direct', 'unit': (chosen or {}).get(row['account'], unit), 'pool': None}
            out.append({'account': row['account'], 'line': row['line'], **pick})
        return out

    def read_later(self):
        data = later_books()
        return ReportLedgerReading.objects.create(case=self.case, actor=self.lead, period=LATER, lane='company', grant=self.tag, payload=data,
                                                  fingerprint=report_ledger.fingerprint(self.case, LATER, 'company', self.tag, data))

    def ledger_refs(self, refs):
        """A ledger rules version made outside Setup, naming these references."""
        f = self.f
        value = {'entity': 'quickbooks-123', 'realm': '123', 'provider': 'quickbooks', 'mode': 'supplied_read_only', 'max_age_seconds': 3600,
                 'evidence_kind': 'quickbooks_verification', 'treatment_evidence_ids': [f['e']['policy_decision'].pk], 'incumbent_user_references': refs}
        p = draft_ledger_policy(f['actor'], self.case.pk, books_rules.LEDGER, value, f['e']['policy_decision'].pk, timezone.now() - timedelta(seconds=1))
        transition(f['actor'], p.pk, 'validated')
        transition(f['actor'], p.pk, 'active')

    def set_maps(self, period=PERIOD):
        self.read(chart())
        version = self.page()['maps']['version']
        rows = self.draft(period)
        rows.pop('travel')   # Finance leaves one account unmapped
        saved = self.save(rule='maps', version=version, period=period, rows=self.map_rows(rows))
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        return saved.json()

    def test_business_units_open_with_the_costs_the_account_maps_place(self):
        """20 Dec 2026 (design engineer): once Chidi's QuickBooks read is the month's accepted trial balance and the account maps are saved
        for the month, Business units opens with each cost account where the maps put it: its unit, the shared pool, or no unit when the
        maps leave it out. Revenue and balance-sheet accounts are not costs. Sending records the placements and the proposals.
        21 Dec 2026: each cost is its figure for the month from the read's month-by-month profit and loss, not the year to date."""
        data = chart()
        october = {'2': '120.00', '4': '300.00', '7': '50.00', '8': '10.00'}   # the year to date is 200.00, 300.00, 80.00 and 10.00
        for row in data['accounts']:
            if row['id'] == '6':
                row['closing'] = '-90.00'   # debits and credits 1,090.00 each, so the trial balance can be accepted
            if row['id'] in october:
                row['monthly'] = [None] * 9 + [october[row['id']]]
        self.review_rules(self.lead)
        work = self.month_line(data)
        rows = self.draft(PERIOD)
        rows.pop('travel')   # Finance leaves one cost account unmapped
        saved = self.save(rule='maps', version=self.page()['maps']['version'], period=PERIOD, rows=self.map_rows(rows))
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        self.assertEqual(self.command(work, {'action': 'confirm_month'}, self.lead).status_code, 201)
        factory.run_until_wait(work.pk)
        check = factory_ledger.lineage(work).checks.get()
        proof = Evidence.objects.filter(case=self.case, kind='policy_decision').first()
        approved = self.command(work, {'action': 'review', 'check_id': check.pk, 'evidence_id': proof.pk, 'verdict': 'approve', 'reason': ''}, self.lead)
        self.assertEqual(approved.status_code, 201, approved.content[:400])
        factory.run_until_wait(work.pk)
        url = f'/api/v1/work/{work.pk}/ledger-stations'
        later = self.client.get(url).json()
        self.assertIsNone(later['units'])   # nothing to place until the trial balance is accepted
        versions = {'expected_revision': later['expected_revision'], 'case_revision': later['case_revision']}
        self.assertEqual(self.client.post(url, {'action': 'accept', **versions}, content_type='application/json').status_code, 201)
        later = self.client.get(url).json()
        units = later['units']
        self.assertEqual((units['source'], units['file']['by'], units['file']['format'], units['company_level'], units['transactions'], units['counts']),
                         ('account_maps', 'Chidi', 'account_maps', 0, 4, {'direct': 1, 'shared': 1, 'none': 2, 'two': 0}))
        self.assertEqual((units['placed'], units['shared'], units['gap'], units['ledger']), ({'SaaS': '120.00'}, '50.00', '310.00', '480.00'))
        self.assertEqual({(n['supplier'], n['amount'], n['why']) for n in units['no_unit']},
                         {('Account travel', '300.00', 'Not in the account maps yet'), ('Contract staff on delivery', '10.00', 'Not in the account maps yet')})
        self.assertIsNone(units['sent'])
        # 21 Dec 2026: the accounts the maps placed are listed read only, by unit and then the shared pool.
        self.assertEqual([(r['unit'], r['amount']) for r in units['placed_rows']], [('SaaS', '120.00'), ('Shared', '50.00')])
        # Finance places the unmapped staff cost and sends: the placements are recorded as the month's transactions, then the proposals.
        row = next(n['row'] for n in units['no_unit'] if n['supplier'] == 'Contract staff on delivery')
        versions = {'expected_revision': later['expected_revision'], 'case_revision': later['case_revision']}
        sent = self.client.post(url, {'action': 'send_units', 'choices': {}, 'row_units': {str(row): 'SaaS'}, **versions}, content_type='application/json')
        self.assertEqual(sent.status_code, 201, sent.content[:400])
        units = self.client.get(url).json()['units']
        self.assertEqual((units['source'], units['sent']['row_units'], units['placed'], units['gap']), ('account_maps', {str(row): 'SaaS'}, {'SaaS': '130.00'}, '300.00'))
        self.assertEqual(units['review_held'], 'PSL to confirm whether totals can be approved with transactions still without a unit. Not set.')
        self.assertEqual([(r['unit'], r['amount']) for r in units['placed_rows']], [('SaaS', '120.00'), ('SaaS', '10.00'), ('Shared', '50.00')])
        tracking = self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']
        self.assertEqual(tracking['current_station'], 'unitreview', tracking['next_step'])
        # 21 Dec 2026: the month hub's "What just changed" says the proposals were sent.
        self.assertIn('sent the unit proposals', [c['what'] for c in self.hub()['changes']])

    # --- ledger sources ----------------------------------------------------------------------------------------------------------------

    def test_setting_the_ledger_rules_makes_the_ledger_preparable(self):
        self.read()
        held = item(self.hub(), 'ledger')
        self.assertEqual(held['needs']['items'][0]['title'], 'The ledger check rules')
        self.assertEqual(held['needs']['items'][0]['url'], '/setup/rules/finance#ledger-sources')
        self.assertEqual((held['action']['kind'], held['action']['url']), ('where', '/setup/rules/finance#ledger-sources'))
        self.assertIsNone(held['needs']['upload'])   # no structured file for Finance
        page = self.page()
        ledger = page['ledger']
        # the company is filled in from the live connection and never shown; the treatment is never prefilled; all postings are checked
        # from the start; how long a check stays current is not set, with our suggestion of 31 days for the form
        self.assertEqual(page['connection'], {'provider': 'QuickBooks'})
        self.assertEqual((ledger['status'], ledger['posted_by'], ledger['treatment'], ledger['max_age_seconds']),
                         ('not_set', 'All postings in PSL’s QuickBooks', None, None))
        self.assertEqual(ledger['suggested_max_age_seconds'], 31 * 86400)
        self.assertIn({'seconds': 31 * 86400, 'label': '31 days'}, ledger['ages'])
        self.assertTrue(page['can_set'])
        saved = self.set_ledger()   # no QuickBooks user: only Finance posts, so all postings are checked
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        rule = resolve(books_rules.LEDGER, self.case)
        self.assertEqual(rule.status, 'ACTIVE')
        value = reference_values(rule.configuration)[0]
        self.assertEqual((value['provider'], value['realm'], value['entity'], value['incumbent_user_references']),
                         ('quickbooks', '123', 'quickbooks-123', [month_books.ALL_POSTINGS]))
        treatment = Evidence.objects.get(pk=value['treatment_evidence_ids'][0])
        self.assertEqual((treatment.kind, treatment.created_by_id), (books_rules.TREATMENT, self.lead.pk))
        decision = Evidence.objects.get(pk=int(rule.configuration.envelope['human_decision_ref'].split(':')[1]))
        self.assertIn(self.lead.get_full_name() or self.lead.username, decision.body)
        ledger = saved.json()['ledger']
        self.assertEqual((ledger['status'], ledger['version'], ledger['set_by'], ledger['posted_by']),
                         ('set', rule.configuration.revision, self.lead.get_full_name() or self.lead.username, 'All postings in PSL’s QuickBooks'))
        self.assertEqual(ledger['treatment']['id'], treatment.pk)
        # the hub's ledger item turns from held to preparable; starting it makes the ledger reading, which the ledger line accepts
        ready = item(self.hub(), 'ledger')
        self.assertEqual((ready['action']['kind'], ready['needs']), ('start', None))
        started = self.post('ledger/start')
        self.assertEqual(started.status_code, 200, started.content[:400])
        source, = Evidence.objects.filter(case=self.case, kind='ledger_source', source__startswith=month_books.ORIGIN)
        body = SuppliedQuickBooksReadAdapter().source(source, ledger_line.SOURCE)
        self.assertEqual((body['incumbent_user_reference'], body['treatment_evidence_id']), (month_books.ALL_POSTINGS, treatment.pk))
        work = FactoryWork.objects.get(pk=started.json()['work_id'])
        factory.run_until_wait(work.pk)
        lineage = factory_ledger.lineage(work)
        self.assertIsNotNone(lineage, FactoryWork.objects.get(pk=work.pk).finding)
        ledger_line.context(lineage)   # the configured user and treatment scope the ledger line checks
        self.assertEqual(ledger_check_facts._words('incumbent_user_reference', body['incumbent_user_reference']), 'All postings in PSL’s QuickBooks')
        # an edit made on an older copy is refused, and a second save of the same choice picks the existing record
        self.assertEqual(self.set_ledger().status_code, 409)
        again = self.set_ledger(version=ledger['version'], treatment=treatment.pk, treatment_text=None, max_age_seconds=3600)
        self.assertEqual(again.status_code, 201, again.content[:400])
        self.assertEqual(again.json()['ledger']['version'], ledger['version'] + 1)

    def test_the_suggested_31_days_is_saved_only_when_finance_saves(self):
        self.read()
        self.assertEqual(resolve(books_rules.LEDGER, self.case).status, 'MISSING')   # the suggestion is never a rule by itself
        saved = self.set_ledger(max_age_seconds=self.page()['ledger']['suggested_max_age_seconds'])
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        self.assertEqual(reference_values(resolve(books_rules.LEDGER, self.case).configuration)[0]['max_age_seconds'], 2678400)
        self.assertEqual(saved.json()['ledger']['max_age_seconds'], 2678400)

    def test_the_ledger_rules_refuse_a_guess_shaped_value(self):
        for extra in (dict(treatment_text=None), dict(treatment=999999, treatment_text=None)):
            refused = self.set_ledger(**extra)
            self.assertEqual(refused.status_code, 422, extra)
            self.assertIn('Finance treatment', refused.json()['message'])
        self.assertEqual(self.set_ledger(max_age_seconds=5).status_code, 422)
        self.assertEqual(self.set_ledger(user='psl-finance-qbo').status_code, 422)   # there is no user to name
        self.assertEqual(resolve(books_rules.LEDGER, self.case).status, 'MISSING')

    def test_a_rules_version_with_several_references_uses_the_all_postings_one(self):
        cfg = {'realm': '123'}
        self.ledger_refs(['psl-finance-qbo', month_books.ALL_POSTINGS])
        self.assertEqual(month_books.posted_by(month_books.ledger_settings(self.case, cfg)), month_books.ALL_POSTINGS)
        self.ledger_refs(['psl-finance-qbo'])   # one user named earlier: as before
        self.assertEqual(month_books.posted_by(month_books.ledger_settings(self.case, cfg)), 'psl-finance-qbo')
        self.ledger_refs(['psl-a', 'psl-b'])   # several and none of them all postings: PSL says which
        with self.assertRaises(month_books.Held) as held:
            month_books.ledger_settings(self.case, cfg)
        self.assertEqual(held.exception.items[0][0], 'Whose postings are checked')
        self.assertEqual(self.page()['ledger']['status'], 'confirm')

    def test_the_treatment_is_chosen_once_and_used_for_every_later_month(self):
        self.read()
        first = self.set_ledger()
        self.assertEqual(first.status_code, 201, first.content[:400])
        treatment = first.json()['ledger']['treatment']['id']
        # saving the rules again without naming one keeps the treatment in force
        again = self.set_ledger(version=first.json()['ledger']['version'], treatment_text=None, max_age_seconds=3600)
        self.assertEqual(again.status_code, 201, again.content[:400])
        self.assertEqual(again.json()['ledger']['treatment']['id'], treatment)
        self.assertEqual(Evidence.objects.filter(case=self.case, kind=books_rules.TREATMENT).count(), 1)
        # the maps used for the next month: November's ledger reading uses the same treatment with nothing entered again
        saved = self.set_maps()
        carried = self.save(rule='carry', version=saved['maps']['version'], period=LATER)
        self.assertEqual(carried.status_code, 201, carried.content[:400])
        self.assertEqual(carried.json()['ledger']['treatment']['id'], treatment)
        self.read_later()
        body = json.loads(month_books.prepare(self.lead, self.case, LATER, 'ledger')['ledger_source'].body)
        self.assertEqual((body['accounting_period'], body['treatment_evidence_id'], body['incumbent_user_reference']),
                         (LATER, treatment, month_books.ALL_POSTINGS))

    # --- management accounts --------------------------------------------------------------------------------------------------------

    def test_chidi_drafts_the_maps_from_the_read_and_finance_saves_and_carries_them(self):
        self.read(chart())
        before = (Evidence.objects.count(), Configuration.objects.count())
        rows = self.draft()
        self.assertEqual((Evidence.objects.count(), Configuration.objects.count()), before)   # drafting saves nothing
        # a clear QuickBooks type (or type and name) places the account, with the reason on the row
        self.assertEqual((rows['travel']['line'], rows['bank']['line'], rows['salaries']['line']), ('opex', 'asset', 'staff_cost'))
        self.assertIn('QuickBooks type “Expense” and the name says “Salaries”', rows['salaries']['why'])
        # a unit is only suggested, where the name says it; an expense naming none is suggested for a shared pool; nothing is applied
        self.assertEqual((rows['saas']['treatment'], rows['saas']['unit'], rows['saas']['suggestion']),
                         (None, None, {'treatment': 'direct', 'unit': 'SaaS', 'pool': None}))
        self.assertEqual((rows['travel']['treatment'], rows['travel']['suggestion']), (None, {'treatment': 'pool', 'unit': None, 'pool': 'shared-costs'}))
        self.assertIn('Engineering proposal from PSL’s Notes and account names', rows['travel']['why'])
        self.assertIn('How it is split is PSL to confirm', rows['travel']['why'])
        self.assertEqual((rows['sales']['suggestion'], rows['sales']['treatment']), (None, None))   # “Account sales” names no unit
        self.assertIn('No business unit in the name: Finance to choose.', rows['sales']['why'])
        self.assertEqual((rows['bank']['treatment'], rows['bank']['unit']), ('company', None))   # a balance-sheet account: company-wide
        # unclear: the two bases disagree, or QuickBooks gives a type that says nothing about the line
        for key in ('cogs-staff', 'odd'):
            self.assertEqual((rows[key]['line'], rows[key]['treatment']), (None, None), key)
        self.assertIn('Finance’s choice', rows['cogs-staff']['why'])
        self.assertIn('Finance to choose', rows['odd']['why'])
        # Finance saves: a new version of the maps, the month's convention and the source schema through the policy lifecycle
        saved = self.set_maps()
        maps = resolve(books_rules.MAPS, self.case).configuration
        values = {m['account']: m for m in reference_values(maps)}
        self.assertNotIn('travel', values)
        self.assertNotIn('odd', values)
        self.assertEqual((values['salaries']['report_line'], values['salaries']['metric'], values['salaries']['treatment'], values['salaries']['pool']),
                         ('staff_cost', 'staff_cost', 'pool', 'staff-costs'))
        self.assertEqual((values['sales']['treatment'], values['sales']['bu']), ('direct', 'saas'))   # the unit Finance picked
        self.assertEqual({m['entity'] for m in values.values()}, {'quickbooks-123'})
        convention = reference_values(resolve(books_rules.CONVENTION, self.case).configuration)[0]
        self.assertEqual((convention['period'], convention['currency'], convention['unit'], convention['sign_convention']),
                         (PERIOD, 'NGN', 'major_currency', 'debit_positive'))
        self.assertEqual(reference_values(resolve(books_rules.SCHEMA, self.case).configuration)[0], books_rules.COLUMNS)
        self.assertEqual((saved['maps']['status'], saved['maps']['period'], saved['maps']['version']), ('set', PERIOD, maps.revision))
        self.assertEqual(month_books.mapping_settings(self.case, PERIOD)[0], 'quickbooks-123')
        # the convention names one month: Use these maps for the next month makes a version for that month from the confirmed maps
        self.assertIn(LATER, saved['maps']['carry_to'])
        carried = self.save(rule='carry', version=maps.revision, period=LATER)
        self.assertEqual(carried.status_code, 201, carried.content[:400])
        later = {m['account']: m for m in reference_values(resolve(books_rules.MAPS, self.case).configuration)}
        self.assertEqual(set(later), set(values))
        self.assertEqual((later['salaries']['from_period'], later['salaries']['to_period']), (PERIOD, LATER))
        self.assertEqual(reference_values(resolve(books_rules.CONVENTION, self.case).configuration)[0]['period'], LATER)
        self.assertEqual(month_books.mapping_settings(self.case, LATER)[0], 'quickbooks-123')
        with self.assertRaises(month_books.Held) as held:
            month_books.mapping_settings(self.case, PERIOD)
        self.assertEqual(held.exception.where, '/setup/rules/finance#management-accounts')
        self.assertIn('Use them for October 2026', held.exception.items[0][1])

    def test_the_maps_month_is_the_latest_month_chidi_has_read(self):
        self.read()
        failed = {'error': 'unavailable'}
        ReportLedgerReading.objects.create(case=self.case, actor=self.lead, period='2026-12', lane='company', grant=self.tag, payload=failed,
                                           fingerprint=report_ledger.fingerprint(self.case, '2026-12', 'company', self.tag, failed))
        self.assertEqual(self.page()['maps']['months'], [PERIOD])   # a read that failed is not a month Chidi has read
        self.read_later()
        self.assertEqual(self.page()['maps']['months'], [LATER, PERIOD])

    def test_all_141_accounts_map_in_one_version(self):
        self.read(wide_chart())
        rows = self.draft()
        self.assertEqual(len(rows), 141)
        self.assertEqual({row['line'] for row in rows.values()}, {'opex'})   # Chidi places every account the type makes clear
        saved = self.save(rule='maps', version=self.page()['maps']['version'], period=PERIOD, rows=self.map_rows(rows))
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        self.assertEqual(len(reference_values(resolve(books_rules.MAPS, self.case).configuration)), 141)
        self.assertEqual((len(saved.json()['maps']['rows']), saved.json()['maps']['max']), (141, 500))
        self.assertEqual(len(month_books.mapping_settings(self.case, PERIOD)[1]), 141)
        rows = [{'account': f'acct-{n}', 'line': 'opex', 'treatment': 'direct', 'unit': 'SaaS'} for n in range(501)]
        refused = self.save(rule='maps', version=saved.json()['maps']['version'], period=PERIOD, rows=rows)
        self.assertEqual(refused.status_code, 422)
        self.assertIn('at most 500 accounts', refused.json()['message'])

    def draft_body(self, period=PERIOD):
        self.client.force_login(self.lead)
        response = self.client.get(f'{self.api}/maps-draft?period={period}')
        self.assertEqual(response.status_code, 200, response.content[:400])
        return response.json()

    def set_balance_maps(self):
        """Production's case: Chidi drafts every account a line, Finance presses “Accept Chidi's suggestions”, picks the unit of the app
        build and implementation accounts Chidi suggested nothing for, and saves once."""
        self.read(balance_chart())
        rows = {row['account']: row for row in self.draft_body()['rows']}
        chosen = {'app-build': 'Core Banking', 'implementation-cost': 'SaaS'}
        saved = self.save(rule='maps', version=self.page()['maps']['version'], period=PERIOD, rows=self.map_rows(rows, chosen=chosen))
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        return saved.json(), {m['account']: m for m in reference_values(resolve(books_rules.MAPS, self.case).configuration)}

    def test_balance_sheet_accounts_are_company_wide_and_chidi_suggests_psls_units_pools_and_company_level(self):
        self.read(balance_chart())
        draft = self.draft_body()
        self.assertNotIn('proposed_unit', draft)   # no unit is proposed for everything
        rows = {row['account']: row for row in draft['rows']}
        for key, line in BALANCE_SHEET.items():
            self.assertEqual((rows[key]['line'], rows[key]['treatment'], rows[key]['unit'], rows[key]['pool'], rows[key]['suggestion']),
                             (line, 'company', None, None, None), key)
            self.assertIn('company-wide: no business unit', rows[key]['why'])
        # PSL's four units are Setup's default: BaaS for BaaS and POS, IT Services for IT services, SaaS by its name; a shared pool for an
        # expense or staff cost naming no unit; the company level for other income and tax. Each is only a suggestion, labelled as ours.
        for key, (line, treatment, unit, pool) in SUGGESTED.items():
            row = rows[key]
            self.assertEqual((row['line'], row['treatment'], row['unit'], row['suggestion']),
                             (line, None, None, {'treatment': treatment, 'unit': unit, 'pool': pool}), key)
            self.assertIn('Engineering proposal from PSL’s Notes and account names', row['why'], key)
        self.assertIn('the name says “POS”, so Chidi suggests BaaS', rows['pos']['why'])
        self.assertIn('the name says “IT SERVICES”, so Chidi suggests IT Services', rows['it']['why'])
        self.assertIn('the shared pool “Staff costs”. How it is split is PSL to confirm.', rows['salaries']['why'])
        self.assertIn('reports income tax below unit profit, at the company level only', rows['tax']['why'])
        # app build and implementation can be SaaS or Core Banking work: nothing is suggested, Finance chooses
        for key, line in FINANCE_CHOOSES.items():
            self.assertEqual((rows[key]['line'], rows[key]['treatment'], rows[key]['suggestion']), (line, None, None), key)
            self.assertIn('the account can be SaaS or Core Banking work, so Chidi suggests no business unit. Finance chooses.', rows[key]['why'])
        # the lines say which need a unit; the page offers Setup's units and the shared pools, with no weights
        page = self.page()['maps']
        self.assertEqual({line['key']: line['needs_unit'] for line in page['lines']},
                         {'revenue': True, 'direct_cost': True, 'staff_cost': True, 'opex': True, 'other': True,
                          'asset': False, 'liability': False, 'equity': False})
        self.assertEqual((page['units'], page['pools']), (['BaaS', 'IT Services', 'SaaS', 'Core Banking'],
                                                          [{'key': 'shared-costs', 'label': 'Shared costs'}, {'key': 'staff-costs', 'label': 'Staff costs'}]))
        # accept the suggestions, choose the two Chidi left, one save: every account with a line is mapped in one version
        saved, values = self.set_balance_maps()
        self.assertEqual(set(values), {key for key, row in rows.items() if row['line']})
        self.assertEqual(saved['maps']['version'], resolve(books_rules.MAPS, self.case).configuration.revision)
        for key, line in BALANCE_SHEET.items():
            self.assertEqual((values[key]['metric'], values[key]['treatment'], values[key]['bu'], values[key]['pool']), (line, 'company', None, None))
        keys = {'BaaS': 'baas', 'IT Services': 'it-services', 'SaaS': 'saas', None: None}
        for key, (line, treatment, unit, pool) in SUGGESTED.items():
            self.assertEqual((values[key]['metric'], values[key]['treatment'], values[key]['bu'], values[key]['pool']),
                             (line, treatment, keys[unit], pool), key)
        self.assertEqual((values['app-build']['bu'], values['implementation-cost']['bu']), ('core-banking', 'saas'))
        shown = {row['account']: row for row in saved['maps']['rows']}
        self.assertEqual((shown['bank']['treatment'], shown['bank']['unit']), ('company', None))
        self.assertEqual((shown['sales']['treatment'], shown['sales']['unit']), ('direct', 'BaaS'))
        self.assertEqual((shown['travel']['treatment'], shown['travel']['pool']), ('pool', 'shared-costs'))

    def test_an_income_or_cost_row_with_no_choice_and_a_balance_sheet_row_with_a_unit_are_refused(self):
        self.read(balance_chart())
        version = self.page()['maps']['version']
        rows = {row['account']: row for row in self.draft_body()['rows']}
        good = {row['account']: row for row in self.map_rows(rows)}
        before = Configuration.objects.count()
        for account, change, words in (
                ('travel', dict(treatment=None, unit=None, pool=None), 'income and cost accounts need one'),
                ('app-build', dict(treatment=None, unit=None, pool=None), 'income and cost accounts need one'),
                ('investment', dict(treatment='company', unit='SaaS'), 'Company level: it has no business unit'),
                ('sales', dict(treatment='direct', unit='Elsewhere'), 'Choose a business unit from Setup › Business units'),
                ('bank', dict(treatment='direct', unit='SaaS'), 'company-wide'),
                ('capital', dict(treatment=None, unit='SaaS'), 'company-wide'),
                ('payables', dict(treatment='pool', unit=None, pool='shared-costs'), 'company-wide')):
            sent = [dict(row, **change) if key == account else row for key, row in good.items()]
            refused = self.save(rule='maps', version=version, period=PERIOD, rows=sent)
            self.assertEqual(refused.status_code, 422, (account, refused.content[:300]))
            self.assertIn(words, refused.json()['message'], account)
        self.assertEqual(Configuration.objects.count(), before)
        # the maps' own validator refuses a unit on a balance-sheet account for any other path too
        value = {'key': 'map-bank', 'entity': 'quickbooks-123', 'from_period': PERIOD, 'to_period': PERIOD, 'account': 'bank', 'report_line': 'asset',
                 'metric': 'asset', 'treatment': 'direct', 'bu': 'saas', 'pool': None, 'source_rows': 'reject_duplicate_accounts'}
        decision = self.f['e']['policy_decision']
        with self.assertRaisesMessage(ValidationError, 'Balance-sheet accounts are company-wide'):
            finance_policy(self.f['actor'], self.case, books_rules.MAPS, [value], decision)
        self.assertEqual(finance_policy(self.f['actor'], self.case, books_rules.MAPS, [dict(value, treatment='company', bu=None)], decision).component,
                         books_rules.MAPS)

    def test_chidi_suggests_only_units_listed_in_setup(self):
        data = balance_chart()
        data['accounts'].append(dict(account('20', 'studio-rent', 'Expense', '10.00'), name='Studio rent'))
        self.read(data)
        # SaaS alone (0102's seed before 0104): BaaS and IT Services are not units here, so those names get no unit
        BusinessUnitSetting.objects.create(tenant=self.case.tenant, synthetic=self.case.synthetic, version=1,
                                           units=[{'name': 'SaaS', 'line': 'pm-projects'}])
        rows = {row['account']: row for row in self.draft_body()['rows']}
        for key in ('sales', 'pos', 'it'):
            self.assertIsNone(rows[key]['suggestion'], key)
            self.assertIn('No business unit in the name: Finance to choose.', rows[key]['why'])
        self.assertEqual(rows['saas']['suggestion'], {'treatment': 'direct', 'unit': 'SaaS', 'pool': None})
        # a unit's own name always counts; an expense naming none still goes to the shared pool
        BusinessUnitSetting.objects.create(tenant=self.case.tenant, synthetic=self.case.synthetic, version=2, actor=self.f['actor'],
                                           units=[{'name': 'SaaS', 'line': 'pm-projects'}, {'name': 'Studio', 'line': None}])
        rows = {row['account']: row for row in self.draft_body()['rows']}
        self.assertEqual(rows['studio-rent']['suggestion'], {'treatment': 'direct', 'unit': 'Studio', 'pool': None})
        self.assertEqual(rows['travel']['suggestion'], {'treatment': 'pool', 'unit': None, 'pool': 'shared-costs'})
        self.assertEqual((rows['bank']['treatment'], rows['bank']['unit']), ('company', None))

    def test_month_books_management_accounts_and_the_unit_report_keep_company_accounts_out_of_units(self):
        self.set_balance_maps()
        saved = self.save(rule='income', version=self.page()['income']['version'], report_line='revenue')
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        # month books: the mapping and the income detail from the maps
        made = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')
        run = made['mapping']
        mapped = {r['account']: r for r in run.result['rows']}
        for key in BALANCE_SHEET:
            self.assertEqual((mapped[key]['treatment'], mapped[key]['bu'], mapped[key]['findings']), ('company', None, []), key)
        self.assertEqual((mapped['sales']['treatment'], mapped['sales']['bu']), ('direct', 'baas'))
        self.assertEqual((mapped['travel']['treatment'], mapped['travel']['pool']), ('pool', 'shared-costs'))
        self.assertEqual((mapped['tax']['treatment'], mapped['tax']['bu']), ('company', None))
        self.assertEqual([r['amount'] for r in json.loads(made['income_detail'].body)['rows']], ['-600.00', '-400.00'])
        # the business-unit allocation, with PSL's four units: each unit gets what is directly its own; the company-level and
        # balance-sheet accounts are never given to a unit; the shared pools wait for PSL's split (never 0)
        entity = 'quickbooks-123'
        decision = self.f['e']['policy_decision']
        finance_policy(self.f['actor'], self.case, 'D10.report_category_effective_dates',
                       [{'entity': entity, 'from_period': PERIOD, 'to_period': PERIOD, 'key': key, 'name': name}
                        for key, name in (('baas', 'BaaS'), ('it-services', 'IT Services'), ('saas', 'SaaS'), ('core-banking', 'Core Banking'))],
                       decision)
        allocation = analysis.allocate(self.lead, self.case.pk, run.pk, ['revenue', 'direct_cost', 'staff_cost', 'opex', 'other'], rev(self.case))
        allocated = {r['account']: r for r in allocation.result['rows']}
        self.assertFalse(set(BALANCE_SHEET) & set(allocated))
        self.assertEqual((allocated['sales']['allocations'], allocated['app-build']['allocations']), ({'baas': '-1000.00'}, {'core-banking': '-40.00'}))
        for key in ('investment', 'tax'):
            self.assertEqual((allocated[key]['status'], allocated[key]['allocations']), ('company_only', {}), key)
        for key in ('travel', 'salaries'):
            self.assertEqual((allocated[key]['status'], allocated[key]['allocations']), ('held', {}), key)
            self.assertIn('Configure exactly one effective pool rule', allocated[key]['allocation_findings'][0])
        # management accounts: the company figures keep everything; a unit holds only what was allocated to it
        rules = []
        for rule in json.loads((settings.BASE_DIR / 'fixtures/finance-analysis.json').read_text())['formulas']:
            oracle = add_evidence(self.f['actor'], self.case.pk, 'finance_oracle', json.dumps(rule['oracles'], sort_keys=True),
                                  'synthetic:manual-golden-' + rule['key'])
            rules.append(dict(rule, entity=entity, from_period=PERIOD, to_period=PERIOD, oracle_evidence_id=oracle.pk))
        finance_policy(self.f['actor'], self.case, 'D06.rule_oracle_refs', rules, decision)
        formula = analysis.calculate(self.lead, self.case.pk, allocation.pk, rev(self.case))
        company, units = formula.result['company'], formula.result['by_bu']
        self.assertEqual(company['asset_display']['value'], '0.69')   # bank 40 + fixed asset 500 + receivables 150, in thousands
        self.assertEqual(set(units), {'baas', 'it-services', 'saas', 'core-banking'})
        self.assertFalse(any('asset_display' in figures for figures in units.values()))
        self.assertEqual(formula.result['bu_comparison']['revenue']['difference'], '0.00')   # every revenue account is a unit's
        self.assertIsNotNone(company['expenses']['value'])
        self.assertEqual({figures['expenses']['value'] for figures in units.values()}, {None})   # the pools' split is PSL to confirm

    # --- income schedules ------------------------------------------------------------------------------------------------------------

    def test_the_income_rules_and_the_maps_let_chidi_make_the_income_detail(self):
        # without a confirmed convention the month's one is the reviewed v1 shape: no report tolerance is invented (PSL to confirm)
        convention = resolve(books_rules.CONVENTION, self.case).configuration
        transition(self.f['actor'], convention.pk, 'revoked')
        self.set_maps()
        made = resolve(books_rules.CONVENTION, self.case).configuration
        self.assertEqual(RegisteredReference.objects.get(case=self.case, ref=made.envelope['value']['artifact_ref']).schema_ref,
                         'schema:psl/source-conventions/v1')
        held = item(self.hub(), 'schedules')
        self.assertEqual(held['needs']['items'][0]['url'], '/setup/rules/finance#income-schedules')
        page = self.page()
        self.assertEqual([line['key'] for line in page['income']['lines']], ['asset', 'direct_cost', 'revenue', 'staff_cost'])
        saved = self.save(rule='income', version=page['income']['version'], report_line='revenue')
        self.assertEqual(saved.status_code, 201, saved.content[:600])
        income = saved.json()['income']
        self.assertEqual((income['status'], income['period'], income['report_line'], income['line_label']), ('set', PERIOD, 'revenue', 'Revenue'))
        rule = reference_values(resolve(books_rules.INCOME, self.case).configuration)[0]
        self.assertEqual((rule['entity'], rule['currency'], rule['source_unit'], rule['target_unit'], rule['factor']),
                         ('quickbooks-123', 'NGN', 'major_currency', 'major_currency', '1'))
        self.assertEqual(item(self.hub(), 'schedules')['action']['kind'], 'prepare')
        made = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')
        detail = json.loads(made['income_detail'].body)
        self.assertEqual((detail['entity'], detail['report_line']), ('quickbooks-123', 'revenue'))
        self.assertEqual([r['amount'] for r in detail['rows']], ['-600.00', '-400.00'])
        # carrying the maps to the next month carries the income rules with them
        self.save(rule='carry', version=self.page()['maps']['version'], period=LATER)
        self.assertEqual(reference_values(resolve(books_rules.INCOME, self.case).configuration)[0]['period'], LATER)

    # --- who may set them --------------------------------------------------------------------------------------------------------------

    def test_only_the_finance_lead_or_an_administrator_sets_them(self):
        from apps.identity import staff, teams
        from .helpers import rev
        team = teams.create_team(self.f['actor'], self.case.pk, 'pmo-lead', 'Rules check pmo')
        _, token = staff.invite_person(self.f['actor'], self.case.pk, 'rules-pmo-lead', 'rules-pmo-lead', 'rules-pmo-lead@example.invalid',
                                      rev(self.case), role='pmo-lead', mode='lead', team_id=team.pk)
        pmo_lead = staff.accept(token, 'synthetic-department-password')
        _, token = staff.invite_person(pmo_lead, self.case.pk, 'rules-pmo', 'rules-pmo', 'rules-pmo@example.invalid', rev(self.case),
                                      role='pmo-lead', mode='member', team_id=team.pk)
        pmo = staff.accept(token, 'synthetic-department-password')
        self.read(chart())
        before = (Evidence.objects.count(), Configuration.objects.count())
        # a PMO Lead reads the organisation's rules (policy.read) and sees them read only
        reader = self.page(pmo_lead)
        self.assertEqual((reader['can_set'], reader['ledger']['treatments'], reader['maps']['carry_to'], reader['maps']['can_draft']),
                         (False, [], [], False))
        self.assertIn('Only the Finance Lead or an administrator', reader['set_note'])
        for who in (self.member, pmo, pmo_lead):
            self.assertIn(self.set_ledger(who).status_code, (403, 404))
            self.assertIn(self.save(who, rule='income', version=None, report_line='revenue').status_code, (403, 404))
            self.assertIn(self.save(who, rule='carry', version=None, period=LATER).status_code, (403, 404))
            self.client.force_login(who)
            self.assertIn(self.client.get(f'{self.api}/maps-draft?period={PERIOD}').status_code, (403, 404))
        self.assertEqual(self.set_ledger(pmo_lead).status_code, 403)
        self.assertEqual((Evidence.objects.count(), Configuration.objects.count()), before)
        # an administrator sets them as themselves (the policy actions their role holds); the record names them
        admin = self.set_ledger(self.f['actor'])
        self.assertEqual(admin.status_code, 201, admin.content[:400])
        config = resolve(books_rules.LEDGER, self.case).configuration
        self.assertEqual(config.created_by_id, self.f['actor'].pk)
        self.assertTrue(Audit.objects.filter(action=books_rules.SET, actor=self.f['actor'], data__configuration=config.pk).exists())

    def test_the_rules_are_set_on_the_organisation_workspace_only(self):
        project = Case.objects.create(kind='project', title='Another project', tenant=self.case.tenant, synthetic=True)
        from apps.identity.models import Grant
        Grant.objects.create(case=project, user=self.f['actor'], action='policy.read')
        Grant.objects.create(case=project, user=self.f['actor'], action='case.read')
        self.client.force_login(self.f['actor'])
        refused = self.client.get(f'/api/v1/setup/{project.pk}/finance-rules')
        self.assertEqual(refused.status_code, 422, refused.content[:300])
        self.assertIn('organisation’s own workspace', refused.json()['message'])
        homes = self.client.get('/api/v1/setup/scopes').json()['organisation_homes']
        self.assertEqual(homes, [{'organisation': self.case.tenant, 'case_id': str(self.case.pk)}])

    # --- the hub's words ----------------------------------------------------------------------------------------------------------------

    def test_the_hub_offers_no_structured_file_to_finance_and_reads_plainly(self):
        self.read()
        hub = self.hub()
        for key in ('ledger', 'schedules'):
            shown = item(hub, key)
            self.assertIsNone((shown['needs'] or {}).get('upload'), key)
            self.assertNotEqual(shown['action']['kind'], 'upload', key)
        self.client.force_login(self.lead)
        sent = self.client.post(f'{self.url()}/hub/ledger/source', {'file': SimpleUploadedFile('reading.json', b'{}')})
        self.assertEqual(sent.status_code, 403, sent.content[:300])
        words = ' '.join(shown_text(hub))
        self.assertNotRegex(words, r'(?i)\bthe the\b')
        self.assertNotRegex(words, r'\b(BU|PPE)\b')
        self.assertNotRegex(words, r'the (ledger verifier|ledger reviewer|Finance preparer|BU reviewer|PPE reviewer|schedules reviewer|factory)\b')
        ppe = item(hub, 'ppe')
        self.assertIsNotNone(ppe)
        # "What happens next" names people: here the one other Finance person reviews
        stations = item(hub, 'ledger')['needs']['stations']
        other = self.member.get_full_name() or self.member.username
        self.assertIn(f'{other} (not you)', [s['role'] for s in stations])
        # an administrator keeps the structured file
        self.assertTrue(month_hub.structured(self.f['actor'], self.case, 'ledger'))
        self.assertFalse(month_hub.structured(self.lead, self.case, 'ledger'))
        self.assertTrue(month_hub.structured(self.lead, self.case, 'ppe'))
        self.assertFalse(re.search(r'\bthe the\b', ' '.join(shown_text(self.hub(self.member)))))

    def test_the_hub_and_setup_never_show_the_company_or_a_raw_user_reference(self):
        oauth.IntuitConnection.objects.filter(home=self.case).update(company_name='PSL Group Ltd')
        self.read()
        hidden = ('PSL Group Ltd', 'quickbooks-123', month_books.ALL_POSTINGS, 'QuickBooks company', 'QuickBooks user')
        def check(*values):
            for value in values:
                words = shown_text(value)
                for text in hidden:
                    self.assertFalse([w for w in words if text in w], text)
                self.assertNotIn('123', words)
        check(self.hub(), self.page())   # nothing set yet: held with the words to set
        self.assertEqual(self.set_ledger().status_code, 201)
        self.set_maps()
        check(self.hub(), self.page())
        self.assertNotIn('realm', self.page()['connection'] or {})

    # --- business unit splits & salary-weighted switch ------------------------------------------------------------------------------

    def test_finance_sets_business_unit_splits_toggles_other_staff_cost_method_and_carries_forward(self):
        self.read(chart())
        self.set_maps()
        page = self.page()
        self.assertIn(page['pools']['status'], ('not_set', 'confirm'))
        self.assertEqual([w['unit'] for w in page['pools']['shared_weights']], ['BaaS', 'IT Services', 'SaaS', 'Core Banking'])
        initial_version = page['pools']['version']
        # invalid total (95%) is refused
        bad = self.save(
            rule='pools', version=initial_version, staff_method='salary_weighted',
            shared_weights=[{'unit': 'BaaS', 'weight': '50'}, {'unit': 'IT Services', 'weight': '5'},
                            {'unit': 'SaaS', 'weight': '15'}, {'unit': 'Core Banking', 'weight': '25'}],
        )
        self.assertEqual(bad.status_code, 422)
        self.assertIn('100%', bad.json()['message'])
        # valid 50 / 5 / 15 / 30 with Salary % saves D07.allocation_pool_rules + D07.rounding_residual_rule_id
        weights = [{'unit': 'BaaS', 'weight': '50'}, {'unit': 'IT Services', 'weight': '5'},
                   {'unit': 'SaaS', 'weight': '15'}, {'unit': 'Core Banking', 'weight': '30'}]
        saved = self.save(rule='pools', version=initial_version, staff_method='salary_weighted', shared_weights=weights)
        self.assertEqual(saved.status_code, 201, saved.content[:400])
        pools = saved.json()['pools']
        self.assertEqual((pools['status'], pools['staff_method'], pools['staff_method_label']),
                         ('set', 'salary_weighted', 'Salary %'))
        self.assertEqual(pools['shared_weights'], weights)
        self.assertEqual(resolve(books_rules.ROUNDING, self.case).status, 'ACTIVE')
        # switching Other Staff Cost from Salary % to Headcount % creates a new version cleanly
        toggled = self.save(rule='pools', version=pools['version'], staff_method='headcount_weighted', shared_weights=weights)
        self.assertEqual(toggled.status_code, 201, toggled.content[:400])
        self.assertEqual(toggled.json()['pools']['staff_method'], 'headcount_weighted')
        self.assertEqual(toggled.json()['pools']['staff_method_label'], 'Headcount %')
        # carrying maps forward to next month carries the pool rules too
        carried = self.save(rule='carry', version=saved.json()['maps']['version'], period=LATER)
        self.assertEqual(carried.status_code, 201, carried.content[:400])
        self.assertEqual((carried.json()['pools']['status'], carried.json()['pools']['period']), ('set', LATER))

    def test_salary_weighted_pool_allocates_by_direct_staff_cost_and_holds_when_missing(self):
        from types import SimpleNamespace
        from apps.finance.allocation import CATALOG, POOLS, ROUNDING, allocate_rows
        from apps.policy.finance_drafts import draft_finance_policy
        from apps.policy.services import transition
        self.read(chart())
        self.set_maps()
        saved = self.save(
            rule='pools', version=self.page()['pools']['version'], staff_method='salary_weighted',
            shared_weights=[{'unit': 'BaaS', 'weight': '50'}, {'unit': 'IT Services', 'weight': '5'},
                            {'unit': 'SaaS', 'weight': '15'}, {'unit': 'Core Banking', 'weight': '30'}],
        )
        self.assertEqual(saved.status_code, 201, saved.content[:400])
        decision = Evidence.objects.filter(case=self.case, kind='policy_decision').order_by('-pk').first()
        cat_rows = [{'key': books_rules.unit_key(u), 'name': u, 'entity': 'quickbooks-123',
                     'from_period': PERIOD, 'to_period': PERIOD}
                    for u in ('BaaS', 'IT Services', 'SaaS', 'Core Banking')]
        cat_cfg = draft_finance_policy(self.f['actor'], self.case.pk, CATALOG, cat_rows, decision.pk, timezone.now() - timedelta(seconds=1))
        transition(self.f['actor'], cat_cfg.pk, 'validated')
        transition(self.f['actor'], cat_cfg.pk, 'active')
        rnd_cfg = draft_finance_policy(self.f['actor'], self.case.pk, ROUNDING, books_rules.DEFAULT_ROUNDING, decision.pk, timezone.now() - timedelta(seconds=1))
        transition(self.f['actor'], rnd_cfg.pk, 'validated')
        transition(self.f['actor'], rnd_cfg.pk, 'active')
        configs = {
            CATALOG: resolve(CATALOG, self.case).configuration,
            POOLS: resolve(POOLS, self.case).configuration,
            ROUNDING: resolve(ROUNDING, self.case).configuration,
        }
        parent = SimpleNamespace(
            source=SimpleNamespace(entity='quickbooks-123', case=self.case),
            result={
                'status': 'complete', 'entity': 'quickbooks-123', 'period': PERIOD, 'currency': 'NGN',
                'source_evidence_ids': [decision.pk],
                'rows': [
                    {'source_line': 'L1', 'account': 's-baas', 'metric': 'staff_cost', 'treatment': 'direct', 'bu': 'baas', 'pool': None, 'amount': '200'},
                    {'source_line': 'L2', 'account': 's-it', 'metric': 'staff_cost', 'treatment': 'direct', 'bu': 'it-services', 'pool': None, 'amount': '100'},
                    {'source_line': 'L3', 'account': 's-saas', 'metric': 'staff_cost', 'treatment': 'direct', 'bu': 'saas', 'pool': None, 'amount': '300'},
                    {'source_line': 'L4', 'account': 's-cb', 'metric': 'staff_cost', 'treatment': 'direct', 'bu': 'core-banking', 'pool': None, 'amount': '400'},
                    {'source_line': 'L5', 'account': 'other-staff', 'metric': 'staff_cost', 'treatment': 'pool', 'bu': None, 'pool': 'staff-costs', 'amount': '1000'},
                    {'source_line': 'L6', 'account': 'rent', 'metric': 'opex', 'treatment': 'pool', 'bu': None, 'pool': 'shared-costs', 'amount': '1000'},
                ],
            },
        )
        out = allocate_rows(parent, ['staff_cost', 'opex'], configs, actor=self.lead)
        self.assertEqual(out['status'], 'complete', out['findings'])
        by_line = {r['source_line']: r for r in out['rows']}
        # Other Staff Cost splits 20/10/30/40 by direct salary share
        self.assertEqual(by_line['L5']['allocations'], {'baas': '200.00', 'core-banking': '400.00', 'it-services': '100.00', 'saas': '300.00'})
        self.assertEqual(by_line['L5']['basis']['method'], 'salary_weighted')
        # OPEX splits 50/5/15/30 by Victoria's fixed weights
        self.assertEqual(by_line['L6']['allocations'], {'baas': '500.00', 'core-banking': '300.00', 'it-services': '50.00', 'saas': '150.00'})
        self.assertTrue(out['conservation']['staff_cost']['conserved'])
        self.assertTrue(out['conservation']['opex']['conserved'])
        # Without direct staff costs, salary_weighted holds cleanly instead of fabricating weights
        parent.result['rows'] = [by_line['L5']]
        held = allocate_rows(parent, ['staff_cost'], configs, actor=self.lead)
        self.assertEqual(held['status'], 'needs_attention')
        self.assertIn('Direct staff costs per business unit are required', held['findings'][0])
