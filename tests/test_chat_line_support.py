"""Contract route selection, a controlled document and the Support recorder are separate authorities."""
from django.test import TestCase

from apps.agents import chat_lines
from apps.documents.models import Publication
from apps.identity.models import Grant
from apps.pmo import support_handover
from apps.pmo.models import DeliveryRecord
from apps.workflows import factory, factory_handover
from tests import test_factory_handover as packages, test_handover_replies as replies
from tests.test_chat_lines import ask, conversation
from tests.test_delivery import DeliveryFixture


class Contract(DeliveryFixture, TestCase):
    def test_pm_selects_terms_then_confirms_actual_receipt_only_after_release_and_archive(self):
        self.setup_delivery(contract_handover=True)
        room = conversation(self.actor, self.case, 'tola')
        view = ask(room, 'Show support terms')
        self.assertIn('Set support terms', view.suggestions, view.answer)
        check = ask(room, 'Set support terms; support required: yes; starts on: skip; '
                    'timing: After transition; duration: 30 days', view)
        self.assertIn('Confirm support terms', check.answer)
        self.assertIsNone(support_handover.selected(self.d))
        saved = ask(room, 'Confirm support terms', check)
        self.assertEqual(saved.status, 'Recorded', saved.answer)
        self.assertEqual(support_handover.selected(self.d).data['duration'], '30 days')
        blocked = ask(room, 'Confirm contractual support receipt', saved)
        self.assertEqual(blocked.status, 'On hold')
        self.accepted()
        self.archive()
        current = ask(room, 'Show support terms')
        self.assertIn('Confirm contractual support receipt', current.suggestions, current.answer)
        proposed = ask(room, 'Confirm contractual support receipt', current)
        self.assertIn('Confirm actual support receipt', proposed.answer)
        receipt = ask(room, 'Confirm actual support receipt', proposed)
        self.assertEqual(receipt.status, 'Recorded', receipt.answer)
        self.assertEqual(support_handover.status(self.d), 'received')


class Package(TestCase):
    def test_handover_review_does_not_publish(self):
        f = packages.setup(review=True)
        packages.ready(f)
        factory.run_until_wait(f.work.pk)
        room = conversation(f.actor, f.case, 'tola')
        view = ask(room, f'Review handover for work #{f.work.pk}')
        self.assertIn('Approve handover', view.suggestions, view.answer)
        proposal = ask(room, 'Approve handover; note: Reviewed the internal Support package.', view)
        self.assertIn('Confirm approval', proposal.answer)
        self.assertTrue(chat_lines.current(room, proposal.state))
        record = ask(room, 'Confirm approval', proposal)
        self.assertEqual(record.work_id, f.work.pk, record.answer)
        self.assertFalse(Publication.objects.filter(factory_work=f.work).exists())
        current = ask(room, 'Review handover', record)
        self.assertIn('Publish support handover', current.suggestions, current.answer)
        self.assertFalse(chat_lines.current(room, proposal.state))

    def test_configured_recorder_on_behalf_of_support_and_gap_correction(self):
        f = replies.prepare()
        replies.configure(f)
        Grant.objects.filter(case=f.case, user=f.actor, action='delivery.support_receive').update(active=False)
        room = conversation(f.actor, f.case, 'tola')
        card = ask(room, f'Show support replies for work #{f.work.pk}')
        self.assertIn('Record support reply', card.suggestions, card.answer)
        proposal = ask(room, 'Record support reply; outcome: gaps; role: PM; responder: Support lead; channel: email; '
                       'reply time: now; gaps: Missing restart instruction; note: Checked runbook against the reply; '
                       f'evidence: handover receipt v{f.reply_proof.version} #{f.reply_proof.pk}', card)
        self.assertIn('Confirm support reply', proposal.answer)
        saved = ask(room, 'Confirm support reply', proposal)
        self.assertEqual(saved.work_id, f.work.pk, saved.answer)
        record = DeliveryRecord.objects.get(dossier=f.d, kind='handover')
        self.assertEqual((record.actor_id, record.data['recipient_id']), (f.actor.pk, f.publisher.pk))
        self.assertEqual(record.data['status'], 'gaps')
        view = ask(room, 'Show support replies', saved)
        self.assertIn('Missing restart instruction', view.answer)
        new = f.evidence('support_document', 'Updated support instructions with the missing step.')
        step = ask(room, 'Correct handover sources', saved)
        for name in factory_handover.FIELDS:
            self.assertEqual(step.state.get('asking'), name, step.answer)
            step = ask(room, 'Option 1', step)
        self.assertEqual(step.state['values']['support_document'], new.pk)
        proposal = ask(room, 'Correct the missing runbook instruction.', step)
        self.assertIn('Confirm handover correction', proposal.answer)
        done = ask(room, 'Confirm handover correction', proposal)
        self.assertEqual(done.work_id, f.work.pk, done.answer)
        f.work.refresh_from_db()
        self.assertEqual(factory_handover.source(f.work, f.actor)[1]['inputs']['support_document'], new.pk)
        self.assertTrue(DeliveryRecord.objects.filter(pk=record.pk).exists())
