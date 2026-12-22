"""Signed SOW, plan, PMO handoff, Finance conversation and the existing invoice start on PostgreSQL."""
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.agents import assistant, chat_briefing, chat_invoice_readiness as ready, chat_operations
from apps.agents.assistant_models import AssistantConversation
from apps.finance.models import Handoff, Invoice, InvoiceIssue, InvoiceNumber, InvoiceSend
from apps.identity.team_models import StaffMembership
from apps.pmo.services import complete_milestone
from apps.workflows.models import FactoryWork
from apps.workflows.services import run_once
from tests import test_invoicing_flow as flow
from tests.billing_helpers import evidence
from tests.helpers import admit_department, rev
from tests.signature_helpers import reaffirm_for


class InvoiceReadinessRouting(SimpleTestCase):
    def test_specific_questions_and_unambiguous_followups_only(self):
        room = SimpleNamespace(persona='chidi')
        for q in (ready.QUESTION, 'Milestones ready to invoice.', 'Anything completed we haven’t billed?',
                  "What's ready to prepare?", 'Which milestones are ready for billing?'):
            self.assertEqual(chat_operations._route(room, q, '', {}, []), 'briefing', q)
            self.assertFalse(chat_briefing.matches(SimpleNamespace(persona='tola'), q))
        for q in ('Prepare it', 'Prepare item 2', 'Next stages'):
            self.assertEqual(chat_operations._route(room, q, 'briefing', {'mode': ready.MODE}, []), 'briefing', q)
            self.assertFalse(ready.request(q.lower(), {}))
        for q in ('show billing stages', 'prepare an invoice', 'approve the invoice', 'email invoice',
                  'what did we invoice', 'show unpaid invoices', 'prepare invoice #1531', 'quickbooks invoices'):
            self.assertFalse(ready.request(q, {'mode': ready.MODE}))


