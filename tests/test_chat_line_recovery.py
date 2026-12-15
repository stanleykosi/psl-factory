"""Human delivery observations and one-shot retries through native recovery."""
from unittest.mock import patch

from django.test import TestCase, TransactionTestCase

from adapters.publications import InternalPublicationAdapter
from apps.agents import chat_lines, specialist_coordination, specialist_packets
from apps.agents.specialist_models import SpecialistCoordination
from apps.agents.upload_views import upload_file
from apps.core.factory_api import work_proofs, work_tracking
from apps.documents import delivery
from apps.documents.models import Publication, PublicationReceipt
from apps.finance.models import Invoice, InvoiceIssue
from apps.workflows import factory, factory_handover, factory_progress
from tests.factory_helpers import fixture
from tests import test_specialist_loop as specialist
from tests.helpers import rev
from tests.test_bank_receipt_capture import pdf_file
from tests.test_chat_lines import ask, conversation
from tests.test_factory_handover import ready, setup


class UnseenReceipt(InternalPublicationAdapter):
    def deliver(self, job_id, fence):
        raise TimeoutError('Synthetic receipt unavailable')


class DeliveryRecovery(TestCase):
    def setUp(self):
        sample = setup(review=True)
        ready(sample)
        work = sample.work
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        version = factory_handover.document(work)
        factory_handover.review(sample.actor, work.pk, work.revision, rev(sample.case), version.pk,
                                'approve', 'Reviewed the exact synthetic package.')
        self.room = conversation(sample.actor, sample.case, 'tola')
        publish = ask(self.room, f'Publish support handover for work #{work.pk}')
        self.assertIn('Confirm support publication', publish.answer)
        reserved = ask(self.room, 'Confirm support publication', publish)
        self.assertEqual(reserved.work_id, work.pk, reserved.answer)
        self.publication = Publication.objects.get(factory_work=work)
        self.assertTrue(delivery.run_publication_once(UnseenReceipt(), case_id=work.case_id, job_id=self.publication.job.pk))
        self.work = work
        self.objects = {}
        self.enterContext(patch('adapters.case_uploads.put', side_effect=self.objects.__setitem__))
        self.enterContext(patch('adapters.case_uploads.read', side_effect=lambda proof: self.objects[proof.key]))
        self.doc = upload_file(sample.actor, sample.case, pdf_file('delivery-proof.pdf'))
        self.proofs = sample.case.evidence.filter(kind=work_proofs.KIND)
        self.records = sample.case.evidence.filter(kind=work_tracking.OBSERVATION_KIND)

    def proposal(self):
        current = ask(self.room, f'Check work #{self.work.pk}')
        self.assertIn('Record delivery observation', current.suggestions)
        prompt = ask(self.room, 'Record delivery observation', current)
        reason = ask(self.room, 'I can’t tell yet', prompt)
        upload = ask(self.room, 'The support mailbox has no receipt.', reason)
        self.assertEqual(upload.upload_case_id, str(self.work.case_id), upload.answer)
        preview = ask(self.room, 'Here is the document', upload, files=[self.doc.pk])
        self.assertIn('Confirm delivery observation', preview.answer)
        self.assertIn('delivery-proof.pdf', preview.answer)
        self.assertTrue(chat_lines.current(self.room, preview.state))
        self.assertTrue(chat_lines.needs_worker(self.room, 'Confirm delivery observation', preview.state))
        return preview

    def test_observation_is_neither_a_receipt_nor_a_second_send(self):
        preview = self.proposal()
        refused = ask(self.room, 'yes', preview)
        self.assertFalse(self.proofs.exists())
        self.assertFalse(self.records.exists())
        with patch.object(InternalPublicationAdapter, 'deliver', side_effect=AssertionError('No second send')):
            recorded = ask(self.room, 'Confirm delivery observation', refused)
            self.assertEqual(recorded.status, 'Observation recorded', recorded.answer)
            self.assertFalse(chat_lines.current(self.room, preview.state))
            audit = ask(self.room, 'Show delivery observations', recorded)
            self.assertIn('The support mailbox has no receipt.', audit.answer)
            second = ask(self.room, 'Record delivery observation; outcome: delivered; reason: Confirmed by Support', audit)
            self.assertEqual(second.state.get('asking'), 'proof_id', second.answer)
            check = ask(self.room, '1', second)
            self.assertIn('Confirm delivery observation', check.answer)
            updated = ask(self.room, 'Confirm delivery observation', check)
            self.assertEqual(updated.status, 'Observation recorded', updated.answer)
            self.assertEqual(self.proofs.count(), 1)
            self.assertEqual(self.records.count(), 2)
            self.assertFalse(PublicationReceipt.objects.filter(publication=self.publication).exists())
            self.publication.job.refresh_from_db()
            self.assertEqual(self.publication.job.status, 'unknown')

    def test_stale_subject_needs_fresh_confirmation_before_attaching(self):
        from apps.core.services import add_evidence
        preview = self.proposal()
        add_evidence(self.room.actor, self.work.case_id, 'requirements', 'A different check', 'test:changed')
        self.assertFalse(chat_lines.current(self.room, preview.state))
        again = ask(self.room, 'Confirm delivery observation', preview)
        self.assertIn('Confirm delivery observation', again.answer)
        self.assertFalse(self.proofs.exists())
        self.assertFalse(self.records.exists())


class InvoiceRecovery(specialist.LoopSetup, TransactionTestCase):
    # The compatibility fixture opts into old source reviews. Current P34 skips
    # them, so this path must only appear on a real, paused coordinator check.
    setUp = specialist.SpecialistLoopTests.setUp

    @patch.dict('os.environ', PSL_OPENROUTER_COORDINATION='1')
    def test_request_one_invoice_retry_after_indeterminate_provider_result(self):
        self.enterContext(patch.object(specialist_packets, 'no_source_review', return_value=frozenset()))
        data = fixture(tokens_per_call=650, username='specialist-source-preparer')
        self.actor, self.work = data['actor'], data['work']
        self.job = factory_progress.set_progress(self.actor, self.work.pk, self.work.revision, True, initial=True)
        self.assertEqual(self.reach_wait(), 'waiting')
        self.provider.side_effect = TimeoutError()
        self.assertTrue(specialist_coordination.run_once())
        self.assertEqual(self.reach_wait(), 'waiting')
        job = SpecialistCoordination.objects.get(packet__work=self.work, phase='route')
        self.assertEqual(job.status, 'uncertain')
        room = conversation(self.actor, data['case'], 'chidi')
        route = ask(room, f'Retry invoice source check for work #{self.work.pk}')
        self.assertIn('already have been charged', route.answer)
        check = ask(room, 'I reviewed the prior request and confirmed a fresh check is needed.', route)
        self.assertIn('Confirm invoice recheck', check.answer)
        self.assertTrue(chat_lines.current(room, check.state))
        refused = ask(room, 'go ahead', check)
        job.refresh_from_db()
        self.assertEqual(job.attempts, 1)
        queued = ask(room, 'Confirm invoice recheck', refused)
        self.assertEqual(queued.work_id, self.work.pk, queued.answer)
        self.assertFalse(chat_lines.current(room, check.state))
        again = ask(room, 'Confirm invoice recheck', check)
        self.assertEqual(again.status, 'On hold', again.answer)
        job.refresh_from_db()
        self.assertEqual((job.status, job.attempts), ('queued', 2))
        self.assertFalse(InvoiceIssue.objects.exists())
        self.assertFalse(Invoice.objects.filter(case=self.work.case).exists())
        self.assertEqual(self.provider.call_count, 1)
