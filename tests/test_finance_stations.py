"""FL4 Fixed assets, FL5 Schedules and FL8 Cash forecast as stations (14 Dec 2026): the stations walk with the real records, each read
puts Chidi's findings beside the person's own recordings, and a recording is checked server-side per record."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_forecast as forecast_flow, factory_ppe as ppe_flow, factory_schedules as schedules_flow, finance_station_records as records, line_stations
from apps.workflows.models import FactoryWork

import copy
import json
from pathlib import Path

from django.contrib.auth import get_user_model

from apps.workflows.factory_forecast_sources import PROTOCOL

from .billing_helpers import evidence as billing_evidence
from .forecast_helpers import fixture as forecast_fixture, publication as forecast_publication, scenario as forecast_scenario
from .helpers import rev
from .schedule_helpers import evidence as schedule_evidence, fixture as schedule_fixture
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
        client.force_login(f['actor'])
        read = client.get(self.url('ppe-stations')).json()
        body = {'station': 'register', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision']}
        Grant.objects.filter(case=f['case'], user=f['actor'], action='ppe.capture').update(active=False)
        self.assertFalse(client.get(self.url('ppe-stations')).json()['can_record'])
        self.assertEqual(client.post(self.url('station-record'), body, content_type='application/json').status_code, 403)
        Grant.objects.filter(case=f['case'], user=f['actor'], action='ppe.capture').update(active=True)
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
        other = FactoryWork.objects.get(pk=self.work.pk)
        other.source_head_id = f['e']['ppe_policy'].pk
        self.assertIsNone(records.latest(other, 'register'))


class ScheduleStationsTests(TestCase):
    def setUp(self):
        self.f = f = schedule_fixture()
        value = {'definition': schedules_flow.DEFINITION, 'max_steps': 40, 'max_tokens': 50000, 'tokens_per_call': 100, 'max_children': 100, 'max_depth': 3,
                 'lease_seconds': 30, 'max_age_seconds': 86400, 'required_evidence_kinds': [schedules_flow.KIND], 'information_resolver_id': None,
                 'executor_id': None, 'review_role': None, 'provider': 'synthetic_factory_v1', 'enabled': True}
        p = draft_operator_policy(f['actor'], f['case'].pk, 'OPS.factory_schedules_execution', value, f['e']['policy_decision'].pk, timezone.now() - timedelta(seconds=1))
        transition(f['actor'], p.pk, 'validated')
        transition(f['actor'], p.pk, 'active')
        source = schedule_evidence(f, 'schedule_inventory', json.dumps(f['values']['inventory']))
        self.work = schedules_flow.start(f['actor'], f['case'].pk, 'SCHEDULES-1', 'inventory', None, source.pk, None, 'factory-schedules', rev(f['case']))
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.client.force_login(f['actor'])

    def url(self, tail):
        return f'/api/v1/work/{self.work.pk}/{tail}'

    def post(self, station, payload=None, **extra):
        read = self.client.get(self.url('schedules-stations')).json()
        body = {'station': station, 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'], **extra}
        if payload is not None:
            body['payload'] = payload
        return self.client.post(self.url('station-record'), body, content_type='application/json')

    def test_the_three_stations_follow_the_inventory_the_requests_and_the_wait(self):
        walk, current, step = stations(self.client, self.work)
        self.assertEqual(list(walk), ['inventory', 'ask', 'wait', 'review', 'verify', 'export'])
        self.assertEqual((current, walk['export']), ('inventory', 'skipped'))
        read = self.client.get(self.url('schedules-stations')).json()
        self.assertEqual(read['kind'], 'inventory')
        keys = [s['key'] for s in read['schedules']]
        self.assertTrue(keys)
        self.assertTrue(read['can_record'])
        self.assertIsNone(read['inventory'])
        self.assertIn(read['monthly_performance']['policy'], ('separate', 'existing_output', 'undecided'))
        self.assertIn(self.f['actor'].pk, [p['id'] for p in read['people']])
        # the requests come after the inventory and the reminder after the requests
        self.assertEqual(self.post('requests', {'requests': [{'schedule': keys[0], 'text': 'Please send it.'}]}).status_code, 422)
        owners = {key: self.f['actor'].pk for key in keys}
        self.assertEqual(self.post('inventory', {'owners': owners, 'monthly_performance': 'separate'}).status_code, 200)
        walk, current, _ = stations(self.client, self.work)
        self.assertEqual((walk['inventory'], current), ('done', 'ask'))
        self.assertEqual(self.post('reminder', {'schedules': [keys[0]]}).status_code, 422)
        self.assertEqual(self.post('requests', {'requests': [{'schedule': keys[0], 'text': '  Please send the evidence.  '}]}).status_code, 200)
        walk, current, _ = stations(self.client, self.work)
        self.assertEqual((walk['ask'], current), ('done', 'wait'))
        read = self.client.get(self.url('schedules-stations')).json()
        asked = [s for s in read['schedules'] if s['request']]
        self.assertEqual([(s['key'], s['request']) for s in asked], [(keys[0], 'Please send the evidence.')])
        self.assertEqual(read['monthly_performance']['recorded'], 'separate')
        self.assertEqual(self.post('reminder', {'schedules': [keys[0]]}).status_code, 200)
        self.assertTrue(next(s for s in self.client.get(self.url('schedules-stations')).json()['schedules'] if s['key'] == keys[0])['reminded'])

    def test_what_the_inventory_may_record_is_refused_outside_its_family(self):
        read = self.client.get(self.url('schedules-stations')).json()
        key = read['schedules'][0]['key']
        outsider = get_user_model().objects.create_user('outsider', password='x')
        refusals = [
            {'owners': {'No such schedule': self.f['actor'].pk}},          # not in the inventory
            {'owners': {key: outsider.pk}},                                 # not on the case
            {'owners': {key: 0}},
            {'owners': {key: self.f['actor'].pk}, 'monthly_performance': 'with_accounts'},
            {'owners': {key: self.f['actor'].pk}, 'monthly_performance': ''},
            {'owners': [key]},
            {'owners': {}, 'extra': 1},
        ]
        for payload in refusals:
            with self.subTest(payload=payload):
                self.assertEqual(self.post('inventory', payload).status_code, 422)
        self.assertFalse(records.records(self.work, 'inventory').exists())
        self.assertEqual(self.post('inventory', {'owners': {key: self.f['actor'].pk}}).status_code, 200)
        for text in ('', '   ', 'x' * 1001):
            with self.subTest(text=len(text)):
                self.assertEqual(self.post('requests', {'requests': [{'schedule': key, 'text': text}]}).status_code, 422)
        self.assertEqual(self.post('requests', {'requests': [{'schedule': key, 'text': 'a'}, {'schedule': key, 'text': 'b'}]}).status_code, 422)   # twice
        self.assertEqual(self.post('requests', {'requests': []}).status_code, 422)
        self.assertEqual(self.post('register').status_code, 422)             # not this line's station
        self.assertEqual(self.post('inputs').status_code, 422)

    def test_only_a_person_with_the_grant_records_and_a_stale_page_is_refused(self):
        read = self.client.get(self.url('schedules-stations')).json()
        stale = self.client.post(self.url('station-record'), {'station': 'inventory', 'expected_revision': read['expected_revision'] + 5, 'case_revision': read['case_revision'], 'payload': {'owners': {}}}, content_type='application/json')
        self.assertIn(stale.status_code, (409, 422))
        Grant.objects.filter(case=self.f['case'], user=self.f['actor'], action='schedules.prepare').update(active=False)
        self.assertFalse(self.client.get(self.url('schedules-stations')).json()['can_record'])
        self.assertEqual(self.post('inventory', {'owners': {}}).status_code, 403)
        self.assertFalse(records.records(self.work, 'inventory').exists())


class ForecastStationsTests(TestCase):
    def setUp(self):
        self.actor, self.case, self.method = forecast_fixture()
        self.scenario = forecast_scenario(self.actor, self.case)
        self.template, self.reader = forecast_publication(self.actor, self.case)
        p = self.scenario.payload
        selected = {'protocol': PROTOCOL, 'scenario_id': self.scenario.pk, 'as_of': p['as_of'], 'months': p['months'],
                    'source_ids': sorted({self.scenario.evidence_id} | {i['evidence_id'] for i in p['items'] + p['openings']}),
                    'template_id': self.template.pk, 'audience': 'management'}
        proof = billing_evidence(self.actor, self.case, 'policy_decision', 'Synthetic scoped forecast factory preparation and delivery')
        value = json.loads(Path('fixtures/factory-forecast.json').read_text())
        value.pop('classification')
        value.update(preparer_id=self.actor.pk, executor_id=self.actor.pk)
        profile = draft_operator_policy(self.actor, self.case.pk, 'OPS.factory_forecast_execution', value, proof.pk, timezone.now())
        transition(self.actor, profile.pk, 'validated')
        transition(self.actor, profile.pk, 'active')
        self.work = forecast_flow.start(self.actor, self.case.pk, 'FORECAST-1', selected, 'Reviewed cash forecast', rev(self.case))
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.client.force_login(self.actor)

    def url(self, tail):
        return f'/api/v1/work/{self.work.pk}/{tail}'

    def post(self, station, **extra):
        read = self.client.get(self.url('forecast-stations')).json()
        return self.client.post(self.url('station-record'), {'station': station, 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'], **extra}, content_type='application/json')

    def test_the_six_stations_and_the_inputs_the_person_checked(self):
        walk, current, step = stations(self.client, self.work)
        self.assertEqual(list(walk), ['inputs', 'opening', 'review', 'versions', 'actuals', 'roll'])
        self.assertEqual(current, 'inputs')
        read = self.client.get(self.url('forecast-stations')).json()
        self.assertTrue(read['can_record'])
        inputs = read['inputs']
        self.assertEqual(inputs['currency'], self.scenario.payload['currency'])
        self.assertEqual(len(inputs['items']), len(self.scenario.payload['items']))
        self.assertEqual(inputs['opening_total'] is None, any(o['amount'] is None for o in self.scenario.payload['openings']))
        # the opening cash cannot be saved before the inputs
        self.assertEqual(self.post('opening').status_code, 422)
        self.assertEqual(self.post('inputs').status_code, 200)
        walk, current, _ = stations(self.client, self.work)
        self.assertEqual((walk['inputs'], current), ('done', 'opening'))
        self.assertEqual(self.client.get(self.url('forecast-stations')).json()['inputs_saved']['by'], self.actor.get_full_name() or self.actor.username)
        self.assertEqual(self.post('opening').status_code, 200)
        walk, current, _ = stations(self.client, self.work)
        self.assertEqual((walk['opening'], current), ('done', 'review'))

    def test_the_family_of_refusals(self):
        read = self.client.get(self.url('forecast-stations')).json()
        body = {'station': 'inputs', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision']}
        post = lambda **extra: self.client.post(self.url('station-record'), {**body, **extra}, content_type='application/json')
        self.assertIn(post(expected_revision=read['expected_revision'] + 1).status_code, (409, 422))        # a stale page
        self.assertIn(post(case_revision=read['case_revision'] + 1).status_code, (409, 422))
        self.assertEqual(post(payload={'x': 1}).status_code, 422)                                             # the forecast takes no values
        for station in ('register', 'inventory', 'requests', 'reminder', 'nothing'):                         # another line's stations
            with self.subTest(station=station):
                self.assertGreaterEqual(post(station=station).status_code, 400)
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.forecast.capture').update(active=False)
        self.assertFalse(self.client.get(self.url('forecast-stations')).json()['can_record'])
        self.assertEqual(post().status_code, 403)
        self.assertFalse(records.records(self.work, 'inputs').exists())

    def test_a_reader_without_finance_read_gets_no_figures(self):
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.read').update(active=False)
        read = self.client.get(self.url('forecast-stations'))
        if read.status_code == 200:
            self.assertIsNone(read.json()['inputs'])
        else:
            self.assertIn(read.status_code, (403, 404))
