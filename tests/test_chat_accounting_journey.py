"""Cross-line journeys for Railway PostgreSQL using synthetic business evidence.

The staff intake uses the public assistant worker. Explicitly granted synthetic
reviewers exercise the private operation router or native chat forms. No provider,
accounting service, station or review decision is mocked.
"""
from datetime import timedelta
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone

from apps.agents import assistant, chat_operations
from apps.agents.assistant_models import AssistantConversation
from apps.core.models import Audit
from apps.finance.models import (
    FinanceAdjustment, FinanceBudget, FinancePerformance, FinancePerformanceDecision,
    FinanceReview, FinanceRun, FinancialImport,
)
from apps.workflows import factory, factory_ledger
from apps.workflows import factory_accounting_intake as intake
from apps.workflows.models import FactoryWork

from . import finance_analysis_helpers, ledger_helpers, test_factory_ledger
from .finance_performance_helpers import fixture_performance
from .helpers import admit_department
from .ledger_factory_provisional import install
from .test_chat_accounting import ask as accounting_turn
from .test_chat_lines import ask as line_turn, conversation
from .upload_helpers import stored_upload


class PrivateJourney(TestCase):
    def say(self, tool, text):
        # The synthetic preparer has explicit case grants, including review where
        # the configured test decision matrix permits it. Use the actual router.
        room = AssistantConversation.objects.select_for_update(of=('self',)).get(pk=self.room.pk)
        turn = chat_operations.reserve(room, uuid4(), text, [])
        self.assertIsNotNone(turn, text)
        self.assertEqual(turn.operation['tool'], tool, text)
        self.assertEqual(turn.status, 'answered', (text, turn.answer))
        return turn

    def confirm(self, tool, proposal, expected):
        self.assertEqual(proposal.operation['result']['suggestions'][0], expected, proposal.answer)
        return self.say(tool, chat_operations.review_command(proposal))


class LedgerJourney(TestCase):
    fixture_factory = staticmethod(ledger_helpers.fixture)
    setUp = test_factory_ledger.FactoryLedgerTests.setUp

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        install()

    def test_ledger_capture_requires_a_second_person_before_verification(self):
        case = self.f['case']
        preparer = conversation(self.f['actor'], case, 'chidi')
        proposal = line_turn(preparer, 'Record a ledger source')
        self.assertIn('Confirm start', proposal.suggestions, proposal.answer)
        self.assertFalse(FactoryWork.objects.filter(case=case).exists())
        started = line_turn(preparer, 'Confirm start', proposal)
        work = FactoryWork.objects.get(case=case, pk=started.work_id)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        record = factory_ledger.lineage(work)
        self.assertIsNotNone(record, work.finding)
        self.assertEqual(record.evidence_id, self.source.pk)
        observation = {k: record.payload[k] for k in (
            'provider', 'realm', 'entity', 'source_reference', 'target_reference', 'transaction_date',
            'accounting_period', 'treatment_evidence_id')}
        observation.update(state='found', observed_at=(timezone.now() - timedelta(seconds=1)).isoformat(),
                           incumbent_version='synthetic-observation')
        ledger_helpers.evidence(self.f, 'quickbooks_verification', observation)
        step = line_turn(preparer, f'Record ledger observation for work #{work.pk}')
        for reply in ('Option 1', 'Found', 'Confirm observation'):
            step = line_turn(preparer, reply, step)
        self.assertEqual(step.work_id, work.pk, step.answer)
        self.assertEqual(line_turn(preparer, 'Approve', step).status, 'On hold')
        reviewer = conversation(self.f['reviewer'], case, 'chidi')
        step = line_turn(reviewer, f'Show the review packet for work #{work.pk}')
        self.assertIn('Supplied observation · found', step.answer)
        step = line_turn(reviewer, 'Approve', step)
        if step.state.get('asking') == 'role':
            step = line_turn(reviewer, 'Finance', step)
        for text in ('Policy decision', 'Checked the exact supplied observation.', 'Confirm approval'):
            step = line_turn(reviewer, text, step)
        self.assertEqual(step.work_id, work.pk, step.answer)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertFalse(FinancialImport.objects.filter(case=case).exists())
        self.assertFalse(FinanceRun.objects.filter(case=case).exists())


class TrialBalanceJourney(TestCase):
    def test_staff_upload_hands_off_a_receipt_with_an_explicit_units_hold(self):
        owner, case, _, fixture, _, source, _, _ = finance_analysis_helpers.fixture()
        lead, _ = admit_department(owner, case, 'finance-lead')
        room = conversation(lead, case, 'chidi')
        upload = stored_upload(self, case, lead, 'trial-balance.csv', (fixture['csv'] + '\n').encode())
        message = (f'Upload a trial balance; entity: {source.entity}; period: 2026-10; '
                   f"currency: {source.batch.rows[0]['currency']}; basis: {source.accounting_basis}; "
                   f'extracted at: {source.extracted_at.isoformat()}; completeness: complete; '
                   f'control total: {source.control_total}; proof: {source.evidence_id}; reference: October-export')
        prompt = assistant.reserve(lead, room.pk, uuid4(), message)
        self.assertEqual(prompt.operation['result']['upload_case_id'], str(case.pk), prompt.answer)
        attached = assistant.reserve(lead, room.pk, uuid4(), 'Here is the ledger export.', file_upload_ids=[upload.pk])
        self.assertTrue(assistant.answer_claim(assistant.claim_turn(attached.pk), 'no-model-needed'))
        self.assertFalse(Audit.objects.filter(case=case, action=intake.RECEIPT).exists())
        key = uuid4()
        attached.refresh_from_db()
        command = chat_operations.review_command(attached)
        saved = assistant.reserve(lead, room.pk, key, command)
        self.assertTrue(assistant.answer_claim(assistant.claim_turn(saved.pk), 'no-model-needed'))
        receipt = assistant.reserve(lead, room.pk, key, command)
        audit = Audit.objects.get(case=case, action=intake.RECEIPT)
        self.assertEqual(receipt.operation['state']['receipt_id'], audit.pk)
        self.assertEqual(audit.data['request']['source_evidence_id'], source.evidence_id)
        self.assertIn('Confirm source units', receipt.operation['result']['suggestions'])
        self.assertFalse(FactoryWork.objects.filter(case=case).exists())
        self.assertFalse(FinanceRun.objects.filter(case=case).exists())


