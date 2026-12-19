"""PSL Group's business units (design engineer decision, 15 Dec 2026): a fixed organisation setting an administrator edits in Setup.

Real services and PostgreSQL. The admin sets and versions the units; anyone else is refused on the server; the input rules refuse the
whole family of unsafe names and lines; SaaS revenue is the Overview's figures for PM projects, listed invoice by invoice; a unit with
no connected line never carries a figure, least of all 0.
"""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone
from jsonschema import Draft202012Validator, FormatChecker

from apps.core.factory_api import bu_stations
from apps.core.factory_api.urls import contract
from apps.core.models import Audit
from apps.finance import business_units as domain, overview_revenue
from apps.finance.business_unit_models import BusinessUnitSetting
from tests import settlement_helpers as s
from tests.obligation_helpers import issue_identified
from tests.test_primary_roles import fixture

PATH = '/api/v1/setup/{case_id}/business-units'
SAAS = {'name': 'SaaS', 'line': 'pm-projects'}
# PSL's four report units (design engineer, 18 Dec 2026): only SaaS has a connected line.
FOUR = [{'name': 'BaaS', 'line': None}, {'name': 'IT Services', 'line': None}, SAAS, {'name': 'Core Banking', 'line': None}]


class SettingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.root, cls.admin, cls.authority, cls.case, cls.other, cls.people = fixture()
        cls.member = cls.people['hr']
        cls.stranger = get_user_model().objects.create_user('bu-setup-stranger')

    def url(self):
        return PATH.format(case_id=self.case.pk)

    def get(self, user):
        self.client.force_login(user)
        return self.client.get(self.url())

    def post(self, user, units, version=None):
        self.client.force_login(user)
        return self.client.post(self.url(), {'version': version, 'units': units}, content_type='application/json')

    def valid(self, response, method, status):
        self.assertEqual(response.status_code, status, response.content[:500])
        schema = contract()['paths'][PATH][method]['responses'][str(status)]['content']['application/json']['schema']
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(response.json())
        return response.json()

    def test_before_anything_is_saved_the_default_is_psls_four_units_with_saas_on_the_pm_line_and_says_it_is_not_confirmed(self):
        read = self.valid(self.get(self.admin), 'get', 200)
        self.assertEqual((read['version'], read['confirmed'], read['can_edit']), (None, False, True))
        self.assertEqual(read['units'], [{'name': 'BaaS', 'line': None, 'line_title': None, 'connected': False},
                                         {'name': 'IT Services', 'line': None, 'line_title': None, 'connected': False},
                                         {'name': 'SaaS', 'line': 'pm-projects', 'line_title': 'PM projects', 'connected': True},
                                         {'name': 'Core Banking', 'line': None, 'line_title': None, 'connected': False}])
        self.assertEqual([(l['key'], l['connected']) for l in read['lines']], [('pm-projects', True), ('baas', False), ('subscriptions', False)])

    def test_the_admin_sets_the_units_and_each_save_is_a_new_audited_version(self):
        first = self.valid(self.post(self.admin, [SAAS, {'name': '  Studio   Works ', 'line': None}]), 'post', 201)
        self.assertEqual((first['version'], first['confirmed'], first['set_by']), (1, True, self.admin.get_username()))
        self.assertEqual([(u['name'], u['connected']) for u in first['units']], [('SaaS', True), ('Studio Works', False)])
        second = self.valid(self.post(self.admin, [SAAS], version=1), 'post', 201)
        self.assertEqual((second['version'], [h['units'] for h in second['history']]), (2, [['SaaS'], ['SaaS', 'Studio Works']]))
        self.assertEqual(list(BusinessUnitSetting.objects.order_by('version').values_list('version', flat=True)), [1, 2])
        audits = Audit.objects.filter(case=self.case, action=domain.AUDIT).order_by('pk')
        self.assertEqual([a.data['version'] for a in audits], [1, 2])
        self.assertEqual(audits[1].data['previous'], [SAAS, {'name': 'Studio Works', 'line': None}])
        with self.assertRaises(ValueError):    # history is append-only
            BusinessUnitSetting.objects.get(version=1).save()

    def test_someone_who_is_not_an_administrator_can_read_but_never_change_the_units(self):
        read = self.valid(self.get(self.member), 'get', 200)
        self.assertFalse(read['can_edit'])
        self.assertEqual(self.post(self.member, [SAAS, {'name': 'Mine', 'line': None}]).status_code, 403)
        self.assertEqual(self.post(self.people['ceo'], [SAAS]).status_code, 403)    # a leader of another kind is no administrator either
        self.assertEqual(self.post(self.stranger, [SAAS]).status_code, 404)    # someone who cannot open the workspace sees nothing of it
        self.assertEqual(self.get(self.stranger).status_code, 404)
        self.assertFalse(BusinessUnitSetting.objects.exists())
        with self.assertRaises(PermissionDenied):    # the same check for any path that is not the API
            domain.save(self.member, self.case.pk, [SAAS], None)
        self.client.logout()
        self.assertEqual(self.client.post(self.url(), {'version': None, 'units': [SAAS]}, content_type='application/json').status_code, 401)

    def test_another_organisations_admin_cannot_change_these_units(self):
        self.assertEqual(self.post(self.root, [SAAS]).status_code, 404)    # a superuser without a workspace grant is not an administrator here
        self.assertFalse(BusinessUnitSetting.objects.exists())

    def test_every_unsafe_unit_list_is_refused_and_nothing_is_saved(self):
        long = 'x' * (domain.MAX_NAME + 1)
        bad = {
            'no units': [],
            'too many': [{'name': f'Unit {n}', 'line': None} for n in range(domain.MAX_UNITS + 1)],
            'blank name': [{'name': '', 'line': None}],
            'whitespace only': [{'name': ' \t ', 'line': None}],
            'too long': [{'name': long, 'line': None}],
            'control character': [{'name': 'Saa\x00S', 'line': None}],
            'newline': [{'name': 'Saa\nS', 'line': None}],
            'tab': [{'name': 'Saa\tS', 'line': None}],
            'non-breaking space': [{'name': 'Saa\u00a0S', 'line': None}],
            'zero-width space': [{'name': 'Saa\u200bS', 'line': None}],
            'direction override': [{'name': 'Saa\u202eS', 'line': None}],
            'line separator': [{'name': 'Saa\u2028S', 'line': None}],
            'a lookalike of a name already listed, with a zero-width joiner': [SAAS, {'name': 'Saa\u200dS', 'line': None}],
            'same name twice': [SAAS, {'name': 'SaaS', 'line': None}],
            'same name, other case': [SAAS, {'name': 'SAAS', 'line': None}],
            'same name, other spacing': [{'name': 'Studio  Works', 'line': None}, {'name': ' studio works', 'line': None}],
            'a line that is not connected yet': [{'name': 'BaaS', 'line': 'baas'}],
            'another not connected line': [{'name': 'Plans', 'line': 'subscriptions'}],
            'an unknown line': [{'name': 'Other', 'line': 'quickbooks'}],
            'the line twice': [SAAS, {'name': 'Second', 'line': 'pm-projects'}],
        }
        for label, units in bad.items():
            with self.subTest(label):
                self.assertEqual(self.post(self.admin, units).status_code, 422, label)
        for label, units in {'an extra key': [{'name': 'SaaS', 'line': None, 'revenue': '9'}], 'a number for a name': [{'name': 5, 'line': None}],
                             'not a list': 'SaaS', 'a missing line': [{'name': 'SaaS'}]}.items():
            with self.subTest(label):
                self.assertIn(self.post(self.admin, units).status_code, (400, 422), label)
        self.assertFalse(BusinessUnitSetting.objects.exists())
        self.assertFalse(Audit.objects.filter(action=domain.AUDIT).exists())

    def test_a_stale_save_is_refused_so_one_admin_does_not_overwrite_another(self):
        self.valid(self.post(self.admin, [SAAS]), 'post', 201)
        self.assertEqual(self.post(self.admin, [SAAS, {'name': 'Late', 'line': None}], version=None).status_code, 409)
        self.assertEqual(self.post(self.admin, [SAAS, {'name': 'Late', 'line': None}], version=7).status_code, 409)
        self.assertEqual(BusinessUnitSetting.objects.count(), 1)

    def test_the_setting_belongs_to_its_organisation(self):
        self.valid(self.post(self.admin, [SAAS, {'name': 'Studio', 'line': None}]), 'post', 201)
        self.assertEqual(domain.names(self.other), ['SaaS', 'Studio'])    # the other workspace of the same organisation shares it
        stranger = SimpleNamespace(tenant='another-organisation', synthetic=self.case.synthetic)
        self.assertEqual(domain.names(stranger), ['BaaS', 'IT Services', 'SaaS', 'Core Banking'])    # another organisation: the default


