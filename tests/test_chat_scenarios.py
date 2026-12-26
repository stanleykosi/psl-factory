"""Private scenario proposals against the real forecast service and project grants."""
import json
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from apps.agents import chat_scenarios as chat
from apps.agents.assistant_models import AssistantConversation
from apps.agents.upload_views import upload_file
from apps.finance.models import ForecastScenario
from apps.identity.models import Grant

from .billing_helpers import evidence
from .forecast_helpers import fixture, payload, review, run


class ScenarioChatTests(TestCase):
    def setUp(self):
        self.actor, self.case, _ = fixture(configured=False)
        self.room = AssistantConversation.objects.create(actor=self.actor, case=self.case, persona='chidi')

    def ask(self, question, prior=None, upload=None):
        state = json.loads(json.dumps(prior.state)) if prior else {}
        if upload:
            state['attachments'] = [upload.pk]
        self.assertTrue(chat.matches(question, state))
        return chat.handle(self.room, question, state, str(uuid4()))

    def proposal(self):
        value = payload(self.actor, self.case, amount=None)
        evidence(self.actor, self.case, 'forecast_input', json.dumps(value))
        pick = self.ask('Capture forecast scenario; reference: PLAN-1; reason: Revised receipts')
        proposal = self.ask('Option 1', pick)
        self.assertIn(chat.CONFIRM, proposal.suggestions, proposal.answer)
        self.assertIn('Unknown amounts · 1', proposal.answer)
        self.assertFalse(ForecastScenario.objects.exists())
        return proposal

    def test_explicit_capture_and_duplicate_confirmation(self):
        proposal = self.proposal()
        self.assertTrue(chat.current(self.room, proposal.state))
        saved = self.ask(chat.CONFIRM, proposal)
        self.assertEqual(saved.status, 'Saved', saved.answer)
        self.assertTrue(chat.current(self.room, saved.state))
        self.assertIsNone(ForecastScenario.objects.get().payload['items'][0]['amount'])
        self.assertFalse(chat.current(self.room, proposal.state))
        self.assertIn('changed', self.ask(chat.CONFIRM, proposal).answer)
        self.assertEqual(ForecastScenario.objects.count(), 1)

    def test_withdrawn_capture_grant(self):
        proposal = self.proposal()
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.forecast.capture').update(active=False)
        self.assertFalse(chat.current(self.room, proposal.state))
        self.assertEqual(self.ask(chat.CONFIRM, proposal).status, 'Check required')
        self.assertFalse(ForecastScenario.objects.exists())

    def test_unsupported_opening_rolls_back_uploaded_evidence(self):
        value = payload(self.actor, self.case)
        value['openings'][0]['amount'] = '900'
        raw = json.dumps(value).encode()
        pick = self.ask('Capture forecast scenario; reference: PLAN-2; reason: Updated cash')
        self.assertEqual(pick.upload_case_id, str(self.case.pk))
        with patch('adapters.case_uploads.put'), patch('adapters.case_uploads.read', return_value=raw):
            upload = upload_file(self.actor, self.case, SimpleUploadedFile('cash.txt', raw))
            proposal = self.ask('Attached', pick, upload)
            self.assertIn(chat.CONFIRM, proposal.suggestions, proposal.answer)
            held = self.ask(chat.CONFIRM, proposal)
        self.assertIn('Opening balance differs', held.answer)
        self.assertFalse(self.case.evidence.filter(kind='forecast_input').exists())
        self.assertFalse(ForecastScenario.objects.exists())

    def test_roll_forward_does_not_offer_stale_approval(self):
        from .forecast_helpers import actual, configure
        configure(self.actor, self.case)
        prior = run(self.actor, self.case)
        review(self.actor, self.case, prior)
        self.assertTrue(chat._current_parent(prior))
        actual(self.actor, self.case)
        self.assertIn('need an approved forecast', self.ask('Roll forward forecast').answer)

    def test_roll_forward_requires_approved_parent_and_fresh_opening(self):
        from .forecast_helpers import configure

        configure(self.actor, self.case)
        previous = timezone.localdate().replace(day=1) - timedelta(days=1)
        with patch('django.utils.timezone.localdate', return_value=previous):
            prior = run(self.actor, self.case)
            self.assertIn('need an approved forecast', self.ask('Roll forward forecast').answer)
            review(self.actor, self.case, prior)
        value = payload(self.actor, self.case)
        value['items'] = []
        value['rollover'] = [dict(key=item['key'], disposition='cancel', reason='Revised cash commitments')
                             for item in prior.scenario.payload['items']]
        evidence(self.actor, self.case, 'forecast_input', json.dumps(value))
        pick = self.ask('Roll forward forecast; reference: PLAN-3; reason: New month')
        proposal = self.ask('Option 1', self.ask('Option 1', pick))
        self.assertIn('cancel 2 assumptions', proposal.answer)
        saved = self.ask(chat.CONFIRM, proposal)
        self.assertEqual(saved.status, 'Saved', saved.answer)
        self.assertEqual(ForecastScenario.objects.get(reference='PLAN-3').parent_id, prior.pk)
