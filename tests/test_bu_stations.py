"""The business-unit line's eight stations (FL7 Business-unit report boards, 14 Dec 2026) over the API, on real services and PostgreSQL.

Intake (a supplied event source) → the reviewer approves the sources → Chidi calculates → the totals are returned and reworked → approved →
the Finance Lead's year to date and chart → the report's own review → publication → the recipient's receipt. A reader who may not see
private BU figures gets none. Whatever PSL has not set stays a draft and is never decided here.
"""
import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.finance.business_unit_models import BusinessUnitSetting
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_bu as bu
from apps.workflows.line_stations import LINES
from tests import test_bu_comparison as native_fixture
from tests.bu_helpers import source
from tests.helpers import rev

JSON = 'application/json'
KEYS = ['revenue', 'costs', 'totals', 'ytd', 'chart', 'review', 'publish', 'scope']


class BUStationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        native_fixture.BUFinanceComparisonTests.setUpTestData.__func__(cls)
        f = cls.f
        value = json.loads(Path('fixtures/factory-bu.json').read_text())
        value.pop('classification')
        policy = draft_operator_policy(f['preparer'], f['case'].pk, 'OPS.factory_bu_execution', value, f['e']['policy_decision'].pk, timezone.now())
        transition(f['preparer'], policy.pk, 'validated')
        transition(f['preparer'], policy.pk, 'active')
        for user in (f['preparer'], f['manager']):
            Grant.objects.get_or_create(case=f['case'], user=user, action='factory.read')
        outsider = get_user_model().objects.create_user('bu-outsider')
        Grant.objects.get_or_create(case=f['case'], user=outsider, action='case.read')
        Grant.objects.get_or_create(case=f['case'], user=outsider, action='factory.read')
        cls.outsider = outsider

    def start(self):
        f = self.f
        self.source = source(f)
        inputs = {'mode': 'event', 'payroll_id': None, 'source_id': self.source.pk, 'rule_ids': [], 'comparison': f['comparison']}
        self.work = bu.start(f['preparer'], f['case'].pk, 'STATIONS', inputs, 'Selected event source', rev(f['case']))

    def settle(self):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()

    def read(self, user, status=200):
        self.client.force_login(user)
        response = self.client.get(f'/api/v1/work/{self.work.pk}/bu-stations')
        self.assertEqual(response.status_code, status, response.content[:400])
        return response.json() if status == 200 else None

    def act(self, user, body, status=200):
        self.client.force_login(user)
        self.work.refresh_from_db()
        self.work.case.refresh_from_db(fields=['revision'])
        payload = {'expected_revision': self.work.revision, 'case_revision': self.work.case.revision, **body}
        response = self.client.post(f'/api/v1/work/{self.work.pk}/bu-stations', payload, content_type=JSON)
        self.assertEqual(response.status_code, status, response.content[:500])
        return response.json()

    def test_the_stations_are_the_boards_eight_in_order(self):
        stations, _ = LINES['finance-bu/v1']
        self.assertEqual([s.key for s in stations], KEYS)
        self.assertEqual([s.panel for s in stations], ['bu-stations'] * 8)

    def test_the_page_carries_the_business_units_with_saas_connected_and_the_rest_unsplit(self):
        self.start()
        self.settle()
        units = self.read(self.f['preparer'])['business_units']
        # nothing saved: PSL's four report units, SaaS the only one on a line (design engineer, 18 Dec 2026)
        self.assertEqual((units['confirmed'], units['count'], units['connected'], units['shared_split']), (False, 4, 1, None))
        self.assertEqual([(u['name'], u['connected']) for u in units['units']],
                         [('BaaS', False), ('IT Services', False), ('SaaS', True), ('Core Banking', False)])
        # an administrator's second unit with no line has no figure at all
        case = self.f['case']
        BusinessUnitSetting.objects.create(tenant=case.tenant, synthetic=case.synthetic, version=1,
                                           units=[{'name': 'SaaS', 'line': 'pm-projects'}, {'name': 'Studio', 'line': None}])
        units = self.read(self.f['preparer'])['business_units']
        self.assertEqual((units['confirmed'], units['count'], units['connected']), (True, 2, 1))
        studio = units['units'][1]
        self.assertEqual((studio['name'], studio['connected'], studio['revenue'], studio['staff_cost']), ('Studio', False, None, None))

    def test_a_run_from_the_source_to_the_recipients_receipt(self):
        f = self.f
        preparer, manager = f['preparer'], f['manager']
        self.start()
        self.settle()
        page = self.read(preparer)
        self.assertEqual((page['view'], page['stage']), ('full', 'source_review'))
        self.assertEqual((page['sources']['count'], page['sources']['reviewed']), (1, 0))
        self.act(preparer, {'action': 'approve_sources'})
        self.act(preparer, {'action': 'calculate'}) if self.read(preparer)['stage'] == 'calculate' else None
        self.settle()
        page = self.read(preparer)
        self.assertEqual(page['stage'], 'result_review')
        self.assertTrue(page['viewer']['can_see_figures'])
        # one list of units: the setting's. The native name alpha is no unit in it yet, so it is Chidi's "your call", not a second name
        self.assertEqual([(u['unit'], u['amount']) for u in page['result']['units']],
                         [('BaaS', None), ('IT Services', None), ('SaaS', None), ('Core Banking', None)])
        self.assertEqual([u['unit'] for u in page['result']['your_call']], ['alpha'])
        native = page['result']['your_call'][0]['amount']
        case = self.f['case']
        BusinessUnitSetting.objects.create(tenant=case.tenant, synthetic=case.synthetic, version=1, units=[{'name': 'Alpha', 'line': None}])
        page = self.read(preparer)
        self.assertEqual([(u['unit'], u['amount']) for u in page['result']['units']], [('Alpha', native)])
        self.assertEqual(page['result']['your_call'], [])
        # a return needs a reason; the Finance Lead answers it and the totals are reviewed again
        self.act(preparer, {'action': 'decide', 'verdict': 'return', 'note': ''}, 422)
        self.act(preparer, {'action': 'decide', 'verdict': 'return', 'note': 'Check the alpha line.'})
        page = self.read(preparer)
        self.assertEqual(page['returned']['note'], 'Check the alpha line.')
        self.act(preparer, {'action': 'send_back', 'reason': 'Checked and unchanged.'})
        self.settle()
        page = self.read(preparer)
        self.assertEqual((page['stage'], page['returned']), ('result_review', None))
        self.act(preparer, {'action': 'decide', 'verdict': 'approve'})
        self.settle()
        self.assertEqual(self.read(preparer)['stage'], 'publish')
        # the saved stations come in the boards' order, and publication waits for all of them
        self.act(preparer, {'action': 'publish'}, 409)
        self.act(preparer, {'action': 'save', 'station': 'chart', 'values': {'points': ['alpha is the largest unit.']}}, 409)
        self.act(preparer, {'action': 'save', 'station': 'ytd', 'values': {'draft': 'sometimes'}}, 422)
        self.act(preparer, {'action': 'save', 'station': 'ytd', 'values': {'draft': 'held'}})
        self.act(preparer, {'action': 'save', 'station': 'chart', 'values': {'points': []}}, 422)
        self.act(preparer, {'action': 'save', 'station': 'chart', 'values': {'points': ['alpha is the largest unit.']}})
        self.act(preparer, {'action': 'publish'}, 409)
        self.act(manager, {'action': 'review_report', 'verdict': 'approve'}, 403)      # not a BU reviewer
        self.act(preparer, {'action': 'review_report', 'verdict': 'approve'}, 403)     # the chart's own saver never reviews it
        # the policy lets the same person review the totals, but not their own chart: a second reviewer is needed
        reviewer = get_user_model().objects.create_user('bu-report-reviewer')
        for action in ('case.read', 'factory.read', 'bu.read', 'bu.review', 'evidence.add'):
            Grant.objects.get_or_create(case=f['case'], user=reviewer, action=action)
        self.act(reviewer, {'action': 'review_report', 'verdict': 'return', 'note': ''}, 422)
        self.act(reviewer, {'action': 'review_report', 'verdict': 'approve'})
        self.read(manager, 404)                # nothing is published to the recipient yet: the work does not show
        self.act(preparer, {'action': 'publish'})
        self.settle()
        # the named recipient holds the report's own reads and no general factory read: they still open the report and confirm receipt
        Grant.objects.filter(case=f['case'], user=manager, action='factory.read').update(active=False)
        self.assertEqual({a for a in Grant.objects.filter(case=f['case'], user=manager, active=True).values_list('action', flat=True)} & {'factory.read'}, set())
        page = self.read(manager)
        self.assertEqual(page['view'], 'recipient')
        self.act(manager, {'action': 'receive'})
        self.settle()
        self.assertEqual(self.work.status, 'verified')
        # Scope change is never decided here
        saved = self.act(preparer, {'action': 'save', 'station': 'scope', 'values': {'kind': 'business_unit', 'past': 'restate', 'name': 'Gamma'}})
        self.assertIn('record_id', saved)
        self.assertEqual(self.read(preparer)['saved']['scope']['values']['decision'], 'asked')

    def test_a_reader_who_is_not_a_named_source_reader_or_recipient_gets_no_page_and_no_figures(self):
        self.start()
        self.settle()
        self.act(self.f['preparer'], {'action': 'approve_sources'})
        self.settle()
        self.read(self.outsider, 404)          # the BU work is restricted to its named readers: nothing, not even counts
        self.client.force_login(self.outsider)
        response = self.client.get(f'/api/v1/work/{self.work.pk}')
        self.assertNotIn('1000', response.content.decode())

    def test_the_refusal_family(self):
        self.start()
        self.settle()
        for body in ({'action': 'decide', 'verdict': 'approve'}, {'action': 'approve_sources'}, {'action': 'calculate'},
                     {'action': 'save', 'station': 'ytd', 'values': {'draft': 'held'}}, {'action': 'publish'},
                     {'action': 'review_report', 'verdict': 'approve'}, {'action': 'receive'}):
            self.client.force_login(self.outsider)
            payload = {'expected_revision': self.work.revision, 'case_revision': self.work.case.revision, **body}
            response = self.client.post(f'/api/v1/work/{self.work.pk}/bu-stations', payload, content_type=JSON)
            self.assertIn(response.status_code, (403, 404, 409), (body, response.content[:200]))
        stranger = get_user_model().objects.create_user('bu-stranger')
        self.read(stranger, 404)


