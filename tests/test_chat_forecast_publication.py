"""F43 chat-only publication decisions, real controlled delivery and receipt verification."""
from types import SimpleNamespace

from django.test import TestCase

from apps.agents import chat_forecast_publication as chat
from apps.agents.chat_operations import _route
from apps.documents.delivery import run_publication_once
from apps.documents.models import Publication, PublicationReceipt
from apps.finance.models import ForecastBinding
from apps.identity.models import Grant
from tests import forecast_helpers
from tests.test_group_forecast import configured


class ForecastPublicationChatTests(TestCase):
    def caller(self, actor, case, run):
        self.c = SimpleNamespace(pk=1, actor=actor, case=case, case_id=case.pk, scope='project', persona='chidi')
        self.state = {}
        self.index = 0
        self.opener = f'Draft forecast report for run #{run.pk}'

    def say(self, *messages):
        for message in messages:
            self.index += 1
            active = 'forecast_publication' if self.state else ''
            self.assertEqual(_route(self.c, message, active, self.state, []), 'forecast_publication', message)
            reply = chat.handle(self.c, message, self.state, str(self.index), hint={'confirm': True})
            self.state = reply.state
            for secret in ('RESTRICTED_X', 'PRIVATE_X', 'SECRET_X'):
                self.assertNotIn(secret, reply.answer)
        return reply

    def test_management_draft_publish_verify_and_reopen_without_duplicate(self):
        actor, case, _ = forecast_helpers.fixture()
        run = forecast_helpers.run(actor, case)
        forecast_helpers.review(actor, case, run)
        _, recipient = forecast_helpers.publication(actor, case)
        self.caller(actor, case, run)
        proposal = self.say(self.opener, 'Management', 'Option 1')
        self.assertIn(chat.CONFIRM, proposal.suggestions)
        self.assertFalse(ForecastBinding.objects.exists())
        draft = self.say(chat.CONFIRM)
        self.assertIn(chat.PUBLISH, draft.suggestions)
        self.assertIn(recipient.username, self.say(chat.PUBLISH).answer)
        self.assertFalse(Publication.objects.exists())
        queued = self.say(chat.CONFIRM)
        self.assertEqual(queued.status, 'Awaiting receipts', queued.answer)
        self.assertFalse(PublicationReceipt.objects.exists())
        run_publication_once(case_id=case.pk)
        receipt = PublicationReceipt.objects.get(recipient=recipient)
        delivered = self.say(f'Show forecast report version #{receipt.publication.version_id}')
        self.assertEqual(delivered.status, 'Delivered', delivered.answer)
        self.assertIn(f'#{receipt.pk}', delivered.answer)
        self.assertEqual(self.say(self.opener, 'Management').status, 'Delivered')
        self.assertEqual(ForecastBinding.objects.count(), 1)
        self.assertEqual(Publication.objects.count(), 1)

    def test_group_separate_review_exact_projection_and_destination(self):
        actor, case, run, recipient, *_ = configured()
        self.caller(actor, case, run)
        draft = self.say(self.opener, 'Group', 'Option 1', chat.CONFIRM)
        self.assertIn('Approve disclosure', draft.suggestions, draft.answer)
        self.assertNotIn(chat.PUBLISH, draft.suggestions)
        decision = self.say('Approve disclosure', 'Finance', 'Reviewed the exact disclosure and recipient.')
        self.assertIn(recipient.username, decision.answer)
        self.assertIn(chat.PUBLISH, self.say(chat.CONFIRM).suggestions)
        self.assertFalse(Publication.objects.exists())
        queued = self.say(chat.PUBLISH, chat.CONFIRM)
        self.assertEqual(queued.status, 'Awaiting receipts', queued.answer)
        run_publication_once(case_id=case.pk)
        receipt = PublicationReceipt.objects.get(recipient=recipient)
        self.assertEqual(self.say(queued.suggestions[0]).status, 'Delivered')
        self.assertEqual(receipt.payload_sha256, receipt.publication.version.payload_sha256)

    def test_revoked_recipient_stops_confirmation(self):
        actor, case, run, recipient, *_ = configured()
        self.caller(actor, case, run)
        self.say(self.opener, 'Group', 'Option 1', chat.CONFIRM, 'Approve disclosure', 'Finance',
                 'Reviewed disclosure.', chat.CONFIRM, chat.PUBLISH)
        Grant.objects.filter(case=case, user=recipient, action='document.receive:group').update(active=False)
        self.assertEqual(self.say(chat.CONFIRM).status, 'Check required')
        self.assertFalse(Publication.objects.exists())
