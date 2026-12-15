"""A late exact receipt can settle the original minutes work without redispatch."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase

from apps.core.models import Audit, Evidence
from apps.documents import delivery
from apps.documents.models import Publication, PublicationJob, PublicationReceipt
from apps.identity.models import Grant
from apps.workflows import factory_minutes, factory_progress
from apps.workflows.models import FactoryProgress, FactoryWork
from tests import railway_minutes_delayed_receipt_seed as seed


@patch.dict('os.environ', {'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance', 'RAILWAY_PROJECT_ID': seed.PREVIEW_PROJECT,
                           'PSL_MINUTES_DELAYED_RECEIPT_FIXTURE': '1'})
class DelayedMinutesReceiptTests(TransactionTestCase):
    def read(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def command(self, path, data, status=202):
        response = self.client.post(path, data, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_original_receipt_with_authority_and_paused_progress(self):
        self.assertEqual(connection.vendor, 'postgresql')
        users = get_user_model().objects
        operator = users.create_user('psl-agent-trial')
        fixture = seed.prepare()
        work = FactoryWork.objects.get(pk=fixture['work'])
        job = PublicationJob.objects.get(pk=fixture['job'])
        progress = FactoryProgress.objects.get(work=work)
        path = f'/api/v1/work/{work.pk}'
        self.assertEqual(fixture['path'], f'/work/{work.pk}')
        self.assertEqual((work.status, job.status, progress.status), ('waiting_effect', 'unknown', 'paused'))
        self.assertEqual(seed.prepare(), fixture | {'preserved': True})
        with self.assertRaisesMessage(RuntimeError, 'Observe the initial receipt lookup miss'):
            seed.reveal(work.pk)

        reader = users.create_user('late-minutes-read-only')
        Grant.objects.bulk_create([Grant(case=work.case, user=reader, action=action)
                                   for action in ('case.read', 'meeting.read', 'factory.read')])
        self.client.force_login(reader)
        self.assertNotIn('reconcile', self.read(path)['actions'])
        limited = self.read(path + '/minutes')
        self.assertIsNone(limited['document'])
        self.assertIsNone(limited['delivery'])
        command = {'action': 'reconcile', 'expected_revision': work.revision}
        self.assertEqual(self.command(path + '/actions', command, 403)['code'], 'forbidden')
        self.assertFalse(Audit.objects.filter(case=work.case, action='factory.reconciliation_requested').exists())

        self.client.force_login(operator)
        waiting = self.read(path)
        self.assertEqual(waiting['state'], 'effect_uncertain')
        self.assertEqual(waiting['progress']['status'], 'paused')
        self.assertIn('reconcile', waiting['actions'])
        self.assertNotIn('background', waiting['actions'])
        self.assertNotIn('resume', waiting['available_control'])
        self.command(path + '/control', {'action': 'resume', 'expected_revision': waiting['revision']}, 422)
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting_effect')
        original = self.read(path + '/minutes')
        self.assertEqual(original['document']['version_id'], fixture['version'])
        self.assertEqual((original['delivery']['job_id'], original['delivery']['state']), (job.pk, 'unknown'))
        self.assertTrue(original['delivery']['recipients'])
        for recipient in original['delivery']['recipients']:
            self.assertEqual(recipient['status'], 'Delivery uncertain')
            self.assertIsNone(recipient['receipt_id'])
            self.assertIsNone(recipient['recorded_at'])
        miss = self.command(path + '/actions', command)
        self.assertEqual(miss, {'work_id': work.pk, 'revision': waiting['revision'] + 1,
                                'state': 'awaiting_reconciliation'})
        self.assertFalse(PublicationReceipt.objects.filter(publication=job.publication).exists())
        job.refresh_from_db()
        self.assertEqual(job.status, 'unknown')
        witness = Evidence.objects.get(case=work.case, kind=seed.WITNESS)
        self.assertEqual(witness.source, fixture['operation'])

        late = seed.reveal(work.pk)
        self.assertEqual(seed.reveal(work.pk), late)
        work.refresh_from_db()
        job.refresh_from_db()
        progress.refresh_from_db()
        self.assertEqual((work.status, job.status, progress.status), ('waiting_effect', 'confirmed', 'paused'))
        self.assertEqual((late['job'], late['publication'], late['version'], late['operation']),
                         (fixture['job'], fixture['publication'], fixture['version'], fixture['operation']))
        receipts = list(PublicationReceipt.objects.filter(publication=job.publication).order_by('pk'))
        self.assertTrue(receipts)
        self.assertEqual([receipt.pk for receipt in receipts], late['receipt_ids'])
        for receipt in receipts:
            self.assertEqual(receipt.operation_key, f"{fixture['operation']}:user:{receipt.recipient_id}")
            self.assertEqual(receipt.payload_sha256, job.publication.version.payload_sha256)
            self.assertEqual(receipt.payload, job.publication.version.payload)
        recorded = self.read(path)
        self.assertEqual(recorded['state'], 'awaiting_reconciliation')
        self.assertEqual(recorded['revision'], miss['revision'])
        self.assertIn('reconcile', recorded['actions'])
        self.assertNotIn('background', recorded['actions'])
        self.assertEqual(recorded['progress']['status'], 'paused')
        delivered = self.read(path + '/minutes')
        self.assertEqual(delivered['document']['version_id'], original['document']['version_id'])
        self.assertEqual((delivered['delivery']['job_id'], delivered['delivery']['state']), (job.pk, 'confirmed'))
        recipients = delivered['delivery']['recipients']
        self.assertCountEqual([row['receipt_id'] for row in recipients], late['receipt_ids'])
        self.assertTrue(all(row['status'] == 'Delivered' and row['recorded_at'] for row in recipients))
        premature = self.command(path + '/background', {'enabled': True, 'expected_revision': recorded['revision']}, 422)
        self.assertEqual(premature['code'], 'action_unavailable')
        progress.refresh_from_db()
        self.assertEqual(progress.status, 'paused')

        authority = Grant.objects.get(user=operator, case=work.case, action='document.publish')
        Grant.objects.filter(pk=authority.pk).update(active=False)
        command['expected_revision'] = recorded['revision']
        self.assertNotIn('reconcile', self.read(path)['actions'])
        self.assertEqual(self.command(path + '/actions', command, 403)['code'], 'forbidden')
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting_effect')
        self.assertEqual(work.revision, recorded['revision'])
        self.assertFalse(Audit.objects.filter(case=work.case, action='factory.minutes_receipt_checked').exists())
        Grant.objects.filter(pk=authority.pk).update(active=True)

        saved_attempts = (job.fence, job.attempts)
        with patch.object(delivery, 'run_publication_once', side_effect=AssertionError('Original receipt needs no adapter')):
            checked = self.command(path + '/actions', command)
            self.assertEqual(checked, {'work_id': work.pk, 'state': 'ready', 'revision': recorded['revision'] + 1})
            repeated = self.command(path + '/actions', command, 409)
            self.assertEqual(repeated['code'], 'stale_version')
        work.refresh_from_db()
        progress.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual((work.status, progress.status, progress.requested_by_id), ('ready', 'paused', operator.pk))
        self.assertEqual((job.fence, job.attempts), saved_attempts)
        check = Audit.objects.get(case=work.case, action='factory.minutes_receipt_checked')
        self.assertEqual(check.data, {'work': work.pk, 'publication_job': job.pk, 'receipts': late['receipt_ids']})

        ready = self.read(path)
        self.assertNotIn('reconcile', ready['actions'])
        self.assertIn('background', ready['actions'])
        self.assertEqual(ready['progress']['status'], 'paused')
        queued = self.command(path + '/background', {'enabled': True, 'expected_revision': ready['revision']})
        self.assertEqual(queued, checked)
        progress.refresh_from_db()
        self.assertEqual(progress.status, 'queued')
        with patch.object(delivery, 'run_publication_once', side_effect=AssertionError('Confirmed minutes cannot resend')):
            for _ in range(15):
                self.assertEqual(factory_progress.run_once(), progress.pk)
                progress.refresh_from_db()
                if progress.status != 'queued':
                    break
        work.refresh_from_db()
        self.assertEqual((work.status, progress.status), ('verified', 'finished'))
        self.assertEqual(factory_minutes.verify(work, operator)['receipt_ids'], late['receipt_ids'])
        complete = self.read(path + '/minutes')
        self.assertEqual(complete['stage'], 'complete')
        self.assertEqual(complete['delivery'], delivered['delivery'])
        job.refresh_from_db()
        self.assertEqual((job.fence, job.attempts), saved_attempts)
        self.assertEqual(Publication.objects.filter(factory_work=work).count(), 1)
        self.assertEqual(Evidence.objects.filter(case=work.case, kind=seed.WITNESS).count(), 1)
