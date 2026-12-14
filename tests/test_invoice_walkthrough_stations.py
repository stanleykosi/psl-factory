"""Exercise the guarded synthetic invoice stations through scoped HTTP commands."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TransactionTestCase

from apps.finance.models import InvoiceDelivery, InvoiceIssue, InvoiceJob, InvoiceReview
from apps.policy.services import role_policy
from apps.workflows import factory
from apps.workflows.models import FactoryProgress, FactoryWork, HumanTask
from tests import railway_invoice_walkthrough_seed as seed


ENVIRONMENT = {'RAILWAY_PROJECT_ID': seed.PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
               'PSL_COMPOSED_WALKTHROUGH': '1'}


class InvoiceWalkthroughStationTests(TransactionTestCase):
    def setUp(self):
        self.trial = get_user_model().objects.create_user('psl-agent-trial')
        self.client.force_login(self.trial)

    @patch.dict('os.environ', ENVIRONMENT)
    def test_independent_delegate_only_decides_exact_packet_without_release_authority(self):
        sample = seed.prepare_delegation()
        self.assertEqual(seed.prepare_delegation()['work'], sample['work'])
        work = FactoryWork.objects.get(pk=sample['work'])
        task = HumanTask.objects.get(pk=sample['task'])
        with self.assertRaises(PermissionDenied):
            role_policy(self.trial, work.case, 'Finance')
        scope = self.client.get(sample['delegation_path'])
        self.assertEqual(scope.status_code, 200, scope.content)
        self.assertEqual(scope.json()['configuration_id'], sample['delegation'])
        [assignment] = scope.json()['items']
        self.assertEqual((assignment['delegate_id'], assignment['role'], assignment['status']),
                         (self.trial.pk, 'Finance', 'current_window'))
        self.assertEqual(self.client.get(sample['delegation_path'] + '/options').status_code, 404)

        task_url = sample['decision_path']
        snapshot = self.client.get(task_url)
        self.assertEqual(snapshot.status_code, 200, snapshot.content)
        self.assertEqual(snapshot.json()['invoice_packet']['invoice_id'], sample['invoice'])
        self.assertTrue(snapshot.json()['task']['can_claim'])
        self.assertFalse(snapshot.json()['task']['can_decide'])
        claimed = self.client.post(task_url + '/claim', {'expected_revision': task.revision},
                                   content_type='application/json')
        self.assertEqual(claimed.status_code, 200, claimed.content)
        task.refresh_from_db()
        self.assertEqual((claimed.json()['task_id'], claimed.json()['revision']), (task.pk, task.revision))
        ready = self.client.get(task_url).json()
        self.assertTrue(ready['task']['can_decide'])
        self.assertEqual(ready['task']['verdicts'], ['approve'])
        self.assertEqual(ready['invoice_packet']['sha256'], task.context['packet']['payload_hash'])
        decision = {'expected_revision': task.revision, 'evidence_id': sample['proof'],
                    'note': 'Reviewed the exact fictional invoice destination and current packet.'}
        denied = self.client.post(task_url + '/decision', {**decision, 'verdict': 'return'},
                                  content_type='application/json')
        self.assertEqual(denied.status_code, 403, denied.content)
        self.assertFalse(InvoiceReview.objects.filter(invoice_id=sample['invoice']).exists())
        response = self.client.post(task_url + '/decision', {**decision, 'verdict': 'approve'},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        review = InvoiceReview.objects.get(invoice_id=sample['invoice'])
        self.assertEqual(response.json()['review_id'], review.pk)
        self.assertEqual(review.actor_id, self.trial.pk)
        self.assertEqual(review.evidence_id, sample['proof'])
        self.assertEqual(review.publication_packet, task.context['packet'])
        self.assertEqual(review.authority['D05.delegation_rules'], sample['delegation'])

        api = f'/api/v1/work/{work.pk}'
        after = self.client.get(api).json()
        self.assertNotIn('release_invoice', after['actions'])
        release = self.client.post(api + '/actions', {
            'action': 'release_invoice', 'expected_revision': after['revision'],
        }, content_type='application/json')
        self.assertEqual(release.status_code, 403, release.content)
        self.assertFalse(FactoryProgress.objects.filter(work=work).exists())
        self.assertFalse(InvoiceIssue.objects.filter(invoice_id=sample['invoice']).exists())
        self.assertFalse(InvoiceJob.objects.filter(invoice_id=sample['invoice']).exists())

    @patch.dict('os.environ', ENVIRONMENT)
    def test_browser_lookup_miss_then_original_witness_never_sends_another_issue(self):
        sample = seed.prepare_recovery()
        self.assertEqual(seed.prepare_recovery()['job'], sample['job'])
        job = InvoiceJob.objects.get(pk=sample['job'])
        work = FactoryWork.objects.get(pk=sample['work'])
        self.assertEqual(job.status, 'unknown')
        self.assertFalse(InvoiceIssue.objects.filter(invoice=job.invoice).exists())
        with self.assertRaisesMessage(RuntimeError, 'initial lookup miss'):
            seed.reveal_original_receipt(work.pk)
        url = sample['path']
        self.assertEqual(url, f'/api/v1/work/{work.pk}')
        state = self.client.get(url)
        self.assertEqual(state.status_code, 200, state.content)
        self.assertEqual(state.json()['state'], 'effect_uncertain')
        self.assertIn('reconcile', state.json()['actions'])
        self.assertNotIn('release_invoice', state.json()['actions'])
        response = self.client.post(url + '/actions', {'action': 'reconcile', 'expected_revision': work.revision},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 202, response.content)
        job.refresh_from_db()
        self.assertEqual(job.status, 'unknown')
        self.assertFalse(InvoiceIssue.objects.filter(invoice=job.invoice).exists())
        self.assertNotIn('release_invoice', self.client.get(url).json()['actions'])
        recovered = seed.reveal_original_receipt(work.pk)
        self.assertEqual(recovered['operation_key'], sample['operation_key'])
        self.assertEqual(seed.reveal_original_receipt(work.pk)['original_receipt'], recovered['original_receipt'])
        work.refresh_from_db()
        self.assertEqual(work.status, 'ready')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        issue = InvoiceIssue.objects.get(invoice=job.invoice)
        self.assertEqual(issue.pk, recovered['original_receipt'])
        self.assertEqual(issue.job_id, job.pk)
        self.assertEqual(InvoiceJob.objects.filter(invoice=job.invoice, kind='issue').count(), 1)
        delivery = InvoiceDelivery.objects.get(invoice=job.invoice)
        readback = self.client.get(url).json()
        self.assertEqual(readback['state'], 'verified')
        result = self.client.get(readback['output_url'])
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual((result.json()['issue_id'], result.json()['delivery_id']), (issue.pk, delivery.pk))
