"""FL4 Fixed assets, FL5 Schedules and FL8 Cash forecast as stations (14 Dec 2026): the stations walk with the real records, each read
puts Chidi's findings beside the person's own recordings, and a recording is checked server-side per record."""
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.core.models import Audit, Evidence
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_forecast as forecast_flow, finance_forecast_records as forecast_records, factory_ppe as ppe_flow, factory_schedules as schedules_flow, finance_line_records as records, line_stations
from apps.workflows.models import FactoryWork

import copy
import json
from pathlib import Path

from django.contrib.auth import get_user_model

from apps.workflows.factory_forecast_sources import PROTOCOL

from .billing_helpers import evidence as billing_evidence
from .forecast_helpers import fixture as forecast_fixture, publication as forecast_publication, review as forecast_review, scenario as forecast_scenario
from .helpers import rev
from .schedule_helpers import evidence as schedule_evidence, fixture as schedule_fixture
from .ppe_helpers import fixture as ppe_fixture, review as ppe_review
from .read_memo_helpers import refused_once_removed, same_read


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

    def test_the_fixed_asset_reads_are_unchanged_take_no_locks_and_ask_access_again(self):
        actor = self.f['actor']
        self.client.force_login(actor)
        self.advance()
        _, stations_queries = same_read(self, self.url('ppe-stations'))
        _, assets_queries = same_read(self, self.url('assets'))
        self.assertLessEqual(stations_queries, 140)   # 150 before, 125 after
        self.assertLessEqual(assets_queries, 68)      # 72 before, 62 after
        refused_once_removed(self, actor, self.f['case'], self.url('ppe-stations'), self.url('assets'))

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

    def test_the_schedule_reads_are_unchanged_take_no_locks_and_ask_access_again(self):
        _, stations_queries = same_read(self, self.url('schedules-stations'))
        _, schedule_queries = same_read(self, self.url('finance-schedule'))
        _, tracking_queries = same_read(self, self.url('tracking'))
        self.assertLessEqual(stations_queries, 85)    # 124 before, 64 after
        self.assertLessEqual(schedule_queries, 60)    # 121 before, 41 after
        self.assertLessEqual(tracking_queries, 70)    # 76 before, 62 after
        refused_once_removed(self, self.f['actor'], self.f['case'], self.url('schedules-stations'), self.url('finance-schedule'), self.url('tracking'))

    def test_one_schedules_page_reads_its_intake_once_for_each_way_of_asking(self):
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.client.get(self.url('schedules-stations')).status_code, 200)
        intake = [q['sql'] for q in queries if 'factory.schedules_intake' in q['sql']]
        self.assertLessEqual(len(intake), 2)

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
        self.assertEqual(walk['ask'], 'done')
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
        self.assertEqual(self.post('inputs', payload={'changes': []}).status_code, 422)

    def test_only_a_person_with_the_grant_records_and_a_stale_page_is_refused(self):
        read = self.client.get(self.url('schedules-stations')).json()
        stale = self.client.post(self.url('station-record'), {'station': 'inventory', 'expected_revision': read['expected_revision'] + 5, 'case_revision': read['case_revision'], 'payload': {'owners': {}}}, content_type='application/json')
        self.assertIn(stale.status_code, (409, 422))
        Grant.objects.filter(case=self.f['case'], user=self.f['actor'], action='schedules.prepare').update(active=False)
        self.assertFalse(self.client.get(self.url('schedules-stations')).json()['can_record'])
        self.assertEqual(self.post('inventory', {'owners': {}}).status_code, 403)
        self.assertFalse(records.records(self.work, 'inventory').exists())

    def send_requests(self, only=1):
        read = self.client.get(self.url('schedules-stations')).json()
        keys = [s['key'] for s in read['schedules']]
        owners = {key: self.f['actor'].pk for key in keys}
        self.assertEqual(self.post('inventory', {'owners': owners, 'monthly_performance': 'separate'}).status_code, 200)
        asked = [{'schedule': key, 'text': f'Please send the evidence for {key}.'} for key in keys[:only]]
        self.assertEqual(self.post('requests', {'requests': asked}).status_code, 200)
        return keys

    def test_a_request_is_delivered_as_an_alert_with_a_receipt_and_opened_when_read(self):
        from apps.core import alerts
        from apps.core.alert_models import AlertRead
        keys = self.send_requests()
        rows = [r for r in alerts.items(self.f['actor']) if r['label'].startswith('Evidence asked of you')]
        self.assertEqual([r['label'] for r in rows], [f'Evidence asked of you: {keys[0]}'])
        self.assertEqual(rows[0]['url'], f'/work/{self.work.pk}')
        self.assertIn('Please send the evidence', rows[0]['detail'])
        row = next(s for s in self.client.get(self.url('schedules-stations')).json()['schedules'] if s['key'] == keys[0])
        self.assertEqual(row['delivery']['to'], self.f['actor'].get_full_name() or self.f['actor'].username)
        self.assertIsNone(row['delivery']['seen_at'])
        self.assertIsNone(next(s for s in self.client.get(self.url('schedules-stations')).json()['schedules'] if s['key'] == keys[1])['delivery'])   # not asked, not delivered
        AlertRead.objects.create(actor=self.f['actor'], key=rows[0]['key'])
        row = next(s for s in self.client.get(self.url('schedules-stations')).json()['schedules'] if s['key'] == keys[0])
        self.assertIsNotNone(row['delivery']['seen_at'])
        # nobody else is told
        other = get_user_model().objects.create_user('someone-else', password='x')
        self.assertEqual([r for r in alerts.items(other) if r['label'].startswith('Evidence asked')], [])

    def test_sending_again_reaches_only_owners_not_yet_asked_and_keeps_the_answers(self):
        keys = self.send_requests()
        first = records.deliveries(self.work)[keys[0]]
        self.assertEqual(self.client.post(self.url('schedule-reply'), {'schedule': keys[0], 'note': 'Here it is.'},
                                          content_type='application/json').status_code, 200)
        asked = [{'schedule': key, 'text': f'Please send the evidence for {key}.'} for key in keys[:2]]
        self.assertEqual(self.post('requests', {'requests': asked}).status_code, 200)
        sent = records.deliveries(self.work)
        self.assertEqual((sent[keys[0]].pk, set(sent)), (first.pk, set(keys[:2])))
        self.assertEqual(set(records.replies(self.work)), {keys[0]})
        asked[0]['text'] = 'Please send the signed copy too.'   # new words are a new request
        self.assertEqual(self.post('requests', {'requests': asked}).status_code, 200)
        self.assertNotEqual(records.deliveries(self.work)[keys[0]].pk, first.pk)

    def test_request_alert_follows_latest_delivery_and_current_access(self):
        key = self.send_requests()[0]
        actor, case = self.f['actor'], self.f['case']
        self.assertEqual(len(records.request_alerts(actor)), 1)
        other = get_user_model().objects.create_user('new-owner')
        for action in ('case.read', 'factory.read', 'evidence.add', 'schedules.read', 'finance.read'):
            Grant.objects.create(case=case, user=other, action=action)
        self.assertEqual(self.post('inventory', {'owners': {key: other.pk}}).status_code, 200)
        self.assertFalse(records.request_alerts(actor))
        self.assertFalse(records.request_alerts(other))
        self.assertEqual(self.post('reminder', {'schedules': [key]}).status_code, 422)
        self.assertEqual(self.post('inventory', {'owners': {}}).status_code, 200)
        self.assertFalse(records.request_alerts(actor))
        self.assertFalse(records.request_alerts(other))
        self.assertNotIn(key, records.deliveries(self.work))
        self.assertEqual(self.post('inventory', {'owners': {key: other.pk}}).status_code, 200)
        self.assertEqual(self.post('requests', {'requests': [{'schedule': key, 'text': 'Now yours.'}]}).status_code, 200)
        self.assertFalse(records.request_alerts(actor))
        self.assertEqual(len(records.request_alerts(other)), 1)
        self.assertEqual(self.post('inventory', {'owners': {}}).status_code, 200)
        self.assertFalse(records.request_alerts(other))
        self.assertFalse(records.request_alerts(actor))
        self.assertEqual(self.post('inventory', {'owners': {key: other.pk}}).status_code, 200)
        self.assertFalse(records.request_alerts(other))
        self.assertEqual(self.post('requests', {'requests': [{'schedule': key, 'text': 'Fresh request.'}]}).status_code, 200)
        self.assertEqual(len(records.request_alerts(other)), 1)
        Grant.objects.filter(user=other, action='evidence.add').update(active=False)
        self.assertFalse(records.request_alerts(other))

    def test_a_reminder_is_delivered_too_and_an_owner_who_answered_is_not_reminded(self):
        from apps.core import alerts
        keys = self.send_requests()
        self.assertEqual(self.post('reminder', {'schedules': [keys[0]]}).status_code, 200)
        labels = [r['label'] for r in alerts.items(self.f['actor']) if keys[0] in r['label']]
        self.assertEqual(labels, [f'Reminder: {keys[0]}'])
        self.assertEqual(self.client.get(self.url('schedules-stations')).json()['schedules'][0]['delivery']['reminders'], 1)
        self.assertEqual(self.client.post(self.url('schedule-reply'), {'schedule': keys[0], 'note': 'Here it is.'}, content_type='application/json').status_code, 200)
        self.assertEqual(self.post('reminder', {'schedules': [keys[0]]}).status_code, 422)
        self.assertEqual([r for r in alerts.items(self.f['actor']) if keys[0] in r['label']], [])

    def test_an_owners_reply_is_kept_as_evidence_and_the_waiting_station_picks_it_up(self):
        from apps.core.models import Evidence
        keys = self.send_requests()
        before = self.client.get(self.url('schedules-stations')).json()
        self.assertEqual(before['replies'], 0)
        waiting = {'schedules': {'native': {'stage': 'preparation'}, 'schedule': None}}
        self.assertFalse(line_stations._schedules(self.work, waiting)['wait'])
        reply = self.client.post(self.url('schedule-reply'), {'schedule': keys[0], 'note': '  Attached: the linked file.  '}, content_type='application/json')
        self.assertEqual(reply.status_code, 200, reply.content)
        evidence = Evidence.objects.get(kind='schedule_reply')
        self.assertIn('Attached: the linked file.', evidence.body)
        self.assertEqual(evidence.source, f'schedule-request:{self.work.pk}:{keys[0]}')
        read = self.client.get(self.url('schedules-stations')).json()
        self.assertEqual(read['replies'], 1)
        got = next(s for s in read['schedules'] if s['key'] == keys[0])['reply']
        self.assertEqual((got['note'], got['evidence_id']), ('Attached: the linked file.', evidence.pk))
        self.assertTrue(all(m['answered'] for m in read['mine']))
        self.assertTrue(line_stations._schedules(self.work, waiting)['wait'])       # picked up with the work still in preparation

    def test_who_may_answer_a_request_and_what_family_of_replies_is_refused(self):
        keys = self.send_requests()
        reply = lambda client, **body: client.post(self.url('schedule-reply'), {'schedule': keys[0], 'note': 'Here.', **body}, content_type='application/json')
        for body in ({'note': ''}, {'note': '   '}, {'note': 'x' * 4001}, {'schedule': 'No such schedule'}, {'schedule': keys[1]}):   # nothing, too long, not asked
            with self.subTest(body=body):
                self.assertGreaterEqual(reply(self.client, **body).status_code, 400)
        # someone the request was not sent to, even with every grant on the case
        stranger = get_user_model().objects.create_user('not-the-owner', password='x')
        for action in ('case.read', 'factory.read', 'evidence.add', 'schedules.read'):
            Grant.objects.create(case=self.f['case'], user=stranger, action=action)
        from django.test import Client
        other = Client()
        other.force_login(stranger)
        self.assertIn(reply(other).status_code, (403, 404))
        self.assertFalse(Evidence.objects.filter(kind='schedule_reply').exists())

    def test_an_owner_who_cannot_open_the_work_is_not_sent_a_request(self):
        keys = [s['key'] for s in self.client.get(self.url('schedules-stations')).json()['schedules']]
        reader = get_user_model().objects.create_user('can-only-read', password='x')
        Grant.objects.create(case=self.f['case'], user=reader, action='case.read')
        self.assertEqual(self.post('inventory', {'owners': {keys[0]: reader.pk}}).status_code, 200)
        self.assertEqual(self.post('requests', {'requests': [{'schedule': keys[0], 'text': 'Please.'}]}).status_code, 422)
        self.assertFalse(Audit.objects.filter(action=records.DELIVERY).exists())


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

    def test_declared_account_without_opening_keeps_station_total_unknown(self):
        from apps.core.factory_api.finance_stations import inputs_summary
        payload = self.scenario.payload
        self.assertIsNotNone(inputs_summary(payload)['opening_total'])
        opening = payload['openings'][0]
        stale = dict(opening, observed_on=(timezone.localdate() - timedelta(days=1)).isoformat())
        self.assertIsNone(inputs_summary(dict(payload, openings=[stale]))['opening_total'])
        self.assertIsNone(inputs_summary(dict(payload, months=payload['months'][1:]))['opening_total'])
        payload['coverage']['accounts'].append('missing')
        self.assertIsNone(inputs_summary(payload)['opening_total'])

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
        self.assertEqual(self.post('opening', payload={'changes': []}).status_code, 422)
        self.assertEqual(self.post('inputs', payload={'changes': []}).status_code, 200)
        walk, current, _ = stations(self.client, self.work)
        self.assertEqual((walk['inputs'], current), ('done', 'opening'))
        self.assertEqual(self.client.get(self.url('forecast-stations')).json()['inputs_saved']['by'], self.actor.get_full_name() or self.actor.username)
        self.assertEqual(self.post('opening', payload={'changes': []}).status_code, 200)
        walk, current, _ = stations(self.client, self.work)
        self.assertEqual((walk['opening'], current), ('done', 'review'))

    def test_the_family_of_refusals(self):
        read = self.client.get(self.url('forecast-stations')).json()
        body = {'station': 'inputs', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision']}
        self.assertEqual(self.client.post(self.url('station-record'), body, content_type='application/json').status_code, 422)
        body['payload'] = {'changes': []}
        post = lambda **extra: self.client.post(self.url('station-record'), {**body, **extra}, content_type='application/json')
        self.assertIn(post(expected_revision=read['expected_revision'] + 1).status_code, (409, 422))        # a stale page
        self.assertIn(post(case_revision=read['case_revision'] + 1).status_code, (409, 422))
        self.assertEqual(post(payload={'x': 1}).status_code, 422)                                             # the forecast takes no values
        for station in ('register', 'inventory', 'requests', 'reminder', 'nothing'):                         # another line's stations
            with self.subTest(station=station):
                self.assertGreaterEqual(post(station=station).status_code, 400)
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.forecast.capture').update(active=False)
        self.assertEqual(post().status_code, 403)
        self.assertFalse(records.records(self.work, 'inputs').exists())

    def test_the_forecast_read_is_unchanged_takes_no_locks_and_asks_access_again(self):
        _, queries = same_read(self, self.url('forecast-stations'))
        self.assertLessEqual(queries, 200)   # 215 before, 180 after
        refused_once_removed(self, self.actor, self.case, self.url('forecast-stations'))

    def test_a_reader_without_finance_read_gets_no_figures(self):
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.read').update(active=False)
        read = self.client.get(self.url('forecast-stations'))
        if read.status_code == 200:
            self.assertIsNone(read.json()['inputs'])
        else:
            self.assertIn(read.status_code, (403, 404))


class ForecastEditsReleaseAndRollTests(TestCase):
    """The editable inputs and opening cash, the weekly chart, the release approval and the roll forward (gaps closed 15 Dec 2026)."""
    setUp = ForecastStationsTests.setUp
    url = ForecastStationsTests.url

    def read(self):
        return self.client.get(self.url('forecast-stations')).json()

    def record(self, station, payload=None, **extra):
        read = self.read()
        body = {'station': station, 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'], **extra}
        if payload is not None:
            body['payload'] = payload
        return self.client.post(self.url('station-record'), body, content_type='application/json')

    def advance(self):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()

    def approve(self):
        self.advance()
        forecast_review(self.actor, self.case, forecast_flow.calculation(self.work, self.actor), release=False)
        self.advance()

    def test_a_changed_input_is_kept_with_what_it_was_and_why_and_the_summary_recalculates(self):
        before = self.read()['inputs']
        item = next(i for i in before['items'] if i['key'] == 'receipt-1')
        self.assertEqual((item['amount'], item['changed'], item['was_amount']), ('50', [], None))
        day = (date.fromisoformat(item['expected_on']) + timedelta(days=2)).isoformat()
        ok = self.record('inputs', {'changes': [{'key': 'receipt-1', 'amount': '80', 'expected_on': day, 'why': '  The client agreed more.  '}]})
        self.assertEqual(ok.status_code, 200, ok.content)
        after = self.read()['inputs']
        item = next(i for i in after['items'] if i['key'] == 'receipt-1')
        self.assertEqual((item['amount'], item['expected_on'], item['changed'], item['was_amount'], item['was_expected_on'], item['why']),
                         ('80', day, ['amount', 'expected_on'], '50', before['items'][0]['expected_on'], 'The client agreed more.'))
        self.assertEqual(after['money_in_known'], '80')
        self.assertEqual(after['net_known'], '60')     # 80 in, 20 out
        # the source is untouched: the native scenario still says 50
        self.assertEqual(self.scenario.payload['items'][0]['amount'], '50')
        # saving the inputs again with nothing changed puts the source back
        self.assertEqual(self.record('inputs', {'changes': []}).status_code, 200)
        self.assertEqual(next(i for i in self.read()['inputs']['items'] if i['key'] == 'receipt-1')['amount'], '50')

    def test_carried_input_receipt_keeps_the_editor_and_original_time(self):
        self.assertEqual(self.record('inputs', {'changes': []}).status_code, 200)
        original = records.latest(self.work, 'inputs')
        editor = get_user_model().objects.create_user('opening-editor')
        for grant in Grant.objects.filter(case=self.case, user=self.actor, active=True):
            Grant.objects.create(case=self.case, user=editor, action=grant.action)
        self.client.force_login(editor)
        response = self.record('opening', {'changes': [{'account': 'account-1', 'amount': '120', 'why': 'Corrected'}]})
        self.assertEqual(response.status_code, 200, response.content[:400])
        self.work.refresh_from_db()
        carried = records.latest(self.work, 'inputs')
        self.assertEqual(carried.data['carried_from'], original.pk)
        self.assertEqual((carried.actor, carried.data['carried_by']), (self.actor, editor.pk))
        self.assertEqual(records.said(carried)['by'], records.said(original)['by'])
        self.assertEqual(records.said(carried)['at'], original.created_at)
        self.assertEqual(records.latest(self.work, 'opening').actor, editor)

    def test_saved_edits_are_the_approved_native_calculation(self):
        from decimal import Decimal
        from apps.finance import forecast
        date_in_second_month = self.scenario.payload['months'][1] + '-05'
        change = {'key': 'receipt-1', 'amount': '80', 'expected_on': date_in_second_month, 'why': 'Client confirmation'}
        self.assertEqual(self.record('inputs', {'changes': [change]}).status_code, 200)
        opening = {'account': 'account-1', 'amount': '120', 'why': 'Updated balance'}
        self.assertEqual(self.record('opening', {'changes': [opening]}).status_code, 200)
        self.advance()
        run = forecast_flow.calculation(self.work, self.actor)
        first, second = run.result['periods']
        self.assertEqual((Decimal(first['opening']), Decimal(first['inflow']), Decimal(second['inflow']), Decimal(second['closing'])),
                         (120, 0, 80, 180))
        self.assertEqual(run.result['items'][0]['expected_on'], date_in_second_month)
        self.assertEqual(self.read()['changes'], 2)
        forecast_review(self.actor, self.case, run, release=False)
        self.assertTrue(forecast.approval_stands(run))
        self.assertEqual(self.scenario.payload['items'][0]['amount'], '50')

    def test_the_family_of_changes_the_inputs_refuse(self):
        why = 'A reason.'
        refused = [
            {'changes': [{'key': 'receipt-1', 'amount': '80'}]},                                   # no reason
            {'changes': [{'key': 'receipt-1', 'amount': '80', 'why': ''}]},
            {'changes': [{'key': 'receipt-1', 'amount': '80', 'why': '   '}]},
            {'changes': [{'key': 'receipt-1', 'amount': '80', 'why': 'x' * 501}]},
            {'changes': [{'key': 'receipt-1', 'amount': None, 'why': why}]},                      # unknown is not typed in
            {'changes': [{'key': 'receipt-1', 'amount': '-1', 'why': why}]},
            {'changes': [{'key': 'receipt-1', 'amount': 'abc', 'why': why}]},
            {'changes': [{'key': 'receipt-1', 'amount': '1e5', 'why': why}]},
            {'changes': [{'key': 'receipt-1', 'amount': ' 80', 'why': why}]},
            {'changes': [{'key': 'receipt-1', 'amount': '1.123456789', 'why': why}]},
            {'changes': [{'key': 'receipt-1', 'amount': 80, 'why': why}]},
            {'changes': [{'key': 'receipt-1', 'amount': '50', 'why': why}]},                      # not a change
            {'changes': [{'key': 'receipt-1', 'why': why}]},                                       # nothing changed
            {'changes': [{'key': 'receipt-1', 'expected_on': '2026-13-40', 'why': why}]},
            {'changes': [{'key': 'receipt-1', 'expected_on': '20261205', 'why': why}]},           # compact date
            {'changes': [{'key': 'receipt-1', 'expected_on': ' 2026-12-05', 'why': why}]},
            {'changes': [{'key': 'receipt-1', 'expected_on': '', 'why': why}]},
            {'changes': [{'key': 'no-such-item', 'amount': '80', 'why': why}]},
            {'changes': [{'key': 'receipt-1', 'amount': '80', 'why': why}, {'key': 'receipt-1', 'amount': '90', 'why': why}]},
            {'changes': [{'key': 'receipt-1', 'amount': '80', 'why': why, 'kind': 'outflow'}]},   # a field it does not take
            {'changes': {'receipt-1': '80'}},
            {'changes': [{'key': 'receipt-1', 'amount': '80', 'why': why}] * 101},
            {'changes': [], 'extra': 1},
            {},
        ]
        for payload in refused:
            with self.subTest(payload=str(payload)[:80]):
                self.assertEqual(self.record('inputs', payload).status_code, 422)
        self.assertFalse(records.records(self.work, 'inputs').exists())

    def test_a_changed_opening_balance_keeps_what_it_was_and_the_family_of_changes_is_refused(self):
        self.assertEqual(self.record('inputs', {'changes': []}).status_code, 200)
        why = 'The bank corrected it.'
        malformed = {'account': [], 'amount': '120', 'why': why}
        self.assertEqual(self.record('opening', {'changes': [malformed]}).status_code, 400)
        for payload in ({'changes': [{'account': 'account-1', 'amount': '100', 'why': why}]},           # same
                        {'changes': [{'account': 'account-1', 'amount': None, 'why': why}]},
                        {'changes': [{'account': 'account-1', 'amount': 'x', 'why': why}]},
                        {'changes': [{'account': 'account-1', 'amount': '120'}]},
                        {'changes': [{'account': 'other', 'amount': '120', 'why': why}]},
                        {'changes': [{'account': 'account-1', 'amount': '120', 'why': why}, {'account': 'account-1', 'amount': '130', 'why': why}]},
                        {'changes': [{'account': 'account-1', 'amount': '120', 'why': why, 'observed_on': '2026-01-01'}]}):
            with self.subTest(payload=str(payload)[:80]):
                self.assertEqual(self.record('opening', payload).status_code, 422)
        self.assertEqual(self.record('opening', {'changes': [{'account': 'account-1', 'amount': '120', 'why': why}]}).status_code, 200)
        opening = self.read()['inputs']['openings'][0]
        self.assertEqual((opening['amount'], opening['changed'], opening['was_amount'], opening['why']), ('120', True, '100', why))
        self.assertEqual(self.read()['inputs']['opening_total'], '120')
        self.assertEqual(self.read()['changes'], 1)

    def test_a_person_without_the_forecast_grant_changes_nothing(self):
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.forecast.capture').update(active=False)
        self.assertEqual(self.record('inputs', {'changes': [{'key': 'receipt-1', 'amount': '80', 'why': 'Because.'}]}).status_code, 403)
        self.assertFalse(records.records(self.work, 'inputs').exists())

    def test_the_chart_is_weekly_from_the_records_and_unknown_weeks_stay_blank(self):
        self.approve()
        read = self.read()
        weeks = read['weeks']
        self.assertTrue(0 < len(weeks) <= 13)
        self.assertEqual(weeks[0]['from'], self.scenario.payload['as_of'])
        self.assertEqual([w['week'] for w in weeks], list(range(1, len(weeks) + 1)))
        self.assertEqual(weeks[0]['closing'], '150')                       # 100 opening + the 50 expected today
        self.assertEqual(weeks[-1]['closing'], read['closing'])             # the weeks end where the months end
        self.assertEqual(Decimal(read['lowest_week']['closing']), min(Decimal(w['closing']) for w in weeks))

    def test_a_week_that_cannot_be_known_is_blank_and_so_is_every_week_after_it(self):
        def result(items, opening='100'):
            return {'as_of': '2026-12-07', 'periods': [{'month': '2026-12', 'opening': opening, 'closing': None}, {'month': '2027-01', 'opening': None, 'closing': None}], 'items': items}
        item = lambda key, kind, on, residual: {'key': key, 'kind': kind, 'expected_on': on, 'residual': residual}
        known = forecast_records.weeks(result([item('a', 'receivable', '2026-12-08', '10'), item('b', 'outflow', '2026-12-21', '4')]))
        self.assertEqual(len(known), 8)             # as-of 7 Dec to the end of January
        self.assertEqual([w['closing'] for w in known][:4], ['110', '110', '106', '106'])
        # an unknown amount in week 2: the week and everything after it is blank, the weeks before it are known
        partial = result([item('a', 'receivable', '2026-12-08', '10'), item('b', 'receivable', '2026-12-15', None)])
        partial['periods'][0].update(inflow=None, outflow='0')
        unknown = forecast_records.weeks(partial)
        self.assertEqual([w['closing'] for w in unknown][:3], ['110', None, None])
        self.assertIsNone(unknown[1]['inflow'])
        self.assertTrue(all(w['closing'] is None for w in unknown[1:]))
        # an item with no date, or one outside the horizon, makes every week unknown
        for bad in (item('x', 'outflow', None, '5'), item('x', 'outflow', '2030-01-01', '5')):
            self.assertTrue(all(w['closing'] is None for w in forecast_records.weeks(result([bad]))))
        # an unknown opening makes every week unknown
        self.assertTrue(all(w['closing'] is None for w in forecast_records.weeks(result([], opening=None))))
        self.assertEqual(forecast_records.weeks(None), [])

    def test_the_release_waits_for_the_approver_setup_names_and_nothing_is_sent_before_it(self):
        from apps.documents.models import PublicationReceipt
        self.assertEqual(self.record('release').status_code, 422)          # nothing to release yet
        self.approve()
        self.assertNotEqual(self.work.status, 'verified')
        self.assertFalse(PublicationReceipt.objects.filter(publication__factory_work=self.work).exists())
        read = self.read()
        name = self.actor.get_full_name() or self.actor.username
        self.assertEqual((read['release']['configured'], read['release']['approvers'], read['release']['can_release'], read['release']['done']), (True, [name], True, None))
        self.assertEqual(self.record('release', {'x': 1}).status_code, 422)
        self.assertEqual(self.record('release').status_code, 200)
        read = self.read()
        self.assertTrue(read['release']['for_this_forecast'])
        self.assertEqual(read['release']['done']['by'], name)
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertEqual(PublicationReceipt.objects.filter(publication__factory_work=self.work).count(), 1)
        self.assertEqual(self.read()['receipts'], 1)

    def test_an_approved_and_released_forecast_reads_the_same_without_locks(self):
        self.approve()
        self.assertEqual(self.record('release').status_code, 200)
        read, queries = same_read(self, self.url('forecast-stations'))
        self.assertTrue(read['release']['for_this_forecast'])
        self.assertLessEqual(queries, 600)   # 735 before, 528 after

    def test_with_no_approver_configured_the_release_says_so_and_holds_only_that_step(self):
        from unittest import mock
        self.approve()
        with mock.patch.object(forecast_records, 'release_roles', return_value=[]):
            read = self.read()
            self.assertEqual((read['release']['configured'], read['release']['hold'], read['release']['can_release']), (False, 'PSL to confirm who approves the release of the forecast.', False))
            refused = self.record('release')
            self.assertEqual(refused.status_code, 422)
            self.assertIn('PSL to confirm who approves the release of the forecast', refused.content.decode())
        self.assertFalse(records.records(self.work, 'release').exists())
        self.assertEqual(self.read()['stage'], 'publication')             # the rest of the forecast is not held

    def test_someone_who_is_not_the_named_approver_cannot_release_it(self):
        from django.test import Client
        self.approve()
        read = self.read()
        other = get_user_model().objects.create_user('not-the-approver', password='x')
        for action in ('case.read', 'factory.read', 'finance.read', 'finance.publish'):
            Grant.objects.create(case=self.case, user=other, action=action)
        client = Client()
        client.force_login(other)
        body = {'station': 'release', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision']}
        self.assertEqual(client.post(self.url('station-record'), body, content_type='application/json').status_code, 403)
        self.assertFalse(records.records(self.work, 'release').exists())
        self.assertNotIn('not-the-approver', self.read()['release']['approvers'])

    def test_a_release_approved_for_an_earlier_calculation_does_not_release_a_changed_one(self):
        self.approve()
        self.assertEqual(self.record('release').status_code, 200)
        run = forecast_flow.calculation(self.work, self.actor)
        self.assertTrue(forecast_records.released(self.work, run))
        forecast_review(self.actor, self.case, run, release=False)
        self.assertFalse(forecast_records.released(self.work, run))
        self.assertFalse(self.read()['roll']['can_roll'])
        self.assertEqual(self.record('roll', {'start': '2030-01-07', 'weeks': 4, 'items': []}).status_code, 422)
        run.sha256 = 'someone-elses-run'
        self.assertFalse(forecast_records.released(self.work, run))

    def test_the_roll_carries_chosen_items_with_new_dates_and_reasons_and_refuses_the_family_of_wrong_ones(self):
        self.approve()
        self.assertEqual(self.record('roll', {'start': '2030-01-07', 'weeks': 4, 'items': []}).status_code, 422)    # not released yet
        self.assertEqual(self.record('release').status_code, 200)
        self.advance()
        read = self.read()
        self.assertTrue(read['roll']['can_roll'])
        self.assertEqual([(u['key'], u['rolled'], u['carry']) for u in read['unsettled']][:1], [('receipt-1', 0, None)])
        start = (date.fromisoformat(self.scenario.payload['as_of']) + timedelta(days=1)).isoformat()
        good = {'key': 'receipt-1', 'new_date': start, 'why': 'Their finance team said so.'}
        base = {'start': start, 'weeks': 4, 'items': [good]}
        for invalid in (dict(base, start='9999-12-31'), dict(base, items=[dict(good, key=[])])):
            self.assertEqual(self.record('roll', invalid).status_code, 400)
        refused = [
            dict(base, start=self.scenario.payload['as_of']),                  # not after the one it rolls
            dict(base, start='2030-1-7'), dict(base, start=''), dict(base, start=None),
            dict(base, weeks=0), dict(base, weeks=14), dict(base, weeks='4'), dict(base, weeks=True),
            dict(base, items=[dict(good, new_date='2999-01-01')]),             # outside the new horizon
            dict(base, items=[dict(good, new_date='28/12/2026')]),
            dict(base, items=[dict(good, why='')]), dict(base, items=[dict(good, why='x' * 501)]),
            dict(base, items=[dict(good, key='no-such-item')]),
            dict(base, items=[good, good]),
            dict(base, items=[dict(good, extra=1)]), dict(base, items='receipt-1'),
            {'start': start, 'weeks': 4}, dict(base, more=1), {},
        ]
        for payload in refused:
            with self.subTest(payload=str(payload)[:90]):
                self.assertEqual(self.record('roll', payload).status_code, 422)
        self.assertFalse(records.records(self.work, 'roll').exists())
        self.assertEqual(self.record('roll', base).status_code, 200)
        read = self.read()
        self.assertEqual((read['roll']['start'], read['roll']['weeks'], read['roll']['carried']), (start, 4, 1))
        self.assertEqual(read['unsettled'][0]['carry'], {'new_date': start, 'why': 'Their finance team said so.'})
        self.assertEqual(read['unsettled'][0]['rolled'], 1)
        self.assertIn('bank statements', read['roll']['new_version'])        # the new version waits for fresh opening cash; it is not invented
        self.assertEqual(self.record('roll', dict(base, weeks=5)).status_code, 200)                 # a second roll is a second record
        self.assertEqual(self.read()['unsettled'][0]['rolled'], 2)
