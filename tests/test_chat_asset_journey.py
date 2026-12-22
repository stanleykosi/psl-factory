"""Railway journeys from user messages to native outputs with independent Finance decisions.

Only source data, grants and operator policies are seeded. Both people use persisted
Chidi conversations. The test calls the normal coordinator at its handoff points.
"""
import json
from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.agents import assistant, chat_operations
from apps.agents.assistant_models import AssistantConversation
from apps.finance import analysis
from apps.finance.models import FinanceRun
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_ppe, factory_schedules, finance_line_records
from apps.workflows.models import FactoryWork

from . import ppe_helpers, schedule_helpers, test_factory_schedules


class FinanceJourney:
    def room(self, person):
        return AssistantConversation.objects.create(
            actor=self.f[person], case=self.f['case'], persona='chidi', scope='project')

    def say(self, room, message, tool='lines'):
        # The native fixtures use project grants, so enter the same conversational
        # operations service directly after authorizing each project-bound turn.
        assistant.check(room.actor, room)
        turn = chat_operations.reserve(room, uuid4(), message, [])
        self.assertIsNotNone(turn, message)
        self.assertEqual(turn.status, 'answered', (message, turn.status, turn.answer))
        self.assertEqual(turn.operation.get('tool'), tool, (message, turn.answer))
        return turn

    def form(self, room, message, answers, confirmation, tool='lines'):
        turn = self.say(room, message, tool)
        for _ in range(8):
            field = turn.operation['state'].get('asking')
            if field == 'confirm':
                break
            self.assertIn(field, answers, (message, field, turn.answer))
            turn = self.say(room, answers[field], tool)
        self.assertEqual(turn.operation['result']['suggestions'][0], confirmation, turn.answer)
        return turn

    def start_line(self, message, definition, **answers):
        self.preparer = self.room('actor')
        proposal = self.form(self.preparer, message, answers, 'Confirm start')
        self.assertFalse(FactoryWork.objects.filter(case=self.f['case'], definition=definition).exists())
        started = self.say(self.preparer, chat_operations.review_command(proposal))
        self.assertIsNotNone(started.started_work_id, started.answer)
        self.work = FactoryWork.objects.get(pk=started.started_work_id, case=self.f['case'], definition=definition)
        self.advance()

    def advance(self):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()

    def station(self, message):
        return self.say(self.preparer, message, 'station_records')

    def record(self, action, station):
        proposal = self.station(action)
        self.assertIn('Confirm station record', proposal.operation['result']['suggestions'], proposal.answer)
        self.assertIsNone(finance_line_records.latest(self.work, station))
        confirmed = self.station(chat_operations.review_command(proposal))
        self.assertEqual(confirmed.operation['result']['status'], 'Recorded', confirmed.answer)
        self.assertEqual(finance_line_records.latest(self.work, station).actor_id, self.f['actor'].pk)
        return confirmed

    def preview(self, room, label):
        turn = self.say(room, f'Show {label} for work #{self.work.pk}')
        self.assertEqual(turn.operation['result']['status'], 'Finance review', turn.answer)
        return turn

    def review(self, label, purpose):
        reviewer = self.room('reviewer')
        packet = self.preview(reviewer, label)
        self.assertIn('Approve', packet.operation['result']['suggestions'], packet.answer)
        proposal = self.form(reviewer, 'Approve', {
            'purpose': purpose, 'evidence_id': 'Option 1',
            'note': 'Checked this version against the source and scoped controls.',
        }, 'Confirm approval')
        self.assertNotEqual(self.work.status, 'verified')
        saved = self.say(reviewer, chat_operations.review_command(proposal))
        self.assertEqual(saved.operation['result']['status'], 'Recorded', saved.answer)
        self.advance()


