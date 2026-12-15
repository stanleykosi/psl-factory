"""Pricing and review roles for existing responses with current native adjustment limits."""
from django.test import TestCase

from apps.agents import chat_lines
from apps.pmo.costing_models import CostingBinding
from apps.pmo.models import CommercialDecision, RFPSubmission
from apps.workflows import factory, factory_rfp
from tests import factory_rfp_helpers as bids
from tests.helpers import admit_department
from tests.test_chat_lines import ask, conversation


class PriceControls(TestCase):
    def test_finance_proposal_and_lead_decision_without_access_to_pmo_answers(self):
        work, _, _ = bids.final_costing_wait(adjustable=True)
        lead, member = admit_department(work.actor, work.case, 'finance-lead', member=True)
        room = conversation(member, work.case, 'chidi')
        view = ask(room, f'Show bid pricing for work #{work.pk}')
        self.assertIn('Propose bid price change', view.suggestions, view.answer)
        check = ask(room, 'Propose bid price change; price line: output:cost; amount: 70.25; reason: Revised installation estimate.', view)
        self.assertIn('Confirm price proposal', check.answer)
        proposal = ask(room, 'Confirm price proposal', check)
        self.assertEqual(proposal.status, 'Recorded', proposal.answer)
        denied = ask(room, 'Approve bid price change; reason: Own request', proposal)
        self.assertEqual(denied.status, 'On hold')
        self.assertFalse(chat_lines.matches(room, 'Show bid answers'))
        head = conversation(lead, work.case, 'chidi')
        check = ask(head, 'Approve bid price change; reason: Checked the revised installation cost.')
        self.assertIn('20.00 → 70.25', check.answer)
        self.assertIn('Confirm price approval', check.answer)
        self.assertTrue(chat_lines.current(head, check.state))
        decision = ask(head, 'Confirm price approval', check)
        self.assertEqual(decision.status, 'Recorded', decision.answer)
        self.assertFalse(chat_lines.current(head, check.state))
        work.refresh_from_db()
        source = factory_rfp.inputs(work)['sources']['costing']
        self.assertEqual(CostingBinding.objects.get(costing_id=source).run.result['values'][0]['value'], '70.25')

    def test_final_approval_exposes_actual_calculation_and_does_not_submit(self):
        work, response, run = bids.final_costing_wait()
        room = conversation(work.actor, work.case, 'tola')
        card = ask(room, f'Show bid review for work #{work.pk}')
        self.assertIn('Approve bid review', card.suggestions, card.answer)
        check = ask(room, 'Approve bid review; role: CEO; note: Confirmed the reviewed figures and scope.', card)
        self.assertIn('Confirm approval', check.answer)
        for amount in run.result['values']:
            self.assertIn(amount['value'], check.answer)
        approved = ask(room, 'Confirm approval', check)
        self.assertEqual(approved.work_id, work.pk, approved.answer)
        self.assertTrue(CommercialDecision.objects.filter(revision=response.commercial, role='CEO', verdict='approve').exists())
        self.assertFalse(RFPSubmission.objects.filter(response=response).exists())

    def test_pmo_response_checks_before_costing(self):
        data = bids.configured()
        work = bids.start(data)
        factory.run_until_wait(work.pk)
        response = factory_rfp.response_for(work)
        room = conversation(work.actor, work.case, 'tola')
        for role in ('Engineering Lead', 'PMO Lead'):
            check = ask(room, f'Approve bid response for work #{work.pk}; role: {role}; note: Checked the exact response.')
            self.assertIn('Confirm approval', check.answer)
            self.assertIn('Cited coverage', check.answer)
            approved = ask(room, 'Confirm approval', check)
            self.assertEqual(approved.work_id, work.pk, approved.answer)
            self.assertTrue(response.reviews.filter(role=role, verdict='approve').exists())
        self.assertFalse(response.commercial.decisions.exists())