class OneListTests(TestCase):
    def test_a_name_in_the_map_resolves_to_the_setting_unit_and_totals_show_exactly_one_saas_row(self):
        from types import SimpleNamespace

        from apps.core.factory_api.bu_stations import _one_list

        case = SimpleNamespace(tenant='one-list', synthetic=True)
        native = [{'unit': ' saas ', 'amount': '10.50'}, {'unit': 'SAAS', 'amount': '4.50'}, {'unit': 'Baas', 'amount': '3'},
                  {'unit': 'Studio', 'amount': '2'}]
        units, your_call = _one_list(case, native)
        # the default list is PSL's four units; a native name that is none of them is Finance's call
        self.assertEqual(units, [{'unit': 'BaaS', 'amount': '3'}, {'unit': 'IT Services', 'amount': None}, {'unit': 'SaaS', 'amount': '15.00'},
                                 {'unit': 'Core Banking', 'amount': None}])
        self.assertEqual(your_call, [{'unit': 'Studio', 'amount': '2'}])
        # one unknown part makes the unit unknown; a unit with no native row is unknown, never 0
        unknown = [{'unit': name, 'amount': None} for name in ('BaaS', 'IT Services', 'SaaS', 'Core Banking')]
        self.assertEqual(_one_list(case, [{'unit': 'SaaS', 'amount': None}, {'unit': 'saas', 'amount': '1'}])[0], unknown)
        self.assertEqual(_one_list(case, [])[0], unknown)