class RevenueTests(TestCase):
    def setUp(self):
        self.actor, self.case, self.cov, self.prep, self.proofs = s.fixture()

    def issued(self, reference):
        return issue_identified(self.actor, self.case, s.draft(self.actor, self.case, self.prep, reference), self.proofs)

    def month(self):
        today = timezone.localdate()
        return today.replace(day=1), today

    def test_saas_revenue_is_the_sum_of_issued_and_received_figures_for_pm_projects_in_the_period(self):
        issue = self.issued('INV-SAAS-1')
        receipt, lot = s.receipt(self.actor, self.case, '50.00')
        s.assign(self.actor, self.case, receipt, self.cov, self.proofs)
        s.allocate(self.actor, self.case, lot, issue, '10', self.proofs)
        s.receipt(self.actor, self.case, '999.00', ref='tx-unverified', verify=False)    # not verified cash: never counted
        first, last = self.month()
        figures = domain.revenue(self.actor, SAAS, first, last)
        self.assertEqual((Decimal(figures['invoiced']), Decimal(figures['received'])), (issue.invoice.amount, Decimal('50')))
        # the same figures the Overview draws for the same days, and the invoices and payments that make them up
        self.client.force_login(self.actor)
        overview = self.client.get('/api/v1/overview', {'period': 'custom', 'from': first.isoformat(), 'to': last.isoformat()}).json()['revenue']
        self.assertEqual(Decimal(figures['invoiced']), Decimal(overview['totals']['invoiced']['value']))
        self.assertEqual(Decimal(figures['received']), Decimal(overview['totals']['received']['value']))
        self.assertEqual([i['reference'] for i in figures['invoices']], ['INV-SAAS-1'])
        self.assertEqual(sum(Decimal(i['amount']) for i in figures['invoices']), Decimal(figures['invoiced']))
        self.assertEqual([(p['reference'], p['amount']) for p in figures['payments']], [('synthetic-bank tx-cash-1', '50.00')])
        self.assertEqual((figures['limited'], figures['left_out'], figures['other_currency']), (False, 0, 0))

    def test_a_period_with_no_invoices_is_zero_for_a_connected_line_but_an_unconnected_unit_has_no_figure(self):
        self.issued('INV-SAAS-1')
        long_ago = timezone.localdate() - timedelta(days=400)
        empty = domain.revenue(self.actor, SAAS, long_ago, long_ago + timedelta(days=27))
        self.assertEqual((empty['invoiced'], empty['received'], empty['invoices'], empty['payments']), ('0.00', '0.00', [], []))
        first, last = self.month()
        self.assertIsNone(domain.revenue(self.actor, {'name': 'Studio', 'line': None}, first, last))
        self.assertIsNone(domain.revenue(self.actor, {'name': 'BaaS', 'line': 'baas'}, first, last))

    def test_a_reader_with_no_project_access_gets_no_figure_not_zero(self):
        from django.contrib.auth import get_user_model
        outsider = get_user_model().objects.create_user('bu-revenue-outsider')
        first, last = self.month()
        self.assertIsNone(domain.revenue(outsider, SAAS, first, last))

    def test_the_stations_block_names_connected_and_not_connected_units_and_never_shows_a_zero_for_the_latter(self):
        self.issued('INV-SAAS-1')
        BusinessUnitSetting.objects.create(tenant=self.case.tenant, synthetic=self.case.synthetic, version=1,
                                           units=[SAAS, {'name': 'Studio', 'line': None}])
        block = bu_stations._business_units(self.actor, SimpleNamespace(case=self.case), None)    # no result yet: the last whole month
        self.assertEqual((block['confirmed'], block['count'], block['connected'], block['shared_split']), (True, 2, 1, None))
        saas, studio = block['units']
        self.assertTrue(saas['connected'])
        self.assertEqual((saas['revenue']['invoiced'], saas['revenue']['invoices']), ('0.00', []))    # nothing was issued last month
        self.assertEqual(saas['staff_cost'], None)    # no reviewed staff totals yet: unknown, not 0
        self.assertEqual((studio['connected'], studio['revenue'], studio['staff_cost']), (False, None, None))
        # the month is the report's when it has a result, and the last whole month before one
        this_month = timezone.localdate().strftime('%Y-%m')
        block = bu_stations._business_units(self.actor, SimpleNamespace(case=self.case), {'period': this_month, 'units': []})
        self.assertEqual([i['reference'] for i in block['units'][0]['revenue']['invoices']], ['INV-SAAS-1'])
        result = {'period': '2026-02', 'units': [{'unit': 'saas', 'amount': '12.50'}]}
        block = bu_stations._business_units(self.actor, SimpleNamespace(case=self.case), result)
        self.assertEqual((block['period'], block['units'][0]['staff_cost']), ('2026-02', '12.50'))
        self.assertEqual((block['units'][0]['revenue']['first'], block['units'][0]['revenue']['last']), ('2026-02-01', '2026-02-28'))
        self.assertIsNone(block['units'][1]['staff_cost'])

    def test_the_overview_still_agrees_with_the_documents_it_is_listed_from(self):
        issue = self.issued('INV-SAAS-1')
        today = timezone.localdate()
        cases = [self.case]
        documents = overview_revenue.pm_documents(self.actor, cases, today, today)
        figures = overview_revenue._pm_projects(self.actor, cases, today, today, today - timedelta(days=1), today - timedelta(days=1), timezone.now())
        self.assertEqual(Decimal(figures['invoiced']['value']), documents['invoiced'])
        self.assertEqual(documents['invoiced'], issue.invoice.amount)
        self.assertEqual(Decimal(figures['received']['value']), documents['received'])


