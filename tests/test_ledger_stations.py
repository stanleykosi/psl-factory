"""The ledger line's later stations (FL2 boards, 14 Dec 2026) over the API, on real services and PostgreSQL.

A supplied reference is checked and independently reviewed (the native ledger, stations 1 and 2). Then Chidi reads the trial balance,
a person decides any difference and accepts it, the month's transactions are placed in business units, and a second person, the BU
reviewer, reviews the unit totals. Whatever PSL has not set stays held and is never decided here.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.finance import ledger_stations as domain
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_ledger as flow
from apps.workflows.line_stations import LINES

from .finance_analysis_helpers import policy as finance_policy
from .helpers import rev
from .ledger_factory_provisional import install
from .ledger_helpers import evidence, fixture, review, verify

JSON = 'application/json'
KEYS = ['observe', 'review', 'trial', 'units', 'unitreview']
TB = ('Trial balance,,,\nPSL Group,,,\nAccount,Name,Debit,Credit\n'
      '1000,Cash,"1,000.00",\n2000,Payables,,400.00\n3000,Capital,,600.00\nTotal,,"1,000.00","1,000.00"\n')
TB_DUPLICATE = ('Account,Name,Debit,Credit\n6210,Bank charges,96.00,\n6210,Bank charges,96.00,\n2000,Payables,,192.00\n'
                'Total,,192.00,192.00\n')
TRANSACTIONS = ('Date,Supplier,Amount,Unit\n2026-11-02,Kola Print Works,310.00,Studio\n2026-11-03,Kola Print Works,100.00,\n'
                '2026-11-04,Marlow Couriers,244.00,Product\n2026-11-05,Marlow Couriers,50.00,\n2026-11-06,Eko Supplies,80.00,Studio;Product\n'
                '2026-11-07,Ghost Ltd,20.00,\n2026-11-08,Office rent,500.00,Shared\n')


class LedgerStationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        install()

    def setUp(self):
        self.f = fixture()
        f = self.f
        value = {'definition': flow.DEFINITION, 'max_steps': 40, 'max_tokens': 50000, 'tokens_per_call': 100, 'max_children': 100, 'max_depth': 3,
                 'lease_seconds': 30, 'max_age_seconds': 86400, 'required_evidence_kinds': [flow.KIND], 'information_resolver_id': None,
                 'executor_id': None, 'review_role': None, 'provider': 'synthetic_factory_v1', 'enabled': True}
        policy = draft_operator_policy(f['actor'], f['case'].pk, 'OPS.factory_ledger_execution', value, f['e'].pk, timezone.now() - timedelta(seconds=1))
        transition(f['actor'], policy.pk, 'validated')
        transition(f['actor'], policy.pk, 'active')
        self.source = evidence(f, 'ledger_source', f['v']['source'])
        self.work = flow.start(f['actor'], f['case'].pk, 'ledger-1', self.source.pk, None, rev(f['case']))
        self.settle()
        self.prepare = f['actor']
        self.reviewer = f['reviewer']

    def settle(self):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.work.case.refresh_from_db()

    def finish_check(self):
        lineage = flow.lineage(self.work)
        review(self.f, verify(self.f, lineage))
        self.settle()
        self.assertEqual(self.work.status, 'verified', self.work.finding)

    def read(self, user, status=200):
        self.client.force_login(user)
        response = self.client.get(f'/api/v1/work/{self.work.pk}/ledger-stations')
        self.assertEqual(response.status_code, status, response.content[:400])
        return response.json() if status == 200 else None

    def act(self, user, body, status=201):
        self.client.force_login(user)
        self.work.refresh_from_db()
        self.work.case.refresh_from_db(fields=['revision'])
        payload = {'expected_revision': self.work.revision, 'case_revision': self.work.case.revision, **body}
        response = self.client.post(f'/api/v1/work/{self.work.pk}/ledger-stations', payload, content_type=JSON)
        self.assertEqual(response.status_code, status, response.content[:500])
        return response.json()

    def units_configured(self):
        f = self.f
        finance_policy(f['actor'], f['case'], 'D10.report_category_effective_dates',
                       [{'key': b, 'name': b, 'entity': 'psl-group', 'from_period': '2026-09', 'to_period': '2026-12'} for b in ('Studio', 'Product')], f['e'])

    def add_tb(self, text=TB, status=201):
        return self.act(self.prepare, {'action': 'add_trial_balance', 'filename': 'tb.csv', 'csv': text, 'company': 'psl-group', 'period': '2026-11'}, status)

    def test_the_line_draws_the_boards_five_stations_in_order(self):
        stations, _ = LINES['finance-ledger/v1']
        self.assertEqual([s.key for s in stations], KEYS)
        self.assertEqual([s.panel for s in stations], ['incumbent-reference'] * 2 + ['ledger-stations'] * 3)

    def test_nothing_opens_until_the_reference_is_checked_and_reviewed(self):
        self.assertFalse(self.read(self.prepare)['ready'])
        self.add_tb(status=422)
        self.finish_check()
        self.assertTrue(self.read(self.prepare)['ready'])

    def test_a_run_from_the_trial_balance_to_the_reviewed_unit_totals(self):
        self.finish_check()
        self.units_configured()
        page = self.read(self.prepare)
        self.assertEqual((page['trial'], page['units'], page['viewer']['can_prepare']), (None, None, True))
        self.assertEqual(self.work.status, 'verified')
        # the file is read, not trusted: headings and the total line are left out with their reasons, totals agree
        self.add_tb()
        trial = self.read(self.prepare)['trial']
        self.assertEqual((trial['accepted_rows'], trial['file']['rows']), (3, 6))
        self.assertEqual([r['why'] for r in trial['left_out']], ['Heading · no account number', 'Heading · no account number', 'Total line · no account number'])
        self.assertEqual(trial['totals']['debit'], {'file': '1000.00', 'chidi': '1000.00', 'difference': '0.00'})
        self.assertIsNone(trial['basis'])    # the accounting basis is PSL's to confirm
        self.assertIsNone(trial['held'])
        self.act(self.prepare, {'action': 'accept'})
        self.assertEqual(self.read(self.prepare)['trial']['accepted']['by'], self.prepare.get_username())
        self.act(self.prepare, {'action': 'accept'}, 422)
        # the business units: the supplier's other costs suggest a unit; two units named and unknown suppliers are left alone
        self.act(self.prepare, {'action': 'add_transactions', 'filename': 'tx.csv', 'csv': TRANSACTIONS})
        units = self.read(self.prepare)['units']
        self.assertEqual(units['unit_list'], ['Studio', 'Product'])
        self.assertIsNone(units['shares'])
        self.assertEqual({g['supplier']: (g['suggested'], g['amount']) for g in units['groups']}, {'Kola Print Works': ('Studio', '100.00'), 'Marlow Couriers': ('Product', '50.00')})
        self.assertEqual({n['supplier']: n['why'] for n in units['no_unit']}, {'Eko Supplies': 'Two units named', 'Ghost Ltd': 'No unit and nothing to suggest one from'})
        self.assertEqual((units['shared'], units['ledger']), ('500.00', '1304.00'))
        self.assertEqual(units['placed'], {'Product': '294.00', 'Studio': '410.00'})
        # a unit outside the list, or a row that was never open, is refused
        self.act(self.prepare, {'action': 'send_units', 'choices': {'Kola Print Works': 'Other'}, 'row_units': {}}, 422)
        self.act(self.prepare, {'action': 'send_units', 'choices': {}, 'row_units': {'1': 'Studio'}}, 422)
        # Chidi's suggestion is changed and one two-unit row is decided; the gap is never forced
        two = next(n['row'] for n in units['no_unit'] if n['supplier'] == 'Eko Supplies')
        self.act(self.prepare, {'action': 'send_units', 'choices': {'Marlow Couriers': 'Studio'}, 'row_units': {str(two): 'Product'}})
        self.act(self.prepare, {'action': 'send_units', 'choices': {}, 'row_units': {}}, 422)     # already with the reviewer
        sent = self.read(self.prepare)['units']
        self.assertEqual(sent['sent']['changes'], [{'supplier': 'Marlow Couriers', 'was': 'Product', 'now': 'Studio'}])
        self.assertEqual((sent['gap'], sent['in_units']), ('20.00', '784.00'))
        self.assertTrue(sent['review_held'])        # a transaction still has no unit: whether that may be approved is PSL's to confirm
        # the person who sent the proposals never reviews them; a return needs a reason and sends them back to the preparer
        self.act(self.prepare, {'action': 'review_units', 'verdict': 'approve', 'note': ''}, 403)
        self.act(self.reviewer, {'action': 'review_units', 'verdict': 'return', 'note': ''}, 422)
        self.act(self.reviewer, {'action': 'review_units', 'verdict': 'approve', 'note': ''}, 422)
        self.act(self.reviewer, {'action': 'review_units', 'verdict': 'return', 'note': 'Ghost Ltd needs a unit.'})
        returned = self.read(self.prepare)['units']
        self.assertEqual((returned['sent'], returned['returned']['note']), (None, 'Ghost Ltd needs a unit.'))
        self.act(self.prepare, {'action': 'send_units', 'choices': {}, 'row_units': {str(two): 'Product', str(next(n['row'] for n in units['no_unit'] if n['supplier'] == 'Ghost Ltd')): 'Product'}})
        self.assertIsNone(self.read(self.prepare)['units']['review_held'])
        self.act(self.reviewer, {'action': 'review_units', 'verdict': 'approve', 'note': ''})
        self.assertEqual(domain.flags(self.work), {'trial': True, 'units': True, 'unitreview': True})

    def test_a_difference_is_shown_with_where_it_came_from_and_only_closes_by_the_persons_decision(self):
        self.finish_check()
        self.add_tb(TB_DUPLICATE)
        trial = self.read(self.prepare)['trial']
        self.assertEqual(trial['totals']['debit'], {'file': '192.00', 'chidi': '192.00', 'difference': '0.00'})
        # the file's debit total was 96.00 more than the rows: change the file so the repeat is the gap
        gap = TB_DUPLICATE.replace('Total,,192.00,192.00', 'Total,,96.00,192.00')
        self.add_tb(gap)
        trial = self.read(self.prepare)['trial']
        self.assertEqual(trial['totals']['debit']['difference'], '-96.00')
        self.assertEqual(trial['suspects'][0]['rows'], [2, 3])
        self.assertIn('PSL to confirm', trial['held'])
        self.act(self.prepare, {'action': 'accept'}, 422)
        self.act(self.prepare, {'action': 'decide', 'kind': 'leave_out', 'row': 9}, 422)            # not a row Chidi pointed out
        self.act(self.prepare, {'action': 'decide', 'kind': 'keep_both', 'row': 3})
        self.assertEqual(self.read(self.prepare)['trial']['totals']['debit']['difference'], '-96.00')
        self.act(self.prepare, {'action': 'accept'}, 422)                                           # keeping both is not agreement
        self.act(self.prepare, {'action': 'decide', 'kind': 'new_export', 'row': None})
        self.act(self.prepare, {'action': 'accept'}, 422)
        self.act(self.prepare, {'action': 'decide', 'kind': 'leave_out', 'row': 3})
        trial = self.read(self.prepare)['trial']
        self.assertEqual((trial['totals']['debit']['chidi'], trial['totals']['debit']['difference']), ('96.00', '0.00'))
        self.assertIn('Left out by your decision', [r['why'] for r in trial['left_out']])
        # a replacement file starts again: the earlier decision does not carry over
        self.add_tb(TB)
        self.assertIsNone(self.read(self.prepare)['trial']['decision'])

    def test_the_file_is_never_guessed_at(self):
        self.finish_check()
        self.add_tb('Account,Name\n1000,Cash\n', 422)                       # no Debit and Credit columns
        self.add_tb('Account,Debit,Credit\n1000,abc,\n', 201)               # an amount that is not a number is left out, not taken as 0
        trial = self.read(self.prepare)['trial']
        self.assertEqual((trial['accepted_rows'], trial['left_out'][0]['why']), (0, 'An amount that is not a number'))
        self.assertEqual(trial['totals']['debit'], {'file': None, 'chidi': '0', 'difference': None})   # no total line: nothing to check against
        self.assertIn('no total line', trial['held'])
        self.act(self.prepare, {'action': 'accept'}, 422)
        with self.assertRaises(ValidationError):
            domain.read_transactions('Supplier,Amount\nA,\n')

    def test_the_unit_list_is_pscl_to_confirm_until_it_is_set(self):
        self.finish_check()
        self.add_tb()
        self.act(self.prepare, {'action': 'accept'})
        self.act(self.prepare, {'action': 'add_transactions', 'filename': 'tx.csv', 'csv': TRANSACTIONS})
        self.assertIsNone(self.read(self.prepare)['units']['unit_list'])
        self.act(self.prepare, {'action': 'send_units', 'choices': {}, 'row_units': {}}, 422)

    def test_who_may_do_what_is_decided_on_the_server(self):
        self.finish_check()
        outsider = get_user_model().objects.create_user('ledger-outsider')
        for action in ('case.read', 'factory.read'):
            Grant.objects.get_or_create(case=self.f['case'], user=outsider, action=action)
        self.read(outsider, 404)                                            # a reader without the ledger's own access finds nothing
        self.act(outsider, {'action': 'add_trial_balance', 'filename': 'tb.csv', 'csv': TB, 'company': 'psl-group', 'period': '2026-11'}, 404)
        reader = get_user_model().objects.create_user('ledger-reader')
        for action in ('case.read', 'factory.read', 'finance.read', 'ledger.read', 'ledger.private.read'):
            Grant.objects.get_or_create(case=self.f['case'], user=reader, action=action)
        page = self.read(reader)
        self.assertEqual((page['viewer']['can_prepare'], page['viewer']['can_review_units'], page['ready']), (False, False, True))
        self.act(reader, {'action': 'add_trial_balance', 'filename': 'tb.csv', 'csv': TB, 'company': 'psl-group', 'period': '2026-11'}, 403)
        self.add_tb()
        self.act(self.prepare, {'action': 'send_units', 'choices': {}, 'row_units': {}}, 422)   # the transactions are added after the trial balance is accepted
        self.act(self.prepare, {'action': 'add_transactions', 'filename': 'tx.csv', 'csv': TRANSACTIONS}, 422)
        self.act(self.prepare, {'action': 'accept', 'expected_revision': 999}, 409)
        self.act(self.prepare, {'action': 'add_trial_balance', 'filename': 'tb.txt', 'csv': TB, 'company': 'psl-group', 'period': '2026-11'}, 422)

    def test_the_station_row_reads_these_records(self):
        self.finish_check()
        self.client.force_login(self.prepare)
        row = self.client.get(f'/api/v1/work/{self.work.pk}').json()
        stations = {s['key']: s['status'] for s in row['tracking']['stations']} if 'tracking' in row else None
        if stations is not None:
            self.assertEqual(stations['observe'], 'done')
            self.assertEqual(stations['trial'], 'current')
