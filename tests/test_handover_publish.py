"""The explicit Handover action reserves only its current reviewed package."""

from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from pypdf import PdfWriter

from adapters.publications import InternalPublicationAdapter
from apps.documents import delivery
from apps.documents.models import Publication, PublicationReceipt
from apps.identity.models import Grant
from apps.workflows import factory, factory_handover
from tests.helpers import rev
from tests.test_factory_handover import ready, setup


class HandoverPublishTests(TestCase):
    def test_exact_publish_queues_one_reservation_and_uncertainty_only_exposes_recovery(self):
        self.assertEqual(connection.vendor, 'postgresql')
        sample = setup(review=True)
        ready(sample)
        work = sample.work
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        version = factory_handover.document(work)
        root = f'/api/v1/work/{work.pk}'
        api = f'/api/v1/work/{work.pk}/support-publication'
        self.client.force_login(sample.actor)
        rows = Publication.objects.filter(factory_work=work)
        self.assertFalse(self.client.get(api).json()['can_publish'])

        def command(**changes):
            work.refresh_from_db()
            return {'expected_revision': work.revision, 'case_revision': rev(work.case),
                    'version_id': version.pk, **changes}

        denied = self.client.post(api, command(), content_type='application/json')
        self.assertContains(denied, 'required approval before publishing', status_code=422)
        self.assertFalse(rows.exists())
        review = factory_handover.review(sample.actor, work.pk, work.revision, rev(sample.case), version.pk,
                                         'approve', 'Reviewed the exact fictional internal Support package.')
        self.assertEqual(self.client.get(api).json()['version_id'], version.pk)
        self.assertTrue(self.client.get(api).json()['can_publish'])

        reader = get_user_model().objects.create_user('handover-publish-reader')
        Grant.objects.bulk_create([Grant(case=sample.case, user=reader, action=action)
                                   for action in ('case.read', 'delivery.read', 'factory.read')])
        self.client.force_login(reader)
        self.assertFalse(self.client.get(api).json()['can_publish'])
        self.assertEqual(self.client.post(api, command(), content_type='application/json').status_code, 403)
        self.client.force_login(sample.actor)
        for invalid in (command(version_id=version.pk + 1), command(expected_revision=work.revision - 1),
                        command(case_revision=rev(work.case) - 1)):
            self.assertIn(self.client.post(api, invalid, content_type='application/json').status_code, (409,422))
            self.assertFalse(rows.exists())

        publish = command()
        reserved = self.client.post(api, publish, content_type='application/json')
        self.assertEqual(reserved.status_code, 202, reserved.content)
        publication = rows.get()
        self.assertEqual(reserved.json()['record_id'], publication.pk)
        self.assertEqual((publication.version_id, publication.actor_id, publication.review_id),
                         (version.pk, sample.publisher.pk, review.pk))
        self.assertEqual(publication.job.status, 'pending')
        self.assertFalse(PublicationReceipt.objects.filter(publication=publication).exists())
        self.assertIn(self.client.post(api, publish, content_type='application/json').status_code, (409,422))

        class UnseenReceipt(InternalPublicationAdapter):
            def deliver(self, job_id, fence):
                raise TimeoutError('Synthetic delivery confirmation is missing.')

        self.assertTrue(delivery.run_publication_once(UnseenReceipt(), case_id=work.case_id,
                                                       job_id=publication.job.pk))
        self.assertFalse(self.client.get(api).json()['can_publish'])
        self.assertIn('reconcile', self.client.get(root).json()['actions'])
        refused = self.client.post(api, command(), content_type='application/json')
        self.assertContains(refused, 'Check the original handover delivery', status_code=422)
        tracked = self.client.get(root + '/tracking').json()
        self.assertTrue(tracked['can_record_delivery_observation'])
        effect = tracked['uncertain_effects'][0]
        self.assertEqual(effect['job_id'], publication.job.pk)
        document = BytesIO()
        pdf = PdfWriter()
        pdf.add_blank_page(width=200, height=200)
        pdf.write(document)
        with patch('adapters.case_uploads.put'), patch('adapters.case_uploads.read', return_value=document.getvalue()):
            upload = self.client.post(f'/api/v1/cases/{work.case_id}/files', {
                'file': SimpleUploadedFile('delivery-proof.pdf', document.getvalue(), content_type='application/pdf'),
            }).json()
            attached = self.client.post(root + '/proofs', {'kind': 'pdf_copy', 'upload_id': upload['upload_id'],
                'case_revision': rev(work.case)}, content_type='application/json')
        self.assertEqual(attached.status_code, 201, attached.content)
        observed = self.client.post(tracked['delivery_observation_url'], {'expected_revision': work.revision,
            'case_revision': rev(work.case), 'proof_id': attached.json()['evidence_id'], 'outcome': 'unknown',
            'effect': effect, 'reason': 'Original delivery requires the Support receipt.'}, content_type='application/json')
        self.assertEqual(observed.status_code, 201, observed.content)
        self.assertEqual(self.client.get(tracked['delivery_observation_url']).json()['items'], [observed.json()])
        with patch.object(InternalPublicationAdapter, 'deliver', side_effect=AssertionError('Recovery cannot send')):
            checked = self.client.post(root + '/actions', {'action': 'reconcile', 'expected_revision': work.revision},
                                       content_type='application/json')
            self.assertEqual(checked.status_code, 202, checked.content)
        publication.job.refresh_from_db()
        self.assertEqual(publication.job.status, 'unknown')
        self.assertEqual(rows.count(), 1)
        self.assertFalse(PublicationReceipt.objects.filter(publication=publication).exists())