class AccountingJourney(PrivateJourney):
    def test_adjustment_to_mapping_to_staff_cost_preview(self):
        actor, case, proof, _, _, source, _, _ = finance_analysis_helpers.fixture()
        self.room = conversation(actor, case, 'chidi')
        for text in ('Capture a reporting adjustment', 'ADJ-1', 'Reclassification',
                     'direct_cost = 10 | shared_opex = -10', 'Reclassify the supplied costs.'):
            proposal = self.say('adjustments', text)
        self.confirm('adjustments', proposal, 'Confirm reporting adjustment')
        adjustment = FinanceAdjustment.objects.get(source=source)
        self.assertEqual(adjustment.evidence_id, proof['finance_adjustment'].pk)
        self.assertFalse(adjustment.financereview_set.exists())
        for text in (f'Review reporting adjustment #{adjustment.pk}', 'Approve',
                     'Checked both amounts against the schedule.'):
            proposal = self.say('adjustments', text)
        self.confirm('adjustments', proposal, 'Confirm adjustment review')
        self.assertEqual(FinanceReview.objects.get(adjustment=adjustment).verdict, 'approve')
        step = accounting_turn(self.room, 'Map a reviewed source')
        self.assertEqual(step.state.get('asking'), 'adjustment_ids', step.answer)
        step = accounting_turn(self.room, 'All listed', step)
        self.assertIn('Confirm mapping', step.suggestions, step.answer)
        self.assertFalse(FinanceRun.objects.filter(case=case).exists())
        mapped = accounting_turn(self.room, 'Confirm mapping', step)
        mapping = FinanceRun.objects.get(pk=mapped.state['mapping_id'], source=source, kind='mapping')
        self.assertEqual(mapping.request['adjustment_ids'], [adjustment.pk])
        self.assertEqual(mapping.result['source_control']['difference'], '0.00')
        self.assertFalse(mapping.result['ledger_posted'])
        offer = self.say('allocations', 'Share the other staff costs by headcount')
        result = self.confirm('allocations', offer, 'Confirm staff allocation')
        self.assertEqual(result.operation['result']['status'], 'Preview ready', result.answer)
        allocated = FinanceRun.objects.get(case=case, parent=mapping, kind='allocation')
        self.assertTrue(allocated.result['conservation']['staff_cost']['conserved'])
        self.assertFalse(allocated.result['ledger_posted'])

    def test_revised_budget_to_current_seal_comparison_and_decision(self):
        actor, case, _, _, _, _, _, _, sealed, old = fixture_performance()[:10]
        self.room = conversation(actor, case, 'chidi')
        for text in ('Capture budget version', old.reference, 'Monthly', 'now', 'accrual',
                     'Complete', 'Option 1', 'Option 1'):
            proposal = self.say('budget', text)
        self.confirm('budget', proposal, 'Confirm budget capture')
        budget = FinanceBudget.objects.get(case=case, reference=old.reference, number=old.number + 1)
        self.assertFalse(FinancePerformanceDecision.objects.filter(budget=budget).exists())
        for text in ('Review budget version', 'Option 1', 'Approve', 'Finance', 'Option 1',
                     'Checked the owner approval evidence.'):
            proposal = self.say('budget', text)
        self.confirm('budget', proposal, 'Confirm budget decision')
        approval = FinancePerformanceDecision.objects.get(budget=budget, verdict='approve')
        for text in ('Build BU comparison', '2026-10', 'Option 1'):
            step = self.say('performance', text)
        self.assertFalse(FinancePerformance.objects.filter(case=case).exists())
        result = self.confirm('performance', step, 'Confirm comparison')
        report = FinancePerformance.objects.get(case=case)
        self.assertEqual(report.request['period_ids'], [sealed.pk])
        self.assertEqual(report.request['budget_id'], budget.pk)
        self.assertEqual(report.snapshot['budget_review']['id'], approval.pk)
        self.assertEqual(report.result['company']['pbt']['variance'], '109.99')
        self.assertIn('109.99', result.answer)
        self.assertTrue(result.operation['result']['comparison']['rows'])
        for text in ('Review BU comparison', 'Option 1', 'Approve', 'Finance', 'Option 1',
                     'Verified the exact revised target.'):
            proposal = self.say('performance', text)
        self.confirm('performance', proposal, 'Confirm comparison decision')
        self.assertEqual(FinancePerformanceDecision.objects.get(performance=report).verdict, 'approve')
        self.assertFalse(report.result['ledger_posted'])
        self.assertFalse(report.result['historical_values_rewritten'])
