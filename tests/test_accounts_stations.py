"""FL3 management accounts stations: what a person records at each station, who may, and the publish decision the factory waits for."""
from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.finance.models import AccountsStationRecord, FinanceBudget
from apps.workflows import factory, factory_accounting as accounting
from apps.workflows.models import FactoryWork, HumanTask
from tests.factory_accounting_helpers import configured
from tests.finance_analysis_helpers import METRICS, fixture

BUDGET = ('entity,period,scope,bu,metric,amount,currency,unit\n'
          'synthetic-company,2026-10,company,,revenue,1200,NGN,major_currency\n'
          'synthetic-company,2026-10,company,,direct_cost,150,NGN,major_currency\n')


class StationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        a, c, e, values, configs, source, template, recipient = fixture(username='synthetic-accounts-stations', recipient_username='synthetic-accounts-stations-reader')
        cls.a, cls.c, cls.e = a, c, e
        cls.work = configured(a, c, e, source, template, METRICS)['work']
        factory.run_until_wait(cls.work.pk)
        cls.work.refresh_from_db()

    def setUp(self):
        self.url = f'/api/v1/work/{self.work.pk}/accounts-stations'
        self.client.force_login(self.a)

    def read(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def post(self, action, status=201, **body):
        # a refusal of the person's input answers 422; a page that went stale answers 409 or 422
        stations = self.read()
        station = action.removeprefix('save_')
        version = (stations['records'].get(station if action != 'send_for_review' else 'lineup') or {'version': 0})['version']
        if action == 'publish':
            version = (stations['records']['publish'] or {'version': 0})['version']
        payload = {'action': action, 'expected_revision': stations['work_revision'], 'expected_version': version, **body}
        response = self.client.post(self.url, payload, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_the_line_from_chidis_work_through_review_to_publish(self):
        first = self.read()
        self.assertFalse(first['worked'])
        self.assertEqual({n['name']: n['total'] for n in first['notes']}['revenue'], '-1000')
        self.assertEqual(first['unmatched'], [])
        # a station is saved only after the accounts are sent for review
        self.post('save_notes', 422)
        # the choices must be exactly the accounts with no report line
        self.post('send_for_review', 422, choices=[{'account': 'Nothing here', 'report_line': None}])
        self.post('send_for_review', 201, choices=[])
        self.assertEqual(AccountsStationRecord.objects.filter(work=self.work, station='lineup', actor=self.a).count(), 1)
        self.assertTrue(self.read()['worked'])
        # a stale page is refused
        stale = self.client.post(self.url, {'action': 'save_notes', 'expected_revision': 1, 'expected_version': 3}, content_type='application/json')
        self.assertGreaterEqual(stale.status_code, 400)

        # adjustments: the set the work already has; movements keep an unknown change blank
        self.post('save_adjustments', adjustment_ids=[], movements=[{'label': 'Legal fees', 'change': None, 'reason': ''}])
        self.assertIsNone(self.read()['records']['adjustments']['data']['movements'][0]['change'])
        self.post('save_adjustments', 422, adjustment_ids=[999999])

        # notes come from the mapping, never from the page
        self.post('save_notes', remark='Checked')
        notes = self.read()['records']['notes']['data']
        self.assertEqual({n['name']: n['total'] for n in notes['notes']}['revenue'], '-1000')

        # balance sheet: an unknown line leaves the totals unknown, a known one shows the difference, nothing is forced
        self.post('save_balance', assets=[{'label': 'Cash', 'amount': '500'}, {'label': 'Fixed assets', 'amount': None}],
                  liabilities=[{'label': 'Payables', 'amount': '100'}], equity=[{'label': 'Equity', 'amount': '300'}])
        balance = self.read()['balance']
        self.assertIsNone(balance['assets'])
        self.assertIsNone(balance['difference'])
        self.assertEqual(balance['liabilities_and_equity'], '400')
        self.post('save_balance', assets=[{'label': 'Cash', 'amount': '500'}], liabilities=[{'label': 'Payables', 'amount': '100'}],
                  equity=[{'label': 'Equity', 'amount': '300'}])
        self.assertEqual(self.read()['balance']['difference'], '100')

        # budget: the file and its approval; without an approval it is refused
        self.post('save_budget', 422, reference='BUD-V3', completeness='complete', file_text=BUDGET, approval='')
        self.post('save_budget', reference='BUD-V3', completeness='complete', file_text=BUDGET, approval='Email from the Finance Lead, 3 Nov')
        budget = self.read()['budget']
        rows = {r['line']: r for r in budget['rows']}
        self.assertEqual(rows['revenue']['difference'], '-2200')
        self.assertEqual(FinanceBudget.objects.filter(case=self.c, reference='BUD-V3').count(), 1)

        # income breakdown: a move is inside income; extra income is refused
        rows_in = [{'client': None, 'amount': '420000'}, {'client': 'Kano Agro', 'amount': '25500000'}]
        self.post('save_breakdown', 422, rows=rows_in, moves=[{'to': 'Kano Agro', 'amount': '420000', 'kind': 'addition', 'why': 'x'}])
        self.post('save_breakdown', 422, rows=rows_in, moves=[{'to': 'Kano Agro', 'amount': '500000', 'kind': 'moved', 'why': 'x'}])
        self.post('save_breakdown', rows=rows_in, moves=[{'to': 'Kano Agro', 'amount': '420000', 'kind': 'moved', 'why': 'From the 12 Nov invoices'}])
        breakdown = self.read()['breakdown']
        self.assertEqual({r['client']: r['amount'] for r in breakdown['rows']}, {'Kano Agro': '25920000'})
        self.assertEqual(breakdown['total'], '25920000')

        # a stale station version is refused
        stale = self.client.post(self.url, {'action': 'save_notes', 'expected_revision': self.read()['work_revision'], 'expected_version': 0},
                                 content_type='application/json')
        self.assertGreaterEqual(stale.status_code, 400)

        # publishing waits for the reviews, and the factory waits for the Finance Lead's decision
        self.assertFalse(self.read()['publish_ready'])
        self.post('publish', 422)
        task = HumanTask.objects.get(case=self.c, kind='factory_accounting_review', status='open')
        task = accounting.claim(self.a, task.pk, task.revision)
        accounting.decide(self.a, task.pk, task.revision, 'approve', self.e['finance_review'].pk, 'Synthetic exact output reviewed')
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertNotEqual(self.work.status, 'verified')
        self.assertTrue(self.read()['publish_ready'])
        self.post('publish')
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertEqual(AccountsStationRecord.objects.filter(work=self.work, station='publish').count(), 1)
        self.post('publish', 422)

    def test_only_people_with_the_record_may_read_or_record(self):
        nobody = get_user_model().objects.create_user('synthetic-accounts-stations-nobody')
        self.client.force_login(nobody)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        body = {'action': 'send_for_review', 'expected_revision': 1, 'expected_version': 0, 'choices': []}
        before = FactoryWork.objects.get(pk=self.work.pk).revision
        self.assertIn(self.client.post(self.url, body, content_type='application/json').status_code, (403, 404))
        self.assertFalse(AccountsStationRecord.objects.filter(work=self.work).exists())
        self.assertEqual(FactoryWork.objects.get(pk=self.work.pk).revision, before)

    def test_a_work_not_lined_up_through_the_stations_publishes_as_before(self):
        task = HumanTask.objects.get(case=self.c, kind='factory_accounting_review', status='open')
        task = accounting.claim(self.a, task.pk, task.revision)
        accounting.decide(self.a, task.pk, task.revision, 'approve', self.e['finance_review'].pk, 'Synthetic exact output reviewed')
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
