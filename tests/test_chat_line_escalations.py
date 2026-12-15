"""Client decisions use the native request and leave communication review and sending separate."""
from django.test import TestCase

from apps.agents import chat_lines
from apps.core.services import add_evidence
from apps.documents.models import ControlledReview, Publication
from apps.identity.models import Grant
from apps.pmo.models import EscalationDecision
from apps.workflows import factory_escalation
from tests import test_factory_escalation as source
from tests.document_helpers import artifact
from tests.test_chat_lines import ask, conversation


class EscalationChat(TestCase):
    def setUp(self):
        self.native = source.FactoryEscalationTests()
        self.native.setUp()
        self.room = conversation(self.native.a, self.native.c, 'tola')

    def start(self, **kwargs):
        x = self.native
        x.start(**kwargs)
        x.advance()
        return ask(self.room, f'Show escalation decision for work #{x.w.pk}')

    def test_confirmed_client_request_and_exact_message_are_separate(self):
        x = self.native
        request = self.start()
        self.assertIn('ESC-001', request.answer)
        self.assertIn(x.r.note, request.answer)
        self.assertIn('Approve client escalation', request.suggestions)
        self.assertTrue(chat_lines.current(self.room, request.state))
        queue = ask(self.room, 'What escalations are waiting for me?', request)
        self.assertIn(f'Show escalation decision for work #{x.w.pk}', queue.suggestions, queue.answer)
        ambiguous = ask(self.room, 'Approve it', request)
        self.assertNotIn('confirmation', ambiguous.state)
        proposal = ask(self.room, 'Approve client escalation', request)
        self.assertIn('Confirm escalation approval', proposal.answer)
        self.assertIn(x.r.note, proposal.answer)
        self.assertIn('Blocking dependency', proposal.answer)
        again = ask(self.room, 'go ahead', proposal)
        self.assertFalse(EscalationDecision.objects.exists())
        receipt = ask(self.room, 'Confirm escalation approval', again)
        self.assertEqual(receipt.status, 'Recorded', receipt.answer)
        decision = x.r.decisions.get()
        self.assertEqual((decision.actor, decision.verdict, decision.delegated), (x.a, 'approve', False))
        self.assertIn(decision.role, proposal.answer)
        self.assertIn(f'decision #{decision.pk}', receipt.answer)
        self.assertFalse(chat_lines.current(self.room, proposal.state))
        self.assertFalse(ControlledReview.objects.exists())
        self.assertFalse(Publication.objects.exists())
        x.advance()
        message = ask(self.room, 'Show me the escalation message', receipt)
        self.assertIn('Recipients', message.answer)
        self.assertIn(x.recipient.username, message.answer)
        second = ask(self.room, 'Approve client escalation', message)
        self.assertNotIn('confirmation', second.state)
        self.assertFalse(ControlledReview.objects.exists())
        self.assertFalse(Publication.objects.exists())

    def test_changed_revision_and_edited_note_need_new_confirmation(self):
        x = self.native
        request = self.start()
        note = ask(self.room, 'Return client escalation', request)
        self.assertEqual(note.state.get('asking'), 'note', note.answer)
        first = ask(self.room, 'Confirm the deadline.', note)
        self.assertIn('Confirm escalation return', first.answer)
        add_evidence(x.a, x.c.pk, 'document', 'New facts for this decision', 'synthetic:new')
        self.assertFalse(chat_lines.current(self.room, first.state))
        changed = ask(self.room, 'Confirm escalation return', first)
        self.assertIn('details changed', changed.answer)
        edited = ask(self.room, 'Change note to Confirm the owner and deadline.', changed)
        self.assertIn('Confirm the owner and deadline.', edited.answer)
        self.assertFalse(EscalationDecision.objects.exists())
        receipt = ask(self.room, 'Confirm escalation return', edited)
        self.assertEqual(receipt.status, 'Recorded', receipt.answer)
        row = x.r.decisions.get()
        self.assertEqual((row.verdict, row.note), ('return', 'Confirm the owner and deadline.'))
        self.assertFalse(Publication.objects.exists())

    def test_de_escalation_requires_its_own_direction_and_explicit_role(self):
        request = self.start(direction='de_escalate')
        self.assertIn('Reject client de-escalation', request.suggestions, request.answer)
        wrong = ask(self.room, 'Reject client escalation', request)
        self.assertNotIn('confirmation', wrong.state)
        role = ask(self.room, 'Reject client de-escalation; role: CEO; note: Still blocked.', request)
        self.assertEqual(role.state.get('asking'), 'role', role.answer)
        selected = ask(self.room, 'Option 1', role)
        self.assertIn('Confirm de-escalation rejection', selected.answer)
        receipt = ask(self.room, 'Confirm de-escalation rejection', selected)
        self.assertEqual(receipt.status, 'Recorded', receipt.answer)
        decision = self.native.r.decisions.get()
        self.assertEqual((decision.verdict, decision.note), ('reject', 'Still blocked.'))
        self.assertNotEqual(decision.role, 'CEO')

    def test_access_loss_blocks_a_previously_offered_decision(self):
        x = self.native
        request = self.start()
        proposal = ask(self.room, 'Approve client escalation', request)
        Grant.objects.filter(case=x.c, user=x.a, action='issue.read').update(active=False)
        self.assertFalse(chat_lines.current(self.room, proposal.state))
        result = ask(self.room, 'Confirm escalation approval', proposal)
        self.assertNotIn('confirmation', result.state)
        self.assertNotIn(x.r.note, result.answer)
        self.assertFalse(EscalationDecision.objects.exists())

    def test_internal_request_has_no_client_decision(self):
        request = self.start(target='PMO')
        self.assertNotIn('Approve client escalation', request.suggestions)
        wrong = ask(self.room, 'Approve client escalation', request)
        self.assertNotIn('confirmation', wrong.state)
        self.assertFalse(EscalationDecision.objects.exists())

    def test_a_nomination_without_current_action_access_is_not_a_decision(self):
        x = self.native
        request = self.start()
        proposal = ask(self.room, 'Approve client escalation', request)
        Grant.objects.filter(case=x.c, user=x.a, action='issue.escalation_decide').update(active=False)
        self.assertFalse(chat_lines.current(self.room, proposal.state))
        result = ask(self.room, 'Confirm escalation approval', proposal)
        self.assertNotIn('Approve client escalation', result.suggestions)
        self.assertFalse(EscalationDecision.objects.exists())

    def test_returned_message_can_request_a_new_draft_without_reusing_approval(self):
        x = self.native
        artifact(x.a, x.c, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, x.owner)
        self.start()
        x.decision()
        x.advance()
        old = factory_escalation.document(x.w)
        x.review('return')
        x.advance()
        message = ask(self.room, f'Show escalation message for work #{x.w.pk}')
        self.assertIn('Rewrite escalation message', message.suggestions, message.answer)
        proposal = ask(self.room, 'Rewrite escalation message; reason: Lead with the date.', message)
        self.assertIn('Lead with the date.', proposal.answer)
        self.assertIn(old.reviews.get().note, proposal.answer)
        result = ask(self.room, 'Confirm escalation rewrite', proposal)
        self.assertEqual(result.status, 'Draft requested', result.answer)
        x.advance()
        self.assertNotEqual(factory_escalation.document(x.w).pk, old.pk)
        self.assertEqual(old.reviews.get().verdict, 'return')
        self.assertFalse(Publication.objects.exists())