class SeedTests(TestCase):
    def test_the_migration_seeds_saas_on_the_pm_line_for_each_existing_organisation(self):
        from importlib import import_module

        from django.apps import apps

        from apps.core.models import Case

        Case.objects.create(tenant='seed-one', title='A', kind='project', synthetic=True)
        Case.objects.create(tenant='seed-one', title='B', kind='project', synthetic=True)
        Case.objects.create(tenant='seed-two', title='C', kind='project', synthetic=False)
        import_module('apps.finance.migrations.0102_business_units').seed(apps, None)
        rows = BusinessUnitSetting.objects.order_by('tenant')
        self.assertEqual([(r.tenant, r.synthetic, r.version, r.units, r.actor_id) for r in rows],
                         [('seed-one', True, 1, [SAAS], None), ('seed-two', False, 1, [SAAS], None)])
        case = Case.objects.get(title='C')
        self.assertEqual((domain.current(case)['version'], domain.current(case)['set_by'], domain.names(case)), (1, None, ['SaaS']))

    def test_the_migration_gives_the_four_units_only_where_the_untouched_saas_seed_is_the_only_version(self):
        from importlib import import_module

        from django.apps import apps

        admin = get_user_model().objects.create_user('bu-seed-admin')
        BusinessUnitSetting.objects.create(tenant='seeded', synthetic=True, version=1, units=[SAAS])
        BusinessUnitSetting.objects.create(tenant='chosen', synthetic=True, version=1, units=[SAAS], actor=admin)   # an admin saved it
        BusinessUnitSetting.objects.create(tenant='edited', synthetic=True, version=1, units=[SAAS])
        BusinessUnitSetting.objects.create(tenant='edited', synthetic=True, version=2, units=[SAAS, {'name': 'Studio', 'line': None}],
                                           actor=admin)
        import_module('apps.finance.migrations.0104_business_units_psl_four').seed(apps, None)
        rows = {(r.tenant, r.version): (r.units, r.actor_id) for r in BusinessUnitSetting.objects.all()}
        self.assertEqual(rows[('seeded', 2)], (FOUR, None))
        self.assertNotIn(('chosen', 2), rows)
        self.assertNotIn(('edited', 3), rows)
        self.assertEqual(FOUR, domain.DEFAULT_UNITS)
