"""Project retrospectives, evidence and accountable follow-up through the native meeting records."""
from django.test import TestCase

from apps.agents import chat_lines as lines
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.pmo.models import ActionItem, Meeting, MeetingActionLink, MeetingVersion
from tests.helpers import setup_case
from tests.test_chat_lines import ask, conversation


class Retrospective(TestCase):
    def setUp(self):
        self.actor, self.case = setup_case()
        self.proof = add_evidence(self.actor, self.case.pk, 'meeting_notes', 'Reviewed the pilot.', 'retro-proof')
        self.room = conversation(self.actor, self.case, 'tola')

    def proposal(self):
        question = ('Record a project retrospective; reference: PILOT-1; held at: yesterday at 3 pm; '
                    'what went well: QA paired with support.; what went wrong: Late handoff.; '
                    'lessons for next projects: Start pairing earlier.; participants: human; evidence: retro-proof; '
                    'decisions: Pair during planning.')
        proposal = ask(self.room, question)
        self.assertIn('Confirm project retrospective', proposal.suggestions, proposal.answer)
        self.assertIn('QA paired with support.', proposal.answer)
        self.assertIn('Pair during planning.', proposal.answer)
        self.assertTrue(lines.current(self.room, proposal.state))
        return proposal

    def confirm(self, preview, phrase):
        self.assertIn(phrase, preview.suggestions, preview.answer)
        self.assertTrue(lines.current(self.room, preview.state))
        receipt = ask(self.room, phrase, preview)
        self.assertNotIn('asking', receipt.state, receipt.answer)
        self.assertTrue(lines.current(self.room, receipt.state), receipt.answer)
        return receipt

    def test_closure_input_revision_preserves_decisions_and_creates_separate_owner_action(self):
        missing = ask(self.room, 'Show project retrospective')
        self.assertIn('Record a project retrospective', missing.suggestions)
        proposal = self.proposal()
        ask(self.room, 'yes', proposal)
        self.assertFalse(Meeting.objects.exists())
        saved = self.confirm(proposal, 'Confirm project retrospective')
        first = MeetingVersion.objects.get()
        self.assertEqual(first.evidence_id, self.proof.pk)
        self.assertEqual(first.participant_ids, [self.actor.pk])
        self.assertIn('## Lessons for next projects\nStart pairing earlier.', first.summary)
        self.assertEqual(first.decisions[0]['evidence_id'], self.proof.pk)
        card = ask(self.room, 'Show project retrospective', saved)
        self.assertIn('Late handoff', card.answer)
        revised = ask(self.room, 'Revise project retrospective; what went well: Support and QA paired during planning.; '
                      'decisions: Keep current', card)
        self.assertIn('Pair during planning.', revised.answer)
        current = self.confirm(revised, 'Confirm retrospective revision')
        second = Meeting.objects.get().current
        self.assertEqual((second.number, second.decisions, second.participant_ids), (2, first.decisions, first.participant_ids))
        self.assertEqual(MeetingVersion.objects.count(), 2)
        self.assertIn('Support and QA paired during planning.', second.summary)
        self.assertIn('Start pairing earlier.', second.summary)
        self.assertIn('Late handoff.', second.summary)
        self.assertNotIn('QA paired with support.', second.summary)
        self.assertFalse(lines.current(self.room, saved.state))
        self.assertFalse(ActionItem.objects.exists())
        action = ask(self.room, 'Create a retrospective action; reference: FOLLOW-1; description: Schedule planning pair; '
                     'owner: human; due: tomorrow at noon; reason: Keep the pilot improvement', current)
        self.assertEqual(action.state.get('asking'), 'due_date', action.answer)
        preview = ask(self.room, 'tomorrow at 4 pm', action)
        recorded = self.confirm(preview, 'Confirm new action')
        item = ActionItem.objects.get()
        self.assertEqual(item.current.owner_id, self.actor.pk)
        self.assertEqual(item.meeting_id, first.meeting_id)
        self.assertEqual(MeetingActionLink.objects.get().item_id, item.pk)
        read = ask(self.room, 'Show this action', recorded)
        self.assertIn('Complete action', read.suggestions)
        complete = ask(self.room, 'Complete action; reason: Scheduled the pair; evidence: Meeting notes', read)
        self.confirm(complete, 'Confirm action')
        snapshot = ask(self.room, 'Show project retrospective')
        self.assertIn('FOLLOW-1', snapshot.answer)
        self.assertIn('completed', snapshot.answer)

    def test_link_existing_commitment_without_reassignment_or_new_meeting_version(self):
        self.confirm(self.proposal(), 'Confirm project retrospective')
        proposal = ask(self.room, 'Create a project action; reference: PILOT-TASK; description: Review handover; '
                       'owner: skip; due: skip; reason: Complete handover review; evidence: retro-proof')
        created = self.confirm(proposal, 'Confirm new action')
        before = ActionItem.objects.get()
        self.assertIsNone(before.current.owner_id)
        self.assertIsNone(before.current.due_at)
        self.assertFalse(MeetingActionLink.objects.exists())
        choose = ask(self.room, 'Link an action to the retrospective', created)
        self.assertIn('PILOT-TASK', choose.answer)
        link = ask(self.room, '1', choose)
        self.confirm(link, 'Confirm action link')
        self.assertEqual(ActionItem.objects.get().current_id, before.current_id)
        self.assertEqual(MeetingActionLink.objects.get().item_id, before.pk)
        self.assertEqual(MeetingVersion.objects.count(), 1)

    def test_role_and_revision_revocation_block_unseen_changes_and_emergency_routing_stays_separate(self):
        proposal = self.proposal()
        add_evidence(self.actor, self.case.pk, 'meeting_notes', 'Second record.', 'updated-record')
        self.assertFalse(lines.current(self.room, proposal.state))
        changed = ask(self.room, 'Confirm project retrospective', proposal)
        self.assertNotEqual(changed.status, 'Version saved')
        self.assertFalse(Meeting.objects.exists())
        Grant.objects.filter(user=self.actor, case=self.case, action='meeting.record').update(active=False)
        self.assertFalse(lines.current(self.room, proposal.state))
        self.assertNotIn('confirmation', ask(self.room, 'Confirm project retrospective', proposal).state)
        self.assertFalse(Meeting.objects.exists())
        for prompt in ('Approve retrospective', 'Reconcile retrospective', 'Show emergency retrospective'):
            self.assertEqual(lines.intent(self.room, prompt, {}), 'action')
        self.assertEqual(lines.intent(self.room, 'Start action', {}), 'project')
        self.assertEqual(lines.intent(self.room, 'Update closure retrospective', {}), 'action')
