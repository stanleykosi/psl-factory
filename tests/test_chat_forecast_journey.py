"""A continuous Chidi conversation using saved turns, native work and the synthetic coordinator."""
import json
from pathlib import Path
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone

from apps.agents import assistant, chat_operations
from apps.agents.assistant_models import AssistantConversation
from apps.documents.models import PublicationReceipt
from apps.finance.models import ForecastActual, ForecastMatch, ForecastReview, ForecastScenario
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_forecast
from apps.workflows.models import FactoryWork
from tests import forecast_helpers
from tests.billing_helpers import evidence


class ForecastJourneyTests(TestCase):
    def setUp(self):
        actor, case, _ = forecast_helpers.fixture()
        self.room = AssistantConversation.objects.create(actor=actor, case=case, persona='chidi')
        self.payload = forecast_helpers.payload(actor, case)
        evidence(actor, case, 'forecast_input', json.dumps(self.payload))
        self.template, self.reader = forecast_helpers.publication(actor, case)
        proof = evidence(actor, case, 'policy_decision', 'Synthetic forecast execution and publication limits.')
        limits = json.loads(Path('fixtures/factory-forecast.json').read_text())
        limits.pop('classification')
        limits.update(preparer_id=actor.pk, executor_id=actor.pk)
        profile = draft_operator_policy(actor, case.pk, 'OPS.factory_forecast_execution', limits,
                                        proof.pk, timezone.now())
        transition(actor, profile.pk, 'validated')
        transition(actor, profile.pk, 'active')
        self.review_proof = evidence(actor, case, 'forecast_review', 'Review memo for supplied cash assumptions.')
        statement = json.dumps(dict(entity='synthetic-company', account='account-1', currency='NGN',
                                    basis='gross_cash', source='supplied-source', transaction='JOURNEY-1',
                                    direction='inflow', amount='15', occurred_on=self.payload['as_of']))
        evidence(actor, case, 'forecast_actual', statement)
        evidence(actor, case, 'forecast_actual_verification', statement)
        evidence(actor, case, 'forecast_match', 'Verified 15 against the expected receipt.')
        self.prompts = []

    def say(self, message, tool):
        self.prompts.append(message)
        room = AssistantConversation.objects.select_for_update().get(pk=self.room.pk)
        assistant.check(room.actor, room)
        turn = chat_operations.reserve(room, uuid4(), message, [])
        self.assertIsNotNone(turn, self.prompts)
        self.assertEqual(turn.operation['tool'], tool, (self.prompts, turn.answer))
        self.assertEqual(turn.status, 'answered', (self.prompts, turn.answer))
        self.assertNotEqual(turn.operation['result']['status'], 'Check required', (self.prompts, turn.answer))
        self.assertTrue(chat_operations.verified(turn), (self.prompts, turn.answer))
        return turn

    def offered(self, turn, choice, tool):
        suggestions = turn.operation['result']['suggestions']
        self.assertIn(choice, suggestions, (self.prompts, turn.answer))
        if choice.startswith('Confirm '):
            self.assertEqual(suggestions[0], choice, turn.answer)
            choice = chat_operations.review_command(turn)
        return self.say(choice, tool)

    def test_project_cash_forecast_to_verified_management_delivery_and_partial_reconciliation(self):
        # Every action goes through the same private conversation. Only the coordinator runs outside chat.
        self.say('Please capture a forecast scenario', 'scenarios')
        self.say('Option 1', 'scenarios')
        self.say('MONTHLY-CASH', 'scenarios')
        proposal = self.say('We need to check the timing of receipts against next month’s bills.', 'scenarios')
        self.assertFalse(ForecastScenario.objects.exists())
        saved = self.offered(proposal, 'Confirm scenario', 'scenarios')
        scenario = ForecastScenario.objects.get(case=self.room.case)
        self.assertEqual(scenario.payload, self.payload)
        self.offered(saved, 'Start a forecast scenario', 'lines')
        self.say('Management', 'lines')
        plan = self.say('Option 1', 'lines')
        self.assertFalse(FactoryWork.objects.filter(definition=factory_forecast.DEFINITION).exists())
        tracking = self.offered(plan, 'Confirm start', 'lines')
        work = FactoryWork.objects.get(pk=tracking.started_work_id)
        self.assertEqual(work.definition, factory_forecast.DEFINITION)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        run = factory_forecast.calculation(work, self.room.actor)
        self.assertIsNotNone(run, work.finding)
        self.assertEqual(run.scenario_id, scenario.pk)
        progress = self.offered(tracking, 'Check progress', 'lines')
        packet = self.offered(progress, 'Show the review packet', 'lines')
        self.offered(packet, 'Approve', 'lines')
        self.say('Option 1', 'lines')
        review = self.say('I checked the opening cash, receipts and planned payments.', 'lines')
        self.assertFalse(ForecastReview.objects.exists())
        self.assertFalse(PublicationReceipt.objects.exists())
        decision = self.offered(review, 'Confirm approval', 'lines')
        self.assertEqual(ForecastReview.objects.get(run=run).evidence_id, self.review_proof.pk)
        forecast_helpers.released(self.room.actor, self.room.case, run)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        receipt = PublicationReceipt.objects.get(publication__factory_work=work, recipient=self.reader)
        version = receipt.publication.version
        self.assertEqual(version.template_id, self.template.pk)
        self.assertEqual(version.audience, 'management')
        self.assertEqual(receipt.payload_sha256, version.payload_sha256)
        progress = self.offered(decision, 'Check progress', 'lines')
        packet = self.offered(progress, 'Show the review packet', 'lines')
        # Follow the report suggestion after delivery. A repeat request must reopen the verified
        # version, never create a second draft or a second delivery for the same projection.
        self.offered(packet, f'Draft forecast report for run #{run.pk}', 'forecast_publication')
        report = self.say('Management', 'forecast_publication')
        self.assertEqual(report.operation['result']['status'], 'Delivered', report.answer)
        self.assertEqual(report.operation['state']['target'], version.pk)
        self.assertIn(f'#{receipt.pk}', report.answer)
        self.assertEqual(run.forecastbinding_set.count(), 1)
        packet = self.say(f'Could you review our cash forecast for work #{work.pk}?', 'lines')
        month = scenario.payload['months'][0]
        actuals = self.offered(packet, f'Show forecast actuals for work #{work.pk} in {month}', 'forecast_actuals')
        self.offered(actuals, 'Record actual', 'forecast_actuals')
        self.say('Skip', 'forecast_actuals')
        proposal = self.say('Option 1', 'forecast_actuals')
        self.assertFalse(ForecastActual.objects.exists())
        recorded = self.offered(proposal, 'Confirm forecast action', 'forecast_actuals')
        self.offered(recorded, 'Verify actual', 'forecast_actuals')
        for answer in ('Option 1', 'Finance', 'Option 1'):
            proposal = self.say(answer, 'forecast_actuals')
        checked = self.offered(proposal, 'Confirm forecast action', 'forecast_actuals')
        self.offered(checked, 'Match actual', 'forecast_actuals')
        for answer in ('Option 1', 'Option 1', '15', 'Option 1'):
            proposal = self.say(answer, 'forecast_actuals')
        self.assertFalse(ForecastMatch.objects.exists())
        reconciled = self.offered(proposal, 'Confirm forecast action', 'forecast_actuals')
        self.assertIn('Part matched', reconciled.answer)
        match = ForecastMatch.objects.get()
        self.assertEqual((match.item_key, match.amount), ('receipt-1', 15))
        self.assertEqual(match.actual_id, ForecastActual.objects.get().pk)
        self.assertEqual(PublicationReceipt.objects.get(publication__factory_work=work), receipt)
        self.assertEqual(self.room.turns.count(), len(self.prompts))
