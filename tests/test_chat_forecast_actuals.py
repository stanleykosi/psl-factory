"""Exercise the private chat form against the real forecast service and receipt chain."""
import json
from types import SimpleNamespace

from django.test import TestCase
from django.utils import timezone

from apps.agents import chat_forecast_actuals as chat
from apps.agents.chat_operations import _route
from apps.documents.models import PublicationReceipt
from apps.finance.models import ForecastActual, ForecastMatch
from apps.identity.models import Grant
from apps.workflows import factory_forecast
from tests import test_factory_forecast as factory_tests
from tests.billing_helpers import evidence
from tests.forecast_helpers import review


class ForecastActualChatTests(TestCase):
    def setUp(self):
        fixture = factory_tests.ForecastFactoryTests
        fixture.setUp(self)
        fixture.start(self)
        fixture.advance(self)
        review(self.actor, self.case, factory_forecast.calculation(self.work, self.actor))
        fixture.advance(self)
        self.receipt = PublicationReceipt.objects.get(publication__factory_work=self.work)
        self.c = SimpleNamespace(pk=1, actor=self.actor, case=self.case, case_id=self.case.pk,
                                 scope='project', persona='chidi')
        self.state = {}
        self.index = 0
        self.opener = f"Show forecast actuals for work #{self.work.pk} in {self.scenario.payload['months'][0]}"
        self.cash = {'entity': 'synthetic-company', 'account': 'account-1', 'currency': 'NGN',
                     'basis': 'gross_cash', 'source': 'supplied-source', 'transaction': 'TURN-1',
                     'direction': 'inflow', 'amount': '15', 'occurred_on': timezone.localdate().isoformat()}
        evidence(self.actor, self.case, 'forecast_actual', json.dumps(self.cash))

    def say(self, *messages):
        for message in messages:
            self.index += 1
            active = 'forecast_actuals' if self.state else ''
            self.assertEqual(_route(self.c, message, active, self.state, []), 'forecast_actuals', message)
            reply = chat.handle(self.c, message, self.state, str(self.index), hint={'confirm': True})
            self.state = reply.state
        return reply

    def test_capture_note_verify_match_reverse_preserves_original_receipt(self):
        evidence(self.actor, self.case, 'forecast_actual_verification', json.dumps(self.cash))
        evidence(self.actor, self.case, 'forecast_match', 'Exact synthetic reconciliation proof.')
        proposal = self.say(self.opener, 'Record actual', 'Skip', 'Option 1')
        self.assertIn(chat.CONFIRM, proposal.suggestions)
        self.assertFalse(ForecastActual.objects.exists())
        self.assertIn('awaiting verification', self.say(chat.CONFIRM).answer)
        note = self.say('Leave unmatched', 'Option 1', 'Option 1', 'Waiting for verification.', chat.CONFIRM)
        self.assertIn('1 note', note.answer)
        verify = self.say('Verify actual', 'Option 1', 'Finance', 'Option 1', chat.CONFIRM)
        self.assertIn('· verified', verify.answer)
        proposal = self.say('Match actual', 'Option 1', 'Option 1', '15', 'Option 1')
        self.assertIn(chat.CONFIRM, proposal.suggestions)
        self.assertFalse(ForecastMatch.objects.exists())
        self.assertIn('Part matched', self.say(chat.CONFIRM).answer)
        match = ForecastMatch.objects.get()
        self.assertEqual(match.amount, 15)
        result = self.say('Reverse match', 'Option 1', 'Option 1', 'Mapping correction.', chat.CONFIRM)
        self.assertIn('· reversed', result.answer)
        self.assertEqual(PublicationReceipt.objects.get(publication__factory_work=self.work), self.receipt)

    def test_reject_stale_proposal_and_revoked_grant(self):
        self.say(self.opener, 'Record actual', 'Skip', 'Option 1')
        evidence(self.actor, self.case, 'forecast_match', 'Later scoped evidence.')
        self.assertFalse(chat.current(self.c, self.state))
        self.assertIn('changed', self.say(chat.CONFIRM).answer)
        self.say(self.opener, 'Record actual', 'Skip', 'Option 1')
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.forecast.actual').update(active=False)
        self.assertEqual(self.say(chat.CONFIRM).status, 'Check required')
        self.assertFalse(ForecastActual.objects.exists())

    def test_other_month_cannot_capture_this_month_cash(self):
        other = f"Show forecast actuals for work #{self.work.pk} in {self.scenario.payload['months'][1]}"
        reply = self.say(other, 'Record actual', 'Skip', 'Option 1', chat.CONFIRM)
        self.assertEqual(reply.status, 'Check required')
        self.assertFalse(ForecastActual.objects.exists())