class AssetJourney(FinanceJourney, TestCase):
    def setUp(self):
        self.f = f = ppe_helpers.fixture()
        policy = dict(definition=factory_ppe.DEFINITION, max_steps=40, max_tokens=50000, tokens_per_call=100,
                      max_children=100, max_depth=3, lease_seconds=30, max_age_seconds=86400,
                      required_evidence_kinds=['ppe_register'], information_resolver_id=None,
                      executor_id=None, review_role=None, provider='synthetic_factory_v1', enabled=True)
        profile = draft_operator_policy(f['actor'], f['case'].pk, 'OPS.factory_ppe_execution', policy,
                                        f['e']['policy_decision'].pk, timezone.now() - timedelta(seconds=1))
        transition(f['actor'], profile.pk, 'validated')
        transition(f['actor'], profile.pk, 'active')
        # Begin from an unapproved register so both review gates are exercised.
        ppe_helpers.review(f, f['register'], 'register', 'revoke')

    def test_register_to_verified_depreciation_schedule(self):
        self.start_line('Please build the fixed asset schedule', factory_ppe.DEFINITION,
                        register_id='Option 1', prior_id='Skip', ledger_id='Option 1')
        packet = self.preview(self.preparer, 'fixed asset schedule')
        self.assertIn(f"Register · #{self.f['register'].pk}", packet.answer)
        command = f'Show fixed asset stations for work #{self.work.pk}'
        self.assertIn(command, packet.operation['result']['suggestions'])
        self.station(command)
        self.record('Record register check: Checked the closing control.', 'register')
        self.assertIsNone(factory_ppe.schedule(self.work))
        self.review('fixed asset schedule', 'Register')
        schedule = factory_ppe.schedule(self.work)
        self.assertIsNotNone(schedule, self.work.finding)
        self.assertEqual(schedule.result['status'], 'ready')
        self.review('fixed asset schedule', 'Schedule')
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        final = self.preview(self.room('actor'), 'fixed asset schedule')
        self.assertIn('Depreciation charge · ' + str(schedule.result['totals']['charge']), final.answer)
        self.assertIn('Book value · ' + str(schedule.result['totals']['book_value']), final.answer)


