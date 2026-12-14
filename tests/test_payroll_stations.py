"""The payroll line's seven stations (FL6 Payroll costs boards, 14 Dec 2026) over the API, on real services and PostgreSQL.

Intake (two provider files and an HR staff list) → Chidi's combine, match and totals → the preparer's hand-ons → the payroll
reviewer's approvals (and a return, and its rework) → publication → each recipient's receipt → the Finance Lead's BU and other staff costs.
The restricted view is checked on the server: a reader the payroll visibility setting does not admit gets counts and row numbers only,
and is refused every decision.
"""
import json
from copy import deepcopy
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.finance.payroll_models import PayrollReview
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_payroll as domain, finance_station_records as records
from apps.workflows.line_stations import LINES, progress
from tests.helpers import rev
from tests.payroll_helpers import capture, fixture

JSON = 'application/json'
KEYS = ['combine', 'match', 'match_review', 'totals_review', 'publish', 'bu_costs', 'other_costs']


def configured(*, held=False):
    f = fixture(preparer_receipt=True)
    value = json.loads(Path('fixtures/factory-payroll.json').read_text())
    value.pop('classification')
    policy = draft_operator_policy(f['owner'], f['case'].pk, 'OPS.factory_payroll_execution', value, f['e']['policy_decision'].pk, timezone.now())
    transition(f['owner'], policy.pk, 'validated')
    transition(f['owner'], policy.pk, 'active')
    Grant.objects.get_or_create(case=f['case'], user=f['manager'], action='factory.read')
    if held:
        rows = deepcopy(f['config']['exports'][1]['rows'])
        rows[0]['amount'] = None
        f['inputs'][1] = capture(f, 1, 'held-pay-item', rows=rows, control_total=None)
    f['selection'] = {'input_ids': [row.pk for row in f['inputs']], 'hr_snapshot_id': f['hr'].pk}
    f['work'] = domain.start(f['preparer'], f['case'].pk, 'PAYROLL-STATIONS', f['request'].pk, f['selection'], 'SAMPLE payroll stations', rev(f['case']))
    lead = get_user_model().objects.create_user('payroll-finance-lead')
    for action in ('case.read', 'payroll.read', 'factory.read', 'finance.review', 'evidence.add'):
        Grant.objects.get_or_create(case=f['case'], user=lead, action=action)
    f['lead'] = lead
    return f


