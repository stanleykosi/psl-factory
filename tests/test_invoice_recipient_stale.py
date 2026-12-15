"""Current Finance reviewers can compare governed invoice recipients and review afresh."""

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.core.models import Case
from apps.finance.models import Invoice, InvoiceIssue, InvoiceJob, InvoiceReview
from apps.identity import staff
from apps.identity.models import Grant
from apps.workflows import factory
from apps.workflows.factory_progress import invoice_release_ready
from apps.workflows.models import FactoryWork, HumanTask
from tests import railway_admitted_schedule_seed as admissions
from tests import railway_invoice_recipient_stale_seed as seed
from tests.helpers import rev
from tests.test_staff_profiles import configured


@patch.object(admissions, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admissions, 'ADMISSION_PROFILE', 'sample-reader')
class InvoiceRecipientStaleTests(TestCase):
    def test_only_exact_reviewer_compares_and_approves_new_recipient_packet_on_same_obligation(self):
        self.assertEqual(connection.vendor, 'postgresql')
        existing = configured()
        origin = existing['scopes'][0]['case']
        reviewer = get_user_model().objects.create_user(seed.TRIAL)
        invitation, token = staff.invite(existing['actor'], origin.pk, 'sample-invited-stale-maker',
            'Synthetic invoice preparer', 'sample-stale-maker@example.invalid', ['case.read'],
            rev(origin), profile_key='sample-reader')
        maker = staff.accept(token, 'Synthetic!invoice.stale.348')
        with self.assertRaisesMessage(RuntimeError, 'No exact matching accepted synthetic invitation'):
            seed.prepare(invitation.pk + 1000, maker.pk)
        self.assertFalse(Case.objects.filter(pk=seed.CASE_ID).exists())
        sample = seed.prepare(invitation.pk, maker.pk)
        case = Case.objects.get(pk=sample['case'])
        work = FactoryWork.objects.get(pk=sample['work'], case=case)
        first = HumanTask.objects.get(pk=sample['task'])
        original = first.context['packet']
        invoice = work.invoice
        self.assertEqual(original['recipient_id'], sample['earlier'])
        self.assertFalse(invoice_release_ready(work))
        task_api = sample['decision_path']

        def read_packet(url, *, destination=False):
            page = self.client.get(url)
            self.assertEqual(page.status_code, 200, page.content)
            self.assertEqual(page.json()['work_id'], work.pk)
            for value in (seed.EARLIER_EMAIL, seed.CURRENT_EMAIL, 'recipient_id'):
                self.assertNotIn(value.encode(), page.content)
            if not destination:
                for label in (seed.EARLIER_LABEL, seed.CURRENT_LABEL):
                    self.assertNotIn(label.encode(), page.content)
                self.assertNotIn('recipient_change', page.json())
                self.assertIsNone(page.json()['invoice_packet']['recipient'])
            return page.json()

        self.client.force_login(maker)
        restricted = read_packet(task_api)
        self.assertFalse(restricted['task']['can_claim'])
        self.assertFalse(restricted['task']['can_decide'])

        self.client.force_login(reviewer)
        stale = read_packet(task_api, destination=True)
        self.assertEqual(stale['recipient_change'], {'earlier': seed.EARLIER_LABEL, 'current': seed.CURRENT_LABEL})
        captured = stale['invoice_packet']
        self.assertEqual(captured['recipient'], seed.EARLIER_LABEL)
        self.assertEqual(captured['sha256'], original['payload_hash'])
        self.assertEqual(Decimal(captured['amount']), Decimal('42.00'))
        self.assertFalse(stale['task']['can_claim'])
        self.assertEqual(stale['decision_hold_code'], 'review_needs_update')
        self.assertNotIn('release_invoice', self.client.get(sample['overview_path']).json()['actions'])
        conflict = self.client.post(task_api + '/claim', {'expected_revision': first.revision},
                                    content_type='application/json')
        self.assertEqual(conflict.status_code, 409, conflict.content)
        self.assertEqual(conflict.json()['code'], 'stale_evidence')
        self.assertFalse(InvoiceReview.objects.filter(invoice=invoice).exists())
        self.assertFalse(InvoiceJob.objects.filter(invoice=invoice).exists())

        self.client.force_login(maker)
        overview = self.client.get(sample['overview_path'])
        self.assertEqual(overview.status_code, 200, overview.content)
        self.assertEqual(overview.json()['id'], work.pk)
        # Advance the original work under its actual preparer, preserving the
        # native controller and revision checks when a review needs refreshing.
        factory.advance(maker, work.pk, overview.json()['revision'])
        work.refresh_from_db()
        first.refresh_from_db()
        self.assertEqual((work.invoice_id, first.status, first.context['packet']), (invoice.pk, 'returned', original))
        fresh = HumanTask.objects.get(case=case, context__work=work.pk, kind='factory_review', status='open')
        packet = fresh.context['packet']
        self.assertEqual(packet['recipient_id'], sample['current'])
        for key in ('invoice', 'version', 'amount', 'currency', 'payload_hash', 'preparation'):
            self.assertEqual(packet[key], original[key])
        self.assertEqual(Invoice.objects.filter(case=case, obligation_key=invoice.obligation_key).count(), 1)

        self.client.force_login(reviewer)
        exact = f'/api/v1/tasks/{fresh.pk}'
        ready = read_packet(exact, destination=True)
        self.assertNotIn('recipient_change', ready)
        self.assertEqual(ready['invoice_packet']['recipient'], seed.CURRENT_LABEL)
        self.assertEqual(ready['invoice_packet']['amount'], captured['amount'])
        self.assertEqual(ready['invoice_packet']['sha256'], captured['sha256'])
        self.assertTrue(ready['task']['can_claim'])
        response = self.client.post(exact + '/claim', {'expected_revision': fresh.revision}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        fresh.refresh_from_db()
        response = self.client.post(exact + '/decision', {'expected_revision': fresh.revision,
            'verdict': 'approve', 'note': seed.APPROVAL_REASON, 'evidence_id': sample['review_proof']},
            content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        review = InvoiceReview.objects.get(invoice=invoice, actor=reviewer)
        self.assertEqual(response.json()['review_id'], review.pk)
        self.assertEqual(review.evidence_id, sample['review_proof'])
        self.assertEqual(review.publication_packet, packet)
        self.assertFalse(InvoiceJob.objects.filter(invoice__case=case).exists())
        self.assertFalse(InvoiceIssue.objects.filter(invoice__case=case).exists())
        Grant.objects.filter(case=case, user=reviewer, action='finance.invoice.review').update(active=False)
        revoked = read_packet(exact)
        self.assertFalse(revoked['task']['can_decide'])
