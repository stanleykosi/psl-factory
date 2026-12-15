"""Real DOCX intake with quoted model suggestions, corrections and separate source attestation."""
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.agents import chat_lines
from apps.agents.upload_views import upload_file
from apps.pmo import rfp_intake_context
from apps.pmo.models import RFPIntake
from tests import test_bid_reader as bids
from tests.helpers import setup_case
from tests.test_chat_lines import ask, conversation
from tests.test_rfp_fresh_intake import delegated_scope, provision


class ReadBid(TestCase):
    def setUp(self):
        actor, case = setup_case()
        self.admin = get_user_model().objects.create_superuser('chat-bid-test-operator')
        self.authority = provision(self.admin, actor, delegated_scope(), tenant=case.tenant)
        self.room = conversation(actor, case, 'tola')
        blobs = {}
        self.enterContext(patch('adapters.case_uploads.put', side_effect=blobs.__setitem__))
        self.enterContext(patch('adapters.case_uploads.read', side_effect=lambda upload: blobs[upload.key]))
        self.file = upload_file(actor, case, bids.docx(bids.TEXT))
        self.enterContext(patch.dict(os.environ, OPENROUTER_MODEL='m', OPENROUTER_API_KEY='unused-test-key'))
        self.model = self.enterContext(patch('adapters.openrouter.completion', return_value=(bids.MODEL_READING, 'gen-1', 'm')))

    def request(self):
        first = ask(self.room, 'Read this bid document')
        self.assertEqual(first.upload_case_id, str(self.room.case_id), first.answer)
        proposal = ask(self.room, 'Attached', first, files=[self.file.pk])
        self.assertIn('Confirm bid reading', proposal.answer)
        self.assertTrue(chat_lines.needs_worker(self.room, 'Confirm bid reading', proposal.state))
        self.model.assert_not_called()
        self.assertFalse(RFPIntake.objects.exists())
        return proposal

    def test_quoted_fields_and_private_source_attestation_require_two_distinct_confirmations(self):
        reading = ask(self.room, 'Confirm bid reading', self.request())
        self.assertIn('Ibadan Dairies Ltd', reading.answer)
        self.assertIn('time missing', reading.answer)
        self.assertNotIn('a quote that is not in the document', reading.answer)
        self.assertTrue(chat_lines.current(self.room, reading.state))
        self.assertFalse(RFPIntake.objects.exists())
        prompt = ask(self.room, 'Use these details', reading)
        self.assertEqual(prompt.state.get('asking'), 'received_at', prompt.answer)
        due = ask(self.room, 'now', prompt)
        self.assertIn('without a time', due.answer)
        proposal = ask(self.room, 'Unknown', due)
        self.assertIn('Confirm bid and instructions', proposal.answer)
        self.assertIn('bids@ibadandairies.example', proposal.answer)
        corrected = ask(self.room, 'Change prospect to Ibadan Dairies Ltd', proposal)
        self.assertIn('Prospect · Ibadan Dairies Ltd', corrected.answer)
        still = ask(self.room, 'Confirm bid', corrected)
        self.assertFalse(RFPIntake.objects.exists())
        saved = ask(self.room, 'Confirm bid and instructions', still)
        self.assertEqual(saved.status, 'Recorded', saved.answer)
        row = RFPIntake.objects.get()
        self.assertTrue(chat_lines.current(self.room, saved.state))
        self.assertNotIn(row.rfp.reference, saved.answer)
        self.assertEqual(saved.state['flow'], 'bid_link')
        self.assertEqual(row.rfp.reference, 'IBD-RFP-2026-12')
        self.assertEqual((row.deadline_status, row.deadline_at), ('unknown', None))
        facts = rfp_intake_context.from_intake(row)
        self.assertEqual(facts.prospect_name, 'Ibadan Dairies Ltd')
        self.assertEqual((facts.submission_method, facts.submission_target), ('email', 'bids@ibadandairies.example'))
        self.model.assert_called_once()

    def test_no_provider_falls_back_to_manual_intake_without_reupload(self):
        request = self.request()
        self.model.side_effect = TimeoutError
        fallback = ask(self.room, 'Confirm bid reading', request)
        self.assertIn('Enter manually', fallback.suggestions, fallback.answer)
        prompt = ask(self.room, 'Enter manually', fallback)
        proposal = ask(self.room, 'bid reference: P-2026; project name: Ordering app; received at: now; deadline: unknown', prompt)
        self.assertIn('Confirm bid', proposal.answer)
        self.assertFalse(RFPIntake.objects.exists())
        done = ask(self.room, 'Confirm bid', proposal)
        self.assertEqual(done.status, 'Recorded', done.answer)
        self.assertFalse(rfp_intake_context.from_intake(RFPIntake.objects.get()).recorded)
        self.model.assert_called_once()

    def test_withdrawn_intake_authority_stops_the_model_call_and_hides_the_proposal(self):
        request = self.request()
        provision(self.admin, self.room.actor, delegated_scope(), tenant=self.room.case.tenant, enabled=False)
        self.assertFalse(chat_lines.current(self.room, request.state))
        result = ask(self.room, 'Confirm bid reading', request)
        self.assertEqual(result.status, 'Access required', result.answer)
        self.model.assert_not_called()