class InvoiceReadiness(TestCase):
    invoice = flow.InvoicingFlowTests.invoice

    @classmethod
    def setUpTestData(cls):
        today = timezone.localdate()
        cls.start = today + timedelta(days=7 - today.weekday())
        cls.data, cls.coverage = flow.InvoicingFlowTests().ready(cls.start)
        cls.actor, cls.case = cls.data['actor'], cls.data['case']
        cls.lead, _ = admit_department(cls.actor, cls.case, 'finance-lead')
        # Finance admission changes the project's role assignments. The original PM
        # re-attests the same SOW and PRD before any milestone can be completed.
        reaffirm_for(cls.actor, cls.case)
        cls.room = AssistantConversation.objects.create(case=cls.case, actor=cls.lead, persona='chidi', scope='department')

    def ask(self, text, tool='briefing'):
        turn = assistant.reserve(self.lead, self.room.pk, uuid4(), text)
        self.assertEqual(turn.status, 'answered', text)
        self.assertEqual(turn.operation['tool'], tool, turn.answer)
        return turn

    def complete(self, name, *, deliver=True):
        proof = evidence(self.actor, self.case, 'completion', f'Client confirmed {name}.')
        complete_milestone(self.actor, self.case.pk, name, proof.pk, rev(self.case))
        if deliver:
            run_once(case_id=self.case.pk)

    def work(self):
        return FactoryWork.objects.filter(case=self.case, definition='pmo-finance/v1')

    def assert_no_delivery(self):
        self.assertFalse(InvoiceIssue.objects.exists())
        self.assertFalse(InvoiceNumber.objects.exists())
        self.assertFalse(InvoiceSend.objects.exists())

    def test_signing_is_ready_not_a_completed_milestone_and_cancel_does_not_start(self):
        initial = self.ask(ready.QUESTION)
        self.assertIn('Contract signed', initial.answer)
        from apps.agents.chat_dialogue import _facts
        billing = _facts(self.room, '', 'invoice')
        self.assertIn('NGN 6,237,000.00', ' '.join(billing['ready_to_bill']))
        self.assertEqual(billing['matching_or_recent'], [])
        self.assertIn('NGN 6,237,000.00', initial.answer)
        self.assertIn('Planned end ' + ready.say_day(self.start + timedelta(days=32)), initial.answer)
        self.assertNotIn('Designs approved', initial.answer)
        self.assertTrue(chat_operations.verified(initial))
        proposal = self.ask('Prepare it', 'lines')
        self.assertIn('Confirm start', proposal.answer)
        self.assertIn('NGN 6,237,000.00', proposal.answer)
        self.assertEqual(proposal.operation['state']['values'], {'coverage_id': self.coverage.pk, 'mode': 'signing'})
        self.assertTrue(chat_operations.verified(proposal))
        self.ask('Cancel', 'lines')
        self.assertFalse(self.work().exists())
        self.assertFalse(Invoice.objects.exists())
        self.assert_no_delivery()
        milestones = self.ask('Milestones ready to invoice.')
        self.assertNotIn('Contract signed', milestones.answer)
        self.assertNotIn('Prepare item 1', milestones.operation['result']['suggestions'])

    def test_personal_briefing_offers_preparation_without_becoming_the_approval(self):
        before = self.ask('What do I have left to do?')
        self.assertIn('Ready to prepare an invoice', before.answer)
        self.assertIn(ready.QUESTION, before.operation['result']['suggestions'])
        self.assertIsNone(before.started_work_id)
        self.assertFalse(self.work().exists())
        self.invoice(self.data, self.coverage, None, 'DRAFT-AFTER-BRIEFING')
        self.assertFalse(chat_operations.verified(before))
        after = self.ask('What do I have left to do?')
        self.assertNotIn('Ready to prepare an invoice', after.answer)
        self.assert_no_delivery()

    def test_real_handoff_is_required_and_exact_stage_starts_only_on_confirmation(self):
        self.complete('Designs approved')
        self.complete('UAT passed', deliver=False)
        waiting = self.ask("Anything completed we haven't billed?")
        self.assertIn('Needs checking', waiting.answer)
        self.assertNotIn('Prepare item 1', waiting.operation['result']['suggestions'])
        run_once(case_id=self.case.pk)
        handoff = Handoff.objects.get(case=self.case)
        self.assertFalse(chat_operations.verified(waiting))
        current = self.ask('What can we invoice now?')
        self.assertIn('Ready to prepare', current.answer)
        self.assertIn('UAT passed', current.answer)
        self.assertIn('NGN 8,316,000.00', current.answer)
        self.assertNotIn('Designs approved', current.answer)
        ambiguous = self.ask('Prepare it')
        self.assertIn('Prepare item 2', ambiguous.operation['result']['suggestions'])
        proposal = self.ask('Prepare item 2', 'lines')
        self.assertTrue(chat_operations.verified(proposal))
        self.assertEqual(proposal.operation['state']['values'],
                         {'mode': 'completion', 'coverage_id': self.coverage.pk, 'handoff_id': handoff.pk})
        self.assertFalse(self.work().exists())
        receipt = self.ask(chat_operations.review_command(proposal), 'lines')
        work = self.work().get()
        self.assertEqual(receipt.started_work_id, work.pk, receipt.answer)
        self.assertEqual((work.request['position'], work.request['handoff']), (1, handoff.pk))
        self.assertFalse(chat_operations.verified(proposal))
        checked = self.ask('Milestones ready to invoice')
        self.assertIn('Preparation started', checked.answer)
        self.assertNotIn('Prepare item 1', checked.operation['result']['suggestions'])
        self.assert_no_delivery()

    def test_draft_waits_for_approval_has_no_number_and_is_never_offered_again(self):
        before = self.ask(ready.QUESTION)
        proposal = self.ask('Prepare it', 'lines')
        self.invoice(self.data, self.coverage, None, 'DRAFT-SIGNING')
        self.assertFalse(chat_operations.verified(before))
        self.assertFalse(chat_operations.verified(proposal))
        stale = self.ask(chat_operations.review_command(proposal), 'lines')
        self.assertIsNone(stale.started_work_id)
        checked = self.ask(ready.QUESTION)
        self.assertIn('Draft', checked.answer)
        self.assertIn('No invoice number yet', checked.answer)
        self.assertNotIn('DRAFT-SIGNING', checked.answer)
        self.assertNotIn('Prepare item 1', checked.operation['result']['suggestions'])
        self.assertEqual(self.work().count(), 1)
        self.assert_no_delivery()

    def test_changed_page_and_current_access_block_old_choices(self):
        old = self.ask(ready.QUESTION)
        self.complete('UAT passed')
        stale = self.ask('Prepare it')
        self.assertNotIn('confirmation', stale.operation['state'])
        self.assertFalse(chat_operations.verified(old))
        current = self.ask('Milestones ready to invoice')
        scope = chat_briefing._scope(self.room)
        denied = ready.reply(self.room, scope.none(), 'what can we invoice now', {})
        self.assertFalse(denied.metrics or denied.links)
        self.assertNotIn('UAT passed', denied.answer)
        self.assertFalse(ready.current(self.room, scope.none(), current.operation['state']))
        StaffMembership.objects.filter(user=self.lead, case=self.case).update(active=False)
        self.assertFalse(chat_operations.verified(current))
        self.assertFalse(self.work().exists())
