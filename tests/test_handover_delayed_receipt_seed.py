"""An initially missing receipt arrives on one original synthetic handover."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Audit
from apps.documents.models import Publication, PublicationJob, PublicationReceipt
from apps.pmo.models import DeliveryRecord
from apps.workflows import factory_handover, factory_progress
from apps.workflows.models import FactoryProgress, FactoryWork
from tests import railway_handover_delayed_receipt_seed as seed
from tests.helpers import rev


@patch.dict('os.environ', {'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance', 'RAILWAY_PROJECT_ID': seed.PREVIEW_PROJECT,
                           'PSL_HANDOVER_DELAYED_RECEIPT_FIXTURE': '1'})
class HandoverDelayedReceiptSeedTests(TestCase):
    def test_lookup_miss_late_original_receipt_and_separate_support_reply(self):
        self.assertEqual(connection.vendor, 'postgresql')
        actor = get_user_model().objects.create_user('psl-agent-trial')
        sample = seed.prepare()
        work = FactoryWork.objects.get(pk=sample['work'])
        job = PublicationJob.objects.get(pk=sample['job'])
        from tests import current_factory_checks as api
        actions = f'work/{work.pk}/actions'
        self.assertFalse(FactoryProgress.objects.filter(work=work).exists())
        with self.assertRaisesMessage(RuntimeError, 'Observe the first lookup miss'):
            seed.reveal(work.pk)

        self.client.force_login(actor)
        api.send(self, actions, {'action': 'reconcile', 'expected_revision': work.revision}, status=202)
        job.refresh_from_db()
        self.assertEqual(job.status, 'unknown')
        self.assertFalse(PublicationReceipt.objects.filter(publication=job.publication).exists())
        revealed = seed.reveal(work.pk)
        self.assertEqual(seed.reveal(work.pk), revealed)
        self.assertEqual((revealed['job'], revealed['version'], revealed['operation']),
                         (sample['job'], sample['version'], sample['operation']))
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting_effect')
        api.send(self, actions, {'action': 'reconcile', 'expected_revision': work.revision}, status=202)
        self.assertFalse(DeliveryRecord.objects.filter(dossier_id=work.request['dossier'], kind='handover').exists())

        work.refresh_from_db()
        receipt, = revealed['receipts']
        support = f'work/{work.pk}/support-replies'
        choices = api.read(self, support)
        self.assertTrue(choices['can_record'])
        self.assertIn(receipt, [entry['id'] for entry in choices['receipts']])
        reply = {**api.versions(work), 'receipt_id': receipt, 'status': 'received', 'previous_id': None,
                 'role': 'PM', 'channel': 'email', 'responded_at': timezone.now().isoformat(),
                 'party': 'Sample Support lead', 'evidence_id': sample['proof'],
                 'note': 'The exact fictional package was received without gaps.'}
        api.send(self, support, reply, status=201)
        api.advance(self, work)
        progress = FactoryProgress.objects.get(work=work, requested_by=actor)
        for _ in range(16):
            self.assertEqual(factory_progress.run_once(), progress.pk)
            work.refresh_from_db()
            if work.status == 'verified':
                break
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertEqual(factory_handover.verify(work, actor)['receipt_ids'], [receipt])
        self.assertEqual(Publication.objects.filter(factory_work=work).count(), 1)
        self.assertEqual(Audit.objects.filter(case=work.case, action=seed.WITNESS).count(), 1)
        self.assertEqual(seed.prepare(), sample | {'preserved': True})
