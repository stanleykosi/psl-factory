"""Owner correspondence uses the native project, grants, review policy and original receipts."""
from copy import deepcopy

from django.test import TestCase

from adapters.issue_messages import SyntheticIssueMailbox
from apps.agents import chat_lines
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.pmo import issue_messages
from apps.pmo.issue_message_models import (
    IssueMessageAttempt, IssueMessageCancellation, IssueMessageDispatch, IssueMessageDraft,
    IssueMessageReceipt, IssueMessageReview, SyntheticIssueMessage,
)
from apps.workflows import factory_issues
from tests import test_issue_messages as source
from tests.test_chat_lines import ask, conversation


class Chasing(TestCase):
    def setUp(self):
        self.fixture = source.IssueMessageTests()
        self.fixture.setUp()
        x = self.fixture
        self.work, self.issue = x.work, x.issue
        factory_issues.sync_owner(self.work.pk)
        self.room = conversation(x.a, x.c, 'tola')
        self.proof = add_evidence(x.a, x.c.pk, 'document', 'Sample owner proof', 'synthetic:message')

    def prepare(self):
        panel = ask(self.room, f'Show issue details for work #{self.work.pk}')
        self.assertIn('Show owner messages', panel.suggestions, panel.answer)
        draft = ask(self.room, 'Chase the owner', panel)
        self.assertIn('Confirm owner draft', draft.answer)
        self.assertFalse(IssueMessageDraft.objects.exists())
        preview = ask(self.room, 'Confirm owner draft', draft)
        self.assertIn(self.issue.reference, preview.answer)
        self.assertIn('Approve owner message', preview.suggestions, preview.answer)
        self.assertTrue(chat_lines.current(self.room, preview.state))
        return preview

    def review(self, previous):
        decision = ask(self.room, 'Approve owner message; reason: Checked the exact request and team.', previous)
        self.assertEqual(decision.state.get('asking'), 'evidence_id', decision.answer)
        check = ask(self.room, 'Option 1', decision)
        self.assertIn(IssueMessageDraft.objects.latest('pk').body, check.answer)
        self.assertIn('Confirm wording approval', check.answer)
        self.assertFalse(IssueMessageReview.objects.exists())
        receipt = ask(self.room, 'Confirm wording approval', check)
        self.assertEqual(receipt.work_id, self.work.pk, receipt.answer)
        self.assertFalse(IssueMessageDispatch.objects.exists())
        return receipt

    def test_draft_edit_review_manual_send_and_evidence_leave_acknowledgement_open(self):
        rules = deepcopy(self.fixture.message_value)
        rules['routes'][0]['mode'] = 'manual_evidence'
        source.configure(self.fixture, **rules)
        preview = self.prepare()
        new = ask(self.room, 'Edit owner message; wording: Please confirm your next step.; reason: Clarify request.', preview)
        check = ask(self.room, 'Option 1', new)
        self.assertIn('Please confirm your next step.', check.answer)
        written = ask(self.room, 'Confirm wording edit', check)
        self.assertEqual(IssueMessageDraft.objects.count(), 2, written.answer)
        approved = self.review(written)
        release = ask(self.room, 'Release owner message', approved)
        self.assertIn('Please confirm your next step.', release.answer)
        self.assertIn('Manual with original proof', release.answer)
        no = ask(self.room, 'go ahead', release)
        self.assertFalse(IssueMessageDispatch.objects.exists())
        answer = ask(self.room, 'Confirm owner release', no)
        self.assertTrue(IssueMessageDispatch.objects.exists(), answer.answer)
        self.assertFalse(IssueMessageAttempt.objects.exists())
        panel = ask(self.room, 'Show owner messages', answer)
        self.assertIn('Begin manual owner send', panel.suggestions, panel.answer)
        prompt = ask(self.room, 'Begin manual owner send', panel)
        started = ask(self.room, 'Confirm manual send', prompt)
        self.assertEqual(IssueMessageAttempt.objects.count(), 1, started.answer)
        self.assertEqual(ask(self.room, 'Cancel owner send', started).status, 'On hold')
        facts = ask(self.room, 'Record owner receipt; result: Delivered; delivered at: now; reference: sample-receipt', started)
        self.assertEqual(facts.state.get('asking'), 'evidence_id', facts.answer)
        verify = ask(self.room, 'Option 1', facts)
        self.assertIn('Confirm owner receipt', verify.answer)
        self.assertFalse(IssueMessageReceipt.objects.exists())
        saved = ask(self.room, 'Confirm owner receipt', verify)
        self.assertEqual(saved.work_id, self.work.pk, saved.answer)
        self.assertEqual(IssueMessageReceipt.objects.get().source_evidence_id, self.proof.pk)
        self.issue.refresh_from_db()
        self.assertIsNone(self.issue.current.acknowledged_at)
        panel = ask(self.room, 'Show owner messages', saved)
        self.assertIn('sample-receipt', panel.answer)
        self.assertIn('Prepare owner reminder', panel.suggestions, panel.answer)
        check = ask(self.room, 'Prepare owner reminder', panel)
        self.assertIn('sample-receipt', check.answer)
        reminder = ask(self.room, 'Confirm owner draft', check)
        self.assertIn('Following up on our recorded owner request', reminder.answer)
        self.assertEqual(IssueMessageDraft.objects.latest('pk').kind, 'reminder')
        self.assertEqual(IssueMessageDispatch.objects.count(), 1)

    def test_role_change_and_sender_independence_overrule_confirmation(self):
        source.configure(self.fixture, independent_release=True)
        preview = self.prepare()
        approved = self.review(preview)
        result = ask(self.room, 'Release owner message', approved)
        self.assertEqual(result.status, 'On hold', result.answer)
        self.assertIn('Another authorised sender', result.answer)
        self.assertFalse(IssueMessageDispatch.objects.exists())
        panel = ask(self.room, 'Show owner messages', approved)
        self.assertTrue(chat_lines.current(self.room, panel.state))
        Grant.objects.filter(case=self.room.case, user=self.room.actor, action='issue.message.read').update(active=False)
        self.assertFalse(chat_lines.current(self.room, panel.state))

    def test_explicit_cancel_before_send_and_no_release_replay(self):
        dispatch = self.fixture.released()
        prompt = ask(self.room, f'Cancel owner send for work #{self.work.pk}; reason: Hold for clarification.')
        self.assertIn('Confirm send cancellation', prompt.answer)
        self.assertFalse(IssueMessageCancellation.objects.exists())
        saved = ask(self.room, 'Confirm send cancellation', prompt)
        self.assertEqual(saved.work_id, self.work.pk, saved.answer)
        self.assertEqual(IssueMessageCancellation.objects.get().dispatch_id, dispatch.pk)
        self.assertFalse(issue_messages.run_once(dispatch.pk))

    def test_unknown_acceptance_inspects_the_original_mailbox_only(self):
        class LostReply(SyntheticIssueMailbox):
            def deliver(self, dispatch):
                super().deliver(dispatch)
                raise TimeoutError

        dispatch = self.fixture.released()
        issue_messages.run_once(dispatch.pk, LostReply())
        self.assertFalse(IssueMessageReceipt.objects.exists())
        prompt = ask(self.room, f'Recover owner receipt for work #{self.work.pk}')
        self.assertIn('Confirm receipt lookup', prompt.answer)
        self.assertTrue(chat_lines.needs_worker(self.room, 'Confirm receipt lookup', prompt.state))
        answer = ask(self.room, 'Confirm receipt lookup', prompt)
        self.assertEqual(answer.work_id, self.work.pk, answer.answer)
        self.assertTrue(IssueMessageReceipt.objects.get(dispatch=dispatch).delivered)
        self.assertEqual(SyntheticIssueMessage.objects.count(), 1)
        self.assertEqual(IssueMessageAttempt.objects.count(), 1)

    def test_only_real_source_backed_team_reply_updates_the_register(self):
        prompt = ask(self.room, f'Record team reply for work #{self.work.pk}; responder: Sample engineer; channel: email; '
                     'reply time: now; source reference: message-17; note: Acknowledged; next action: Investigate.')
        self.assertEqual(prompt.state.get('asking'), 'evidence_id', prompt.answer)
        confirm = ask(self.room, 'Option 1', prompt)
        self.assertIn('Confirm team reply', confirm.answer)
        saved = ask(self.room, 'Confirm team reply', confirm)
        self.assertEqual(saved.work_id, self.work.pk, saved.answer)
        self.issue.refresh_from_db()
        self.assertIsNotNone(self.issue.current.acknowledged_at)
        self.assertFalse(IssueMessageReceipt.objects.exists())
