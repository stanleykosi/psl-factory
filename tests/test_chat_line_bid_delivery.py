"""An existing work item's independent client pack, submission, response and one original synthetic message."""
from django.test import TestCase

from apps.pmo.models import RFPFollowupDispatch, RFPSubmission
from apps.pmo import rfp_messages
from apps.workflows import factory
from tests import factory_rfp_helpers as bids, test_rfp_messages
from tests.test_chat_lines import ask, conversation


class BidDelivery(TestCase):
    def setUp(self):
        data = bids.configured()
        test_rfp_messages.configured(data)
        self.data = data
        self.work = bids.start(data)
        self.response, self.document = bids.reviewed_document(data, self.work)
        self.room = conversation(data['actor'], data['case'], 'tola')

    def test_approved_packet_to_single_verified_message_and_recorded_award(self):
        card = ask(self.room, f'Show bid submission for work #{self.work.pk}')
        self.assertIn('Submit approved bid', card.suggestions, card.answer)
        check = ask(self.room, 'Submit approved bid', card)
        self.assertIn('Confirm bid submission', check.answer)
        self.assertFalse(RFPSubmission.objects.filter(response=self.response).exists())
        ready = ask(self.room, 'Confirm bid submission', check)
        self.assertEqual(ready.work_id, self.work.pk, ready.answer)
        factory.run_until_wait(self.work.pk)
        submission = self.response.submissions.get()
        read = ask(self.room, 'Show bid submission', ready)
        self.assertIn('Submitted at', read.answer)
        unknown = ask(self.room, 'Record submission outcome; outcome: Unknown; observed at: now; '
                      'role: Client; note: No customer reply; reminder: No reminder; evidence: skip', read)
        self.assertIn('Confirm submission outcome', unknown.answer)
        current = ask(self.room, 'Confirm submission outcome', unknown)
        self.assertEqual(current.work_id, self.work.pk, current.answer)
        self.assertEqual(submission.outcomes.get().result, 'unknown')
        proposal = ask(self.room, 'Start a bid follow-up', current)
        self.assertIn('Confirm follow-up draft', proposal.answer)
        draft = ask(self.room, 'Draft bid follow-up', current)
        drafted = ask(self.room, 'Confirm follow-up draft', draft)
        self.assertEqual(drafted.work_id, self.work.pk, drafted.answer)
        wording = 'Please let us know whether the sample bid needs any clarification.'
        review = ask(self.room, 'Review bid follow-up; message: ' + wording, drafted)
        self.assertIn('Confirm follow-up review', review.answer)
        reviewed = ask(self.room, 'Confirm follow-up review', review)
        self.assertEqual(reviewed.work_id, self.work.pk, reviewed.answer)
        release = ask(self.room, 'Send bid follow-up; route: customer_followup', reviewed)
        self.assertIn('Confirm follow-up release', release.answer)
        self.assertIn(wording, release.answer)
        self.assertFalse(RFPFollowupDispatch.objects.exists())
        sent = ask(self.room, 'Confirm follow-up release', release)
        self.assertEqual(sent.work_id, self.work.pk, sent.answer)
        dispatch = RFPFollowupDispatch.objects.get()
        self.assertEqual(dispatch.payload['body'], wording)
        self.assertTrue(rfp_messages.run_once(dispatch.pk))
        self.assertFalse(rfp_messages.run_once(dispatch.pk))
        receipt = ask(self.room, 'Show bid follow-up', sent)
        self.assertIn('Delivered · Yes', receipt.answer)
        self.assertNotIn('Release bid follow-up', receipt.suggestions)
        proof = self.data['evidence']['rfp_outcome']
        proposal = ask(self.room, 'Record submission outcome; outcome: Won; observed at: now; role: Client; '
                       f'note: Actual award; amount: unknown; evidence: {proof.pk}', receipt)
        self.assertIn('Confirm submission outcome', proposal.answer)
        won = ask(self.room, 'Confirm submission outcome', proposal)
        self.assertEqual(won.work_id, self.work.pk, won.answer)
        self.assertEqual(submission.outcomes.latest('pk').result, 'won')
        factory.run_until_wait(self.work.pk)
        status = ask(self.room, 'Show bid outcomes', won)
        self.assertIn('Verified handoff', status.answer)