class PayrollStationTests(TestCase):
    def read(self, user, work, status=200):
        self.client.force_login(user)
        response = self.client.get(f'/api/v1/work/{work.pk}/payroll-stations')
        self.assertEqual(response.status_code, status, response.content[:400])
        return response.json() if status == 200 else None

    def act(self, user, work, body, status=200):
        self.client.force_login(user)
        work.refresh_from_db()
        work.case.refresh_from_db(fields=['revision'])
        payload = {'expected_revision': work.revision, 'case_revision': work.case.revision, **body}
        response = self.client.post(f'/api/v1/work/{work.pk}/payroll-stations', payload, content_type=JSON)
        self.assertEqual(response.status_code, status, response.content[:500])
        return response.json()

    def settle(self, work):
        factory.run_until_wait(work.pk)
        work.refresh_from_db()

    def test_the_preparer_can_remind_the_reviewer_who_then_sees_one_alert(self):
        from apps.core import alerts
        f = configured()
        work, preparer, reviewer = f['work'], f['preparer'], f['reviewer']
        self.act(f['lead'], work, {'action': 'remind'}, 403)
        self.act(preparer, work, {'action': 'remind'})
        rows = [r for r in alerts.items(reviewer) if r['label'] == 'Payroll costs are waiting for your review']
        self.assertEqual(len(rows), 1)
        self.assertNotIn('E001', json.dumps(rows, default=str))
        self.assertEqual([r for r in alerts.items(preparer) if r['label'].startswith('Payroll costs are waiting')], [])

    def test_the_stations_are_the_boards_seven_in_order(self):
        stations, _ = LINES['finance-payroll/v1']
        self.assertEqual([s.key for s in stations], KEYS)
        self.assertEqual([s.label for s in stations], ['Combine the files', 'Match to HR', 'Review the match', 'Review the totals',
                                                       'Publish the totals', 'BU staff costs', 'Other staff costs'])

    def test_a_run_from_the_files_to_the_recipients_receipts_and_the_finance_leads_costs(self):
        f = configured()
        work, preparer, reviewer, manager, lead = f['work'], f['preparer'], f['reviewer'], f['manager'], f['lead']
        page = self.read(preparer, work)
        self.assertEqual((page['view'], page['stage'], len(page['files'])), ('admitted', 'input_review', 2))
        self.assertTrue(all(file['status'] == 'complete' for file in page['files']))
        # nothing is for the reviewer until the preparer hands the files on
        self.assertFalse(self.read(reviewer, work)['decision']['can_decide'])
        self.act(reviewer, work, {'action': 'decide', 'verdict': 'approve'}, 409)
        self.act(preparer, work, {'action': 'hand_on', 'station': 'combine'})
        decision = self.read(reviewer, work)['decision']
        self.assertEqual((decision['purpose'], decision['can_decide'], len(decision['subjects'])), ('input', True, 2))
        self.act(reviewer, work, {'action': 'decide', 'verdict': 'approve'})
        self.settle(work)
        sheet = self.read(preparer, work)
        self.assertEqual(sheet['stage'], 'combine_review')
        self.assertEqual((sheet['combined']['people'], sheet['combined']['held']), (2, 0))
        self.act(reviewer, work, {'action': 'decide', 'verdict': 'approve'})
        self.settle(work)
        # Match to HR: the preparer sends the match; the reviewer's decision waits until she has
        match = self.read(preparer, work)
        self.assertEqual((match['stage'], match['match']['matched'], match['match']['held']), ('match_review', 2, 0))
        self.assertIn(self.read(reviewer, work)['decision']['waiting_for'], ['the payroll preparer to send the match'])
        self.act(preparer, work, {'action': 'hand_on', 'station': 'match'})
        self.act(reviewer, work, {'action': 'decide', 'verdict': 'approve'})
        self.settle(work)
        totals = self.read(reviewer, work)
        self.assertEqual(totals['stage'], 'aggregate_review')
        self.assertEqual([u['unit'] for u in totals['totals']['units']], ['BU-A'])
        self.assertEqual(totals['totals']['total'], '250.00')
        self.act(reviewer, work, {'action': 'decide', 'verdict': 'approve'})
        self.settle(work)
        published = self.act(preparer, work, {'action': 'publish'})
        self.assertIn('record_id', published)
        self.settle(work)
        page = self.read(preparer, work)
        self.assertEqual(page['stage'], 'receipt')
        self.assertEqual([(r['name'], r['received']) for r in page['publish']['recipients']], [(manager.username, False)])
        # the recipient sees the published totals and no rows
        theirs = self.read(manager, work)
        self.assertEqual((theirs['view'], theirs['match'], theirs['combined']), ('recipient', None, None))
        self.client.force_login(manager)
        publication = page['publish']['publication_id']
        self.client.post(f'/api/v1/projects/{work.case_id}/payroll/reports/{publication}', {'revision': rev(f['case'])}, content_type=JSON)
        self.settle(work)
        self.assertEqual(work.status, 'verified')
        # the walk: five stations done, the two staff-cost stations are the Finance Lead's
        rows, current = progress(work, {'payroll_stage': 'complete', 'finance_saved': {}})
        self.assertEqual([r['status'] for r in rows], ['done'] * 5 + ['current', 'todo'])
        self.assertEqual(current, 'bu_costs')
        self.act(lead, work, {'action': 'save', 'station': 'other_costs', 'values': {'pool': '6000000'}}, 409)
        self.act(lead, work, {'action': 'save', 'station': 'bu_costs', 'values': {'timing': 'approved_totals'}})
        self.act(lead, work, {'action': 'save', 'station': 'other_costs', 'values': {'pool': '6000000'}})
        self.act(lead, work, {'action': 'save', 'station': 'bu_costs', 'values': {'timing': 'whenever'}}, 422)
        self.act(lead, work, {'action': 'save', 'station': 'other_costs', 'values': {'pool': '-5'}}, 422)
        self.assertEqual(self.read(lead, work)['saved']['other_costs']['values'], {'pool': '6000000'})
        self.assertEqual(records.values_of(records.saved(work, 'bu_costs')), {'timing': 'approved_totals'})

    def test_a_returned_match_goes_back_to_the_preparer_with_the_reason_and_comes_round_again(self):
        f = configured()
        work, preparer, reviewer = f['work'], f['preparer'], f['reviewer']
        self.act(preparer, work, {'action': 'hand_on', 'station': 'combine'})
        for _ in range(2):
            self.act(reviewer, work, {'action': 'decide', 'verdict': 'approve'})
            self.settle(work)
        self.act(preparer, work, {'action': 'hand_on', 'station': 'match'})
        self.act(reviewer, work, {'action': 'decide', 'verdict': 'return'}, 422)   # a return needs its reason
        self.act(reviewer, work, {'action': 'decide', 'verdict': 'return', 'note': 'Please check row 1.'})
        page = self.read(preparer, work)
        self.assertEqual(page['stage'], 'match_review')
        self.assertEqual([(r['purpose'], r['verdict'], r['note']) for r in page['reviews'] if r['verdict'] == 'return'],
                         [('match', 'return', 'Please check row 1.')])
        # the earlier hand-on no longer stands: the preparer's station is open again, and the reviewer waits
        self.assertFalse(page['decision']['can_decide'])
        self.assertEqual(PayrollReview.objects.filter(verdict='return').count(), 1)
        self.act(preparer, work, {'action': 'hand_on', 'station': 'match'})
        self.assertTrue(self.read(reviewer, work)['decision']['can_decide'])

    def test_a_reader_the_visibility_setting_does_not_admit_sees_counts_and_row_numbers_only(self):
        f = configured(held=True)
        work, preparer, lead = f['work'], f['preparer'], f['lead']
        self.settle(work)
        admitted = self.read(preparer, work)
        self.assertEqual(admitted['view'], 'admitted')
        self.assertIn('held', [f['status'] for f in admitted['files']])
        restricted = self.read(lead, work)
        self.assertEqual((restricted['view'], restricted['viewer']['admitted']), ('restricted', False))
        text = json.dumps(restricted)
        for private in ('E001', 'E002', 'employee', '"amount"'):
            self.assertNotIn(private, text)
        self.assertIsNone(restricted['totals'])
        # held rows come as numbers; an admitted reader also gets the staff number
        sheet_held = (admitted['combined'] or {}).get('held_rows', [])
        for row in (restricted['combined'] or {}).get('held_rows', []):
            self.assertIsNone(row['staff'])
            self.assertIsInstance(row['row'], int)
        self.assertTrue(all(row['staff'] for row in sheet_held))
        # every decision is refused to them, whoever they are
        for body in ({'action': 'decide', 'verdict': 'approve'}, {'action': 'hand_on', 'station': 'combine'}, {'action': 'publish'}):
            self.act(lead, work, body, 403)

    def test_someone_without_payroll_access_cannot_open_the_page(self):
        f = configured()
        outsider = get_user_model().objects.create_user('payroll-outsider')
        self.read(outsider, f['work'], 404)
