"""FL4 Fixed assets, FL5 Schedules and FL8 Cash forecast as stations (14 Dec 2026): the stations walk with the real records, each read
puts Chidi's findings beside the person's own recordings, and a recording is checked server-side per record."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_ppe as ppe_flow, finance_station_records as records, line_stations
from apps.workflows.models import FactoryWork

from .helpers import rev
from .ppe_helpers import fixture as ppe_fixture, review as ppe_review


def stations(client, work):
    line = client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']
    return {s['key']: s['status'] for s in line['stations']}, line['current_station'], line['next_step']


class PPEStationsTests(TestCase):
    def setUp(self):
        self.f = f = ppe_fixture()
        value = {'definition': ppe_flow.DEFINITION, 'max_steps': 40, 'max_tokens': 50000, 'tokens_per_call': 100, 'max_children': 100, 'max_depth': 3,
                 'lease_seconds': 30, 'max_age_seconds': 86400, 'required_evidence_kinds': ['ppe_register'], 'information_resolver_id': None,
                 'executor_id': None, 'review_role': None, 'provider': 'synthetic_factory_v1', 'enabled': True}
        p = draft_operator_policy(f['actor'], f['case'].pk, 'OPS.factory_ppe_execution', value, f['e']['policy_decision'].pk, timezone.now() - timedelta(seconds=1))
        transition(f['actor'], p.pk, 'validated')
        transition(f['actor'], p.pk, 'active')
        ppe_review(f, f['register'], 'register', 'revoke')
        self.work = ppe_flow.start(f['actor'], f['case'].pk, 'PPE-1', f['register'].pk, None, f['parent'].pk, 'factory-assets', rev(f['case']))

    def advance(self):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()

    def url(self, tail=''):
        return f'/api/v1/work/{self.work.pk}/{tail}'

    def test_the_five_stations_walk_from_the_register_check_to_reviewed(self):
        f, client = self.f, self.client
        client.force_login(f['actor'])
        self.advance()
        walk, current, step = stations(client, self.work)
        self.assertEqual(list(walk), ['register', 'review_register', 'prepare', 'review', 'verify'])
        self.assertEqual(current, 'register')
        self.assertTrue(step['for_you'])
        read = client.get(self.url('ppe-stations')).json()
        self.assertTrue(read['investigated'])
        self.assertIsNone(read['sent'])
        self.assertEqual(read['stage'], 'source_review')
        self.assertTrue(read['can_record'])
        self.assertEqual(read['register']['assets'], len(f['ppe']['body']['assets']))
        # the person records that they checked the register: station 2 is the reviewer's
        sent = client.post(self.url('station-record'), {'station': 'register', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision']},
                           content_type='application/json')
        self.assertEqual(sent.status_code, 200, sent.content)
        walk, current, _ = stations(client, self.work)
        self.assertEqual((walk['register'], current), ('done', 'review_register'))
        again = client.get(self.url('ppe-stations')).json()
        self.assertEqual(again['sent']['by'], f['actor'].get_full_name() or f['actor'].username)
        # the reviewer approves the register, the factory prepares the schedule, then the schedule is reviewed
        ppe_review(f, f['register'], 'register')
        self.advance()
        walk, current, _ = stations(client, self.work)
        self.assertEqual((walk['review_register'], walk['prepare'], current), ('done', 'done', 'review'))
        schedule = ppe_flow.schedule(self.work)
        ppe_review(f, schedule)
        self.advance()
        walk, current, _ = stations(client, self.work)
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertEqual((current, set(walk.values())), (None, {'done'}))
        done = client.get(self.url('ppe-stations')).json()
        self.assertEqual(done['schedule']['status'], 'ready')
        self.assertEqual(done['register_review']['verdict'], 'approve')
        self.assertEqual(done['schedule_review']['verdict'], 'approve')

    def test_a_recording_needs_the_grant_the_current_revision_and_the_station_before(self):
        f, client = self.f, self.client
        self.advance()
        client.force_login(f['reviewer'])
        read = client.get(self.url('ppe-stations')).json()
        self.assertFalse(read['can_record'])
        body = {'station': 'register', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision']}
        self.assertEqual(client.post(self.url('station-record'), body, content_type='application/json').status_code, 403)
        client.force_login(f['actor'])
        stale = client.post(self.url('station-record'), {**body, 'expected_revision': self.work.revision + 7}, content_type='application/json')
        self.assertIn(stale.status_code, (409, 422))
        for station in ('inputs', 'requests', 'reminder'):
            refused = client.post(self.url('station-record'), {**body, 'station': station}, content_type='application/json')
            self.assertGreaterEqual(refused.status_code, 400, station)
        self.assertFalse(records.records(self.work, 'register').exists())
        self.assertEqual(client.post(self.url('station-record'), {**body, 'payload': {'x': 1}}, content_type='application/json').status_code, 422)
        self.assertEqual(client.post(self.url('station-record'), body, content_type='application/json').status_code, 200)

    def test_a_corrected_intake_clears_the_recording(self):
        f, client = self.f, self.client
        self.advance()
        self.assertIsNone(records.latest(self.work, 'register'))
        records.record(f['actor'], self.work.pk, self.work.revision, rev(f['case']), 'register')
        self.assertIsNotNone(records.latest(self.work, 'register'))
        FactoryWork.objects.filter(pk=self.work.pk).update(source_head=None) if False else None
        other = FactoryWork.objects.get(pk=self.work.pk)
        other.source_head_id = f['e']['ppe_policy'].pk
        self.assertIsNone(records.latest(other, 'register'))
