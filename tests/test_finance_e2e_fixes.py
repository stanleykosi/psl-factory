"""15 Dec 2026 end-to-end test of FL4 Fixed assets and FL5 Schedules: findings 13 to 18, each with a test, and a return, redo and approve
journey for both lines through the real services and the HTTP reads a person's page uses (only external providers sit outside)."""
import copy

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.finance import ppe, ppe_dates
from apps.identity.models import Grant
from apps.workflows import factory, factory_ppe as ppe_flow, factory_schedules as schedules_flow
from tests import current_factory_checks as api
from tests.helpers import rev
from tests.ppe_helpers import capture, prepare, review as ppe_review
from tests.schedule_helpers import evidence, review as schedule_review, row
from tests.test_factory_ppe import FactoryPPETests
from tests.test_factory_schedules import FactorySchedulesTests


class PPEFindings(TestCase):
    def setUp(self):
        base = FactoryPPETests()
        base.setUp()
        self.f = base.f

    def start(self, ledger=True):
        f = self.f
        self.work = ppe_flow.start(f['actor'], f['case'].pk, 'PPE-E2E', f['register'].pk, None, f['parent'].pk if ledger else None, 'factory-assets', rev(f['case']))
        return self.advance()

    def advance(self):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        return self.work

    def corrected_register(self):
        f = self.f
        body = copy.deepcopy(f['ppe']['body'])
        body['opening_evidence_id'] = evidence(f, 'ppe_opening', 'Synthetic corrected opening reference').pk
        register = capture(f, body)
        ppe_review(f, register, 'register')
        return register

    def test_14_an_asset_with_no_in_service_date_has_no_charge_and_says_why(self):
        f = self.f
        register = capture(f, reference='asset-register-undated', undated=True)
        ppe_review(f, register, 'register')
        held = prepare(f, register, reference='ppe-undated')
        asset = held.result['rows'][0]
        self.assertIn('in_service_date_unknown', asset['findings'])
        self.assertIsNone(asset['charge'])
        self.assertIsNone(asset['book_value'])
        self.assertEqual(held.result['status'], 'held')
        words = ' '.join(ppe_dates.hold_words(held.result))
        self.assertIn('no in-service date', words)
        self.assertNotIn('_', words)
        # a date the person records is what releases the charge: the same register with the date given is charged
        dated = prepare(f, f['register'], reference='ppe-dated')
        self.assertEqual((dated.result['status'], dated.result['rows'][0]['charge']), ('ready', '100.00'))

    def test_15_review_with_the_wrong_evidence_names_what_is_missing(self):
        f = self.f
        schedule = prepare(f, f['register'])
        for purpose, target, wanted in (('schedule', schedule, 'Finance review record'), ('register', f['register'], 'Finance review record')):
            with self.subTest(purpose=purpose), self.assertRaises(ValidationError) as caught:
                ppe.review(f['reviewer'], f['case'].pk, target.pk, purpose, 'approve', f['e']['ppe_opening'].pk, 'Wrong kind of evidence', rev(f['case']))
            self.assertIn(wanted, caught.exception.messages[0])
            self.assertNotIn('Evidence must match', caught.exception.messages[0])
        with self.assertRaises(ValidationError) as caught:
            ppe.review(f['reviewer'], f['case'].pk, f['register'].pk, 'basis', 'approve', f['e']['finance_review'].pk, 'Wrong kind', rev(f['case']))
        self.assertIn('date-basis explanation', caught.exception.messages[0])
        with self.assertRaises(ValidationError) as caught:
            ppe.review(f['reviewer'], f['case'].pk, schedule.pk, 'schedule', 'approve', 999999, 'No such evidence', rev(f['case']))
        self.assertIn('Finance review record', caught.exception.messages[0])

    def test_13_return_redo_and_approve_with_the_missing_note_chosen_on_the_station(self):
        f = self.f
        work = self.start()
        original = ppe_flow.schedule(work)
        self.assertEqual(original.result['status'], 'ready')
        ppe_review(f, original, verdict='return')
        self.client.force_login(f['actor'])
        path = f'work/{work.pk}/ppe-stations'
        self.assertEqual(api.read(self, path)['stage'], 'returned')
        # the redo names the corrected register and, as the tester did, no accounting note
        register = self.corrected_register()
        api.correct(self, work, {'register_id': register.pk, 'prior_id': None, 'ledger_id': None}, 'Use the corrected register')
        self.advance()
        held = api.read(self, path)
        self.assertEqual(held['stage'], 'calculation')
        self.assertIn('accounting note', held['hold'])
        self.assertNotIn('ledger_note_required', held['hold'])
        fix = held['correction']
        self.assertEqual((fix['register_id'], fix['prior_id']), (register.pk, None))
        self.assertIn(f['parent'].pk, [note['id'] for note in fix['notes']])
        self.assertTrue(all(note['label'] for note in fix['notes']))
        # the person's control sends exactly the choice the read offered
        api.correct(self, work, {'register_id': fix['register_id'], 'prior_id': fix['prior_id'], 'ledger_id': fix['notes'][0]['id']}, 'Chose the accounting note')
        self.advance()
        successor = ppe_flow.schedule(work)
        self.assertEqual(successor.result['status'], 'ready')
        self.assertNotEqual(successor.pk, original.pk)
        self.assertIsNone(api.read(self, path)['correction'])
        ppe_review(f, successor)
        self.advance()
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertEqual(original.reviews.get().verdict, 'return')

    def test_13_nothing_is_offered_to_a_person_who_may_not_correct(self):
        f = self.f
        self.start(ledger=False)
        self.client.force_login(f['actor'])
        path = f'work/{self.work.pk}/ppe-stations'
        self.assertIsNotNone(api.read(self, path)['correction'])
        Grant.objects.filter(case=f['case'], user=f['actor'], action='factory.manage').update(active=False)
        self.assertIsNone(api.read(self, path)['correction'])


