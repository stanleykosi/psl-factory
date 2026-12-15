"""Leads run the agent steps of their own department's lines, and project managers hold theirs by project grant."""
from django.core.exceptions import PermissionDenied
from django.db import ProgrammingError, transaction
from django.test import TestCase

from apps.identity.models import Grant
from apps.identity.services import require
from tests.helpers import setup_case
from tests.process_role_helpers import role_accounts


class LeadRunActionTests(TestCase):
    def setUp(self):
        _, self.case = setup_case(username='lead-run-owner')
        self.people = role_accounts(self.case)

    def allowed(self, who, action):
        try:
            require(self.people[who], self.case, action)
        except PermissionDenied:
            return False
        return True

    def test_pmo_lead_runs_pmo_and_delivery_agent_steps_only(self):
        for action in ('agent.issues', 'agent.meetings', 'agent.delivery', 'agent.engagement'):
            self.assertTrue(self.allowed('pmo_head', action), action)
        for action in ('agent.ledger', 'finance.billing.prepare', 'agent.bu', 'agent.payroll', 'ppe.prepare'):
            self.assertFalse(self.allowed('pmo_head', action), action)

    def test_finance_lead_runs_finance_agent_steps_but_not_bu_totals_or_payroll(self):
        for action in ('agent.ledger', 'finance.billing.prepare'):
            self.assertTrue(self.allowed('finance_head', action), action)
        for action in ('agent.meetings', 'agent.delivery', 'agent.issues', 'agent.bu', 'agent.payroll'):
            self.assertFalse(self.allowed('finance_head', action), action)

    def test_invoice_decisions_are_specific_to_the_finance_head(self):
        for action in ('agent.ledger', 'agent.meetings', 'agent.bu', 'agent.payroll'):
            self.assertFalse(self.allowed('hr', action), action)
        for who in ('pmo_head', 'finance_head'):
            for action in ('finance.invoice.review', 'finance.invoice.issue', 'finance.invoice.deliver'):
                self.assertEqual(self.allowed(who, action), who == 'finance_head', (who, action))
            for action in ('finance.publish', 'payment.exception.decide'):
                self.assertFalse(self.allowed(who, action), (who, action))
        for action in ('delivery.closure_decide', 'document.publish'):
            self.assertFalse(self.allowed('finance_head', action), action)

    def test_unassigned_project_member_cannot_gain_agent_access_by_direct_grant(self):
        with self.assertRaisesMessage(ProgrammingError, 'This workspace uses exact staff assignments'), transaction.atomic():
            Grant.objects.create(case=self.case, user=self.people['pmo_member'], action='agent.meetings')
        for action in ('agent.meetings', 'agent.delivery', 'agent.issues', 'agent.ledger', 'agent.bu', 'agent.payroll'):
            self.assertFalse(self.allowed('pmo_member', action), action)
