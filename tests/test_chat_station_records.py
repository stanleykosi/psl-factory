import json
from types import SimpleNamespace

from django.test import TestCase

from apps.agents import chat_station_records as chat
from apps.identity.models import Grant
from apps.workflows import finance_line_records as records

from . import test_finance_stations as native
from .helpers import setup_case


class StationConversation:
    def open(self, kind, actor):
        self.c = SimpleNamespace(actor=actor, case=self.work.case, case_id=self.work.case_id, persona='chidi', scope='project')
        self.state = {}
        reply = self.say(f'Show {kind} stations for work #{self.work.pk}')
        self.assertEqual(reply.status, 'Checked', reply.answer)
        return reply

    def say(self, question):
        self.assertTrue(chat.matches(question, self.state), question)
        reply = chat.handle(self.c, question, self.state, 'turn')
        self.state = json.loads(json.dumps(reply.state, sort_keys=True))
        return reply

    def record(self, question):
        proposal = self.say(question)
        self.assertIn(chat.CONFIRM, proposal.suggestions, proposal.answer)
        self.assertTrue(chat.current(self.c, proposal.state))
        receipt = self.say(chat.CONFIRM)
        self.assertEqual(receipt.status, 'Recorded', receipt.answer)
        self.assertNotIn('body', self.state)
        return receipt


class RegisterChat(StationConversation, TestCase):
    setUp = native.PPEStationsTests.setUp
    advance = native.PPEStationsTests.advance

    def test_record_register_is_not_approval(self):
        self.advance()
        first = self.open('fixed asset', self.f['actor'])
        self.assertIn('Closing cost', first.answer)
        receipt = self.record('Record register check: Compared to control.')
        self.assertNotIn('Record register check', receipt.suggestions)
        self.assertEqual(records.said(records.latest(self.work, 'register'))['note'], 'Compared to control.')
        self.assertIn('source review', receipt.answer)

    def test_other_project_and_other_persona_cannot_record(self):
        self.advance()
        self.open('ppe', self.f['actor'])
        proposal = self.say('Record register check')
        self.assertIn(chat.CONFIRM, proposal.suggestions)
        _, other = setup_case(username='other-project')
        for changes in (dict(case_id=other.pk, case=other), dict(persona='tola')):
            wrong = SimpleNamespace(**{**vars(self.c), **changes})
            self.assertFalse(chat.current(wrong, self.state))
            blocked = chat.handle(wrong, chat.CONFIRM, self.state, 'other')
            self.assertEqual(blocked.status, 'Check required')
        self.assertIsNone(records.latest(self.work, 'register'))


class ScheduleChat(StationConversation, TestCase):
    setUp = native.ScheduleStationsTests.setUp

    def test_inventory_requests_and_reminder(self):
        actor = self.f['actor']
        page = self.open('schedules', actor)
        key = next(iter(records.inventory_keys(self.work, actor)))
        self.assertIn(key, page.answer)
        self.assertNotIn('Record requests', page.suggestions)
        self.assertEqual(self.say('Record inventory').status, 'Your input')
        updated = self.record(f'monthly = separate | {key} = me')
        inventory = records.said(records.latest(self.work, 'inventory'))['payload']
        self.assertEqual(inventory['owners'][key], actor.pk)
        self.assertEqual(inventory['monthly_performance'], 'separate')
        self.assertIn('Record requests', updated.suggestions)
        self.assertNotIn('Record reminder', updated.suggestions)
        self.record(f'Record requests: {key} = Please supply the source workbook.')
        item = records.said(records.latest(self.work, 'requests'))['payload']['requests'][0]
        self.assertEqual(item['owner_id'], actor.pk)
        self.assertEqual(item['text'], 'Please supply the source workbook.')
        refused = self.say('Record reminder: not-a-request')
        self.assertNotIn(chat.CONFIRM, refused.suggestions)
        self.record(f'Record reminder: {key}')
        self.assertEqual(records.said(records.latest(self.work, 'reminder'))['payload']['schedules'], [key])

    def test_unavailable_owner_and_revoked_role_are_refused(self):
        actor = self.f['actor']
        self.open('schedule', actor)
        key = next(iter(records.inventory_keys(self.work, actor)))
        rejected = self.say(f'Record inventory: {key} = #0')
        self.assertNotIn(chat.CONFIRM, rejected.suggestions)
        proposal = self.say(f'Record inventory: {key} = me')
        self.assertIn(chat.CONFIRM, proposal.suggestions)
        Grant.objects.filter(case=self.f['case'], user=actor, action='schedules.prepare').update(active=False)
        self.assertFalse(chat.current(self.c, proposal.state))
        self.assertEqual(self.say(chat.CONFIRM).status, 'Check required')
        self.assertIsNone(records.latest(self.work, 'inventory'))


class ForecastChat(StationConversation, TestCase):
    setUp = native.ForecastStationsTests.setUp

    def test_forecast_order_and_competing_confirmation(self):
        page = self.open('cash forecast', self.actor)
        self.assertIn('Known inflows', page.answer)
        self.assertNotIn('Record opening cash', page.suggestions)
        early = self.say('Record opening cash')
        self.assertNotIn(chat.CONFIRM, early.suggestions)
        first = self.say('Record forecast inputs')
        self.assertIn(chat.CONFIRM, first.suggestions)
        receipt = self.say(chat.CONFIRM)
        self.assertIn('Record opening cash', receipt.suggestions, receipt.answer)
        self.assertFalse(chat.current(self.c, first.state))
        stale = chat.handle(self.c, chat.CONFIRM, first.state, 'stale')
        self.assertEqual(stale.status, 'Check required')
        self.assertEqual(records.records(self.work, 'inputs').count(), 1)
        self.record('Record opening cash: Bank source checked.')
        self.assertEqual(records.said(records.latest(self.work, 'opening'))['note'], 'Bank source checked.')