class ScheduleJourney(FinanceJourney, TestCase):
    setUp = test_factory_schedules.FactorySchedulesTests.setUp

    def test_mapping_and_evidence_to_verified_income_detail(self):
        source = schedule_helpers.evidence(self.f, 'income_detail', json.dumps(self.payload))
        self.start_line('Break down our income by client', factory_schedules.DEFINITION,
                        kind='Income detail', parent_id='Option 1', evidence_id='Option 1')
        output = factory_schedules.schedule(self.work)
        self.assertIsNotNone(output, self.work.finding)
        self.assertEqual(output.evidence_id, source.pk)
        self.assertEqual(output.result['adjusted_total'], '-1000')
        self.assertFalse(output.reviews.exists())
        self.review('income schedule', 'Income')
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertFalse(factory_schedules.verify(self.work, self.f['actor'])['ledger_posted'])
        final = self.preview(self.room('actor'), 'income schedule')
        self.assertIn('Adjusted total · -1000', final.answer)

    def test_inventory_owners_requests_and_independent_scoped_verification(self):
        source = schedule_helpers.evidence(self.f, 'schedule_inventory', json.dumps(self.f['values']['inventory']))
        self.start_line('Prepare an inventory schedule', factory_schedules.DEFINITION,
                        kind='Inventory', evidence_id='Option 1')
        schedule = factory_schedules.schedule(self.work)
        self.assertIsNotNone(schedule, self.work.finding)
        self.assertEqual(schedule.evidence_id, source.pk)
        packet = self.preview(self.preparer, 'inventory schedule')
        command = f'Show schedule stations for work #{self.work.pk}'
        self.assertIn(command, packet.operation['result']['suggestions'])
        self.station(command)
        key = next(iter(finance_line_records.inventory_keys(self.work, self.f['actor'])))
        self.record(f'Record inventory: monthly = separate | {key} = me', 'inventory')
        self.record(f'Record requests: {key} = Please provide the source workbook.', 'requests')
        self.record(f'Record reminder: {key}', 'reminder')
        self.assertFalse(schedule.reviews.exists())
        self.review('inventory schedule', 'Inventory')
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        proof = factory_schedules.verify(self.work, self.f['actor'])
        self.assertEqual(proof['verification_scope'], 'selected_supplied_schedule_dependency_inventory')
        self.assertFalse(proof['complete_inventory'])
        self.assertFalse(proof['native_workbook_verified'])
        self.assertIn('Coverage', self.preview(self.room('actor'), 'inventory schedule').answer)

    def export_proposal(self):
        self.payload['rows'] = [schedule_helpers.row(self.f, 'supplement', '20', 'additive',
                                                    lines=[{'account': 'sales', 'amount': '20'}])]
        schedule_helpers.evidence(self.f, 'income_detail', json.dumps(self.payload))
        self.start_line('Prepare an income schedule', factory_schedules.DEFINITION,
                        kind='Income detail', parent_id='Option 1', evidence_id='Option 1')
        schedule = factory_schedules.schedule(self.work)
        command = f'Export income adjustment for work #{self.work.pk}'
        first = self.preview(self.preparer, 'income schedule')
        self.assertNotIn(command, first.operation['result']['suggestions'])
        self.review('income schedule', 'Income')
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.exporter = self.room('actor')
        approved = self.preview(self.exporter, 'income schedule')
        self.assertIn(command, approved.operation['result']['suggestions'], approved.answer)
        proposed = self.form(self.exporter, command, {'evidence_id': 'Option 1'}, 'Confirm income export')
        self.assertIn('sales · 20', proposed.answer)
        self.assertFalse(schedule.scheduleadjustment_set.exists())
        return schedule, command, proposed

    def test_reviewed_income_to_adjustment_to_revised_mapping(self):
        schedule, command, proposed = self.export_proposal()
        exported = self.say(self.exporter, chat_operations.review_command(proposed))
        self.assertEqual(exported.operation['result']['status'], 'Recorded', exported.answer)
        adjustment = schedule.scheduleadjustment_set.get().adjustment
        self.assertFalse(adjustment.financereview_set.exists())
        self.assertEqual(adjustment.source_id, self.f['source'].pk)
        again = self.say(self.exporter, command)
        self.assertIn('already recorded', again.answer)
        self.assertEqual(schedule.scheduleadjustment_set.count(), 1)
        with self.assertRaises(ValidationError):
            analysis.map_source(self.f['actor'], self.f['case'].pk, adjustment.source_id, [adjustment.pk],
                                schedule_helpers.rev(self.f['case']))
        reviewer = self.room('reviewer')
        review = f'Review reporting adjustment #{adjustment.pk}'
        self.assertIn(review, exported.operation['result']['suggestions'])
        proposal = self.form(reviewer, review, {
            'verdict': 'Approve', 'evidence_id': 'Option 1', 'note': 'Checked source and the separate sales item.',
        }, 'Confirm adjustment review', 'adjustments')
        decision = self.say(reviewer, chat_operations.review_command(proposal), 'adjustments')
        self.assertIn('Map the reviewed source', decision.operation['result']['suggestions'])
        self.assertEqual(adjustment.financereview_set.get().actor_id, reviewer.actor_id)
        preparer = self.room('actor')
        proposal = self.form(preparer, 'Map the reviewed source', {
            'source_id': 'Option 1', 'adjustment_ids': 'Option 1',
        }, 'Confirm mapping', 'accounting')
        note = self.say(preparer, chat_operations.review_command(proposal), 'accounting')
        updated = FinanceRun.objects.get(pk=note.operation['state']['mapping_id'])
        self.assertEqual(updated.request['adjustment_ids'], [adjustment.pk])
        self.assertNotEqual(updated.pk, self.f['parent'].pk)
        self.assertFalse(updated.result['ledger_posted'])

    def test_revoked_export_access_cannot_reuse_confirmation(self):
        schedule, _, proposed = self.export_proposal()
        Grant.objects.filter(case=self.f['case'], user=self.f['actor'], action='schedules.adjust').update(active=False)
        self.say(self.exporter, chat_operations.review_command(proposed))
        self.assertFalse(schedule.scheduleadjustment_set.exists())
