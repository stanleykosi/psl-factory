"""F45/F31 from private evidence through an authorised preparation receipt."""
import json
from types import SimpleNamespace

from django.test import TestCase

from apps.agents import chat_contract_terms as chat
from apps.agents.chat_operations import _route
from apps.finance.models import CoveragePreparationReceipt, CoveragePreparationRequest, CoverageTerms, Invoice
from tests.test_contract_coverage import ContractCoverageFixture, evidence


class ContractChatTests(ContractCoverageFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.caller(self.a)
        self.index = 0

    def caller(self, actor):
        self.conversation = SimpleNamespace(pk=actor.pk, actor=actor, case=self.c, case_id=self.c.pk,
                                            scope='project', persona='chidi')
        self.state = {}

    def say(self, *messages):
        for message in messages:
            self.index += 1
            active = 'contract_terms' if self.state else ''
            self.assertEqual(_route(self.conversation, message, active, self.state, []), 'contract_terms', message)
            reply = chat.handle(self.conversation, message, self.state, str(self.index), hint={'confirm': True})
            self.state = reply.state
        return reply

    def test_draft_validate_activate_assess_and_receipt_no_invoice(self):
        prior = self.terms(active=False)
        payload = dict(prior.payload, owner_id=self.a.pk)
        proof = evidence(self.a, self.c, 'coverage_terms', json.dumps({
            'coverage_id': self.cov.pk, 'register_id': prior.register_id, 'contract_id': prior.contract_id,
            'terms': payload}))
        proposed = self.say(f'Draft contract terms from evidence #{proof.pk}')
        self.assertIn(chat.CONFIRM, proposed.suggestions)
        self.assertEqual(CoverageTerms.objects.count(), 1)
        self.assertEqual(self.say(chat.CONFIRM).status, 'Draft')
        self.assertEqual(CoverageTerms.objects.count(), 2)
        self.assertEqual(self.say('Validate terms', str(self.decision.pk), chat.CONFIRM).status, 'Validated')
        self.assertEqual(self.say('Activate terms', str(self.decision.pk), chat.CONFIRM).status, 'Active')
        assessment = self.say('Assess coverage', '2026-11-07', chat.CONFIRM)
        self.assertIn('missing invoice', assessment.answer)
        proposal = self.say('Request preparation', 'Option 1', str(self.b.pk))
        self.assertIn(chat.CONFIRM, proposal.suggestions)
        self.assertFalse(CoveragePreparationRequest.objects.exists())
        self.assertEqual(self.say(chat.CONFIRM).status, 'Recorded')
        request = CoveragePreparationRequest.objects.get()
        opener = f'Show contract preparation #{request.pk}'
        self.assertEqual(self.say(opener).status, 'Check required')
        self.caller(self.b)
        self.assertEqual(self.say(opener, chat.CONFIRM).status, 'Received')
        self.assertFalse(CoveragePreparationReceipt.objects.get().payload['invoice_issued'])
        self.assertFalse(Invoice.objects.exists())

    def test_stale_review_and_lost_source_access(self):
        terms = self.terms(active=False)
        opener = f'Show contract terms #{terms.pk}'
        self.say(opener, 'Activate terms', str(self.decision.pk))
        self.grant('register', permissions=['read'])
        self.assertFalse(chat.current(self.conversation, self.state))
        self.assertEqual(self.say(chat.CONFIRM).status, 'Check required')
        self.assertEqual(terms.events.latest('pk').state, 'validated')
        self.grant('register', permissions=['capture'])
        self.assertEqual(self.say(opener).status, 'Check required')

    def test_cancelled_revocation_has_no_impact(self):
        terms = self.terms()
        self.say(f'Show contract terms #{terms.pk}', 'Revoke terms', str(self.decision.pk), 'Cancel')
        self.assertEqual(terms.events.latest('pk').state, 'active')
        self.assertFalse(chat.matches(chat.CONFIRM, self.state))