class ScheduleFindings(TestCase):
    def setUp(self):
        self.base = FactorySchedulesTests()
        self.base.setUp()
        self.f = self.base.f
        self.rows = [row(self.f, 'timing', '0')]
        self.base.payload['rows'].extend(self.rows)

    def start(self):
        work = self.base.start()
        self.base.advance()
        self.work = work
        return work

    def resubmit(self, schedule, returned, key, relationship, status=201):
        self.client.force_login(self.f['actor'])
        return api.send(self, f'work/{self.work.pk}/finance-schedule', {
            **api.versions(self.work), 'action': 'resubmit_row', 'schedule_id': schedule.pk, 'return_id': returned.pk,
            'row_key': key, 'relationship': relationship}, status=status)

    def test_16_17_return_redo_and_approve_with_plain_holds_and_the_station_reading_the_same_records(self):
        f = self.f
        work = self.start()
        original = schedules_flow.schedule(work)
        self.assertEqual(original.result['status'], 'ready')
        returned = schedules_flow.review(f['reviewer'], work.pk, work.revision, rev(f['case']), original.pk, 'return', f['e']['finance_review'].pk, 'Check the relationships.')
        # the redo picks the wrong row first, as the tester did: a held schedule with two reasons
        self.resubmit(original, returned, 'a', 'additive')
        self.base.advance()
        held = schedules_flow.schedule(work)
        self.assertEqual(held.result['status'], 'held')
        self.assertEqual(sorted(code.split(':')[0] for code in held.result['findings']), ['child_parent_difference', 'duplicate_unresolved'])
        page = api.read(self, f'work/{work.pk}/finance-schedule')
        self.assertTrue(all(sentence[0].isupper() and '_' not in sentence for sentence in page['result']['held']), page['result']['held'])
        self.assertTrue(any('add up to -400' in sentence and 'parent is -1000' in sentence for sentence in page['result']['held']), page['result']['held'])
        self.assertNotIn('child_parent_difference', page['finding'])
        self.assertNotIn('duplicate_unresolved', page['finding'])
        # the person can still change a row: the held rebuild answers the same return
        self.assertEqual(page['returned']['review_id'], returned.pk)
        # the station reads the same records as the schedule page
        station = api.read(self, f'work/{work.pk}/schedules-stations')
        self.assertEqual(station['kind'], 'income')
        self.assertEqual(station['header']['entity'], held.payload['entity'])
        self.assertTrue(station['header']['period'])
        self.assertEqual([r['key'] for r in station['schedules']], [r['key'] for r in held.payload['rows']])
        self.assertTrue(any('repeat' in need for r in station['schedules'] if r['key'] == 'a' for need in r['needs']))
        self.assertEqual(station['holds'], page['result']['held'])
        # change the zero row to the treatment that was meant, then undo the wrong row: its duplicate check is the one thing left
        self.resubmit(held, returned, 'timing', 'additive')
        self.base.advance()
        again = schedules_flow.schedule(work)
        self.assertEqual(again.result['status'], 'held')
        self.resubmit(again, returned, 'a', 'disaggregation')
        self.base.advance()
        waiting = schedules_flow.schedule(work)
        self.assertEqual(waiting.result['status'], 'held')
        self.assertEqual(waiting.result['findings'], ['duplicate_unresolved:timing'])
        station = api.read(self, f'work/{work.pk}/schedules-stations')
        self.assertEqual(len(station['holds']), 1)
        self.assertIn('Row timing', station['holds'][0])
        api.send(self, f'work/{work.pk}/finance-schedule', {
            **api.versions(work), 'action': 'resolve_duplicates', 'schedule_id': waiting.pk, 'evidence_id': f['e']['finance_review'].pk,
            'decisions': [{'key': 'timing', 'treatment': 'separately_justified'}], 'reason': 'It is a separate item'}, status=201)
        self.base.advance()
        ready = schedules_flow.schedule(work)
        self.assertEqual(ready.result['status'], 'ready')
        self.assertEqual(api.read(self, f'work/{work.pk}/schedules-stations')['holds'], [])
        schedule_review(f, ready)
        self.base.advance()
        self.assertEqual(work.status, 'verified', work.finding)

    def test_16_the_refused_correction_names_the_field(self):
        f = self.f
        work = self.start()
        original = schedules_flow.schedule(work)
        returned = schedules_flow.review(f['reviewer'], work.pk, work.revision, rev(f['case']), original.pk, 'return', f['e']['finance_review'].pk, 'Check it.')
        refused = self.resubmit(original, returned, 'a', 'not-a-treatment', status=422)
        fields = {item['name']: item['message'] for item in refused['fields']}
        self.assertEqual(fields, {'relationship': 'Choose one of the listed options.'})
        missing = api.send(self, f'work/{work.pk}/finance-schedule', {**api.versions(work), 'action': 'resubmit_row', 'schedule_id': original.pk,
                                                                     'row_key': 'a', 'relationship': 'additive'}, status=422)
        self.assertEqual([item['name'] for item in missing['fields']], ['return_id'])

    def test_18_who_to_ask_lists_only_people_holding_a_schedules_role(self):
        f = self.f
        work = self.start()
        users = get_user_model().objects
        owner = users.create_user('schedule-owner-person', first_name='Schedule', last_name='Owner')
        system = users.create_user('leadership-report-inbox', first_name='Leadership report inbox (automated)')
        for user, actions in ((owner, ('case.read', 'schedules.read')), (system, ('case.read', 'leadership.report', 'finance.read'))):
            Grant.objects.bulk_create([Grant(case=f['case'], user=user, action=action) for action in actions])
        self.client.force_login(f['actor'])
        listed = [p['id'] for p in api.read(self, f'work/{work.pk}/schedules-stations')['people']]
        self.assertIn(owner.pk, listed)
        self.assertIn(f['actor'].pk, listed)
        self.assertNotIn(system.pk, listed)
